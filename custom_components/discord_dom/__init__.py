"""Discord – bot domowy: bot Discord dla Home Assistanta (rozmowa z Assist, sterowanie, święta)."""
from __future__ import annotations

import logging

import voluptuous as vol

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant, ServiceCall, SupportsResponse
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers.event import async_call_later, async_track_time_change
from homeassistant.util import dt as dt_util

from . import licznik as LC
from .bot import DomBot
from .const import CONF_AGENT, CONF_GODZINA, CONF_KANAL, CONF_SWIETA, CONF_TOKEN, CONF_UZYTKOWNICY, DOMAIN, DOMYSLNA_GODZINA

_LOGGER = logging.getLogger(__name__)
QUIZ_GODZINA = (10, 0)
PLATFORMS = [Platform.BINARY_SENSOR]
CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)

SCHEMAT_WYSLIJ = vol.Schema({
    vol.Required("wiadomosc"): cv.string,
    vol.Optional("tytul"): cv.string,
    vol.Optional("kanal_id"): vol.Coerce(int),
    vol.Optional("uzytkownik_id"): vol.Coerce(int),
    vol.Optional("obraz"): cv.string,
    vol.Optional("link"): cv.string,
    vol.Optional("przycisk"): cv.string,
    vol.Optional("plik"): cv.string,
    vol.Optional("do_wlasciciela", default=False): cv.boolean,
})


SCHEMAT_SZKIC = vol.Schema({
    vol.Optional("profil", default="witgarden"): cv.string,
    vol.Optional("temat"): cv.string,
    vol.Optional("od_razu", default=False): cv.boolean,
})


def _ids(txt) -> set[int]:
    out = set()
    for cz in str(txt or "").replace(";", ",").replace(" ", ",").split(","):
        if cz.strip().isdigit():
            out.add(int(cz.strip()))
    return out


def _opcja(entry: ConfigEntry, klucz, domyslna=None):
    return entry.options.get(klucz, entry.data.get(klucz, domyslna))


# HA ma przypięte starsze wersje (nextcord 3.1.0 bez szyfrowania głosu DAVE → Discord odrzuca kodem 4017,
# yt-dlp z lipca – YouTube go blokuje). W manifeście nie wolno wymagać nowszych (hassfest), więc dociągamy je tutaj.
NOWSZE = {"nextcord": ("3.2.0", "nextcord>=3.2.0"), "yt-dlp": ("2026.11.23", "yt-dlp>=2026.11.23")}


def _doinstaluj() -> list[str]:
    from importlib.metadata import PackageNotFoundError, version

    from homeassistant.util.package import install_package

    def krotka(v: str) -> tuple:
        return tuple(int(x) for x in v.split(".")[:3] if x.isdigit())

    zrobione = []
    for pakiet, (minimum, wymog) in NOWSZE.items():
        try:
            if krotka(version(pakiet)) >= krotka(minimum):
                continue
        except PackageNotFoundError:
            pass
        if install_package(wymog, upgrade=True):
            zrobione.append(wymog)
    return zrobione


def _stary_nextcord_w_pamieci() -> bool:
    import sys

    mod = sys.modules.get("nextcord")
    wersja = str(getattr(mod, "__version__", "0")) if mod else "9"
    try:
        return tuple(int(x) for x in wersja.split(".")[:3]) < (3, 2, 0)
    except ValueError:
        return False


async def async_setup(hass: HomeAssistant, config) -> bool:
    try:
        nowe = await hass.async_add_executor_job(_doinstaluj)
    except Exception:  # noqa: BLE001
        _LOGGER.warning("Nie udało się doinstalować nowszych bibliotek bota", exc_info=True)
        nowe = []
    # HA przy każdym starcie cofa yt-dlp do swojej wersji, a my go podnosimy – to normalne i działa od razu
    # (yt-dlp ładuje się dopiero przy odtwarzaniu). Restart jest potrzebny tylko, gdy w pamięci siedzi stary nextcord.
    nowe = [w for w in nowe if w.startswith("nextcord") and _stary_nextcord_w_pamieci()]
    if nowe:
        _LOGGER.warning("Doinstalowano %s – zadziałają po restarcie Home Assistanta", ", ".join(nowe))
        from homeassistant.components import persistent_notification

        persistent_notification.async_create(
            hass, f"Bot Discord doinstalował nowsze biblioteki ({', '.join(nowe)}) – potrzebne do głosu i muzyki. "
                  "**Zrestartuj Home Assistanta**, żeby zaczęły działać.",
            title="Discord – bot domowy", notification_id=f"{DOMAIN}_biblioteki")
    async def wyslij(call: ServiceCall) -> None:
        boty = [e.runtime_data for e in hass.config_entries.async_loaded_entries(DOMAIN)]
        if not boty:
            raise HomeAssistantError("Bot Discord nie jest skonfigurowany")
        try:
            await boty[0].wyslij(call.data["wiadomosc"], call.data.get("kanal_id"), call.data.get("uzytkownik_id"), call.data.get("tytul"),
                                 call.data.get("obraz"), call.data.get("link"), call.data.get("przycisk"),
                                 call.data.get("plik"), call.data["do_wlasciciela"])
        except Exception as err:
            raise HomeAssistantError(f"Nie udało się wysłać na Discord: {err}") from err

    hass.services.async_register(DOMAIN, "wyslij", wyslij, schema=SCHEMAT_WYSLIJ)

    async def post_fb(call: ServiceCall) -> None:
        """Claude pisze post dla profilu FB i wysyła go właścicielowi na Discordzie do akceptacji (albo od razu publikuje)."""
        from . import fb as FB

        boty = [e.runtime_data for e in hass.config_entries.async_loaded_entries(DOMAIN)]
        if not boty:
            raise HomeAssistantError("Bot Discord nie jest skonfigurowany")
        b, profil = boty[0], call.data["profil"]
        try:
            tekst = await FB.napisz_szkic(b, profil, call.data.get("temat"))
            if call.data["od_razu"]:
                await FB.wyslij(b, tekst, FB.ust(b, profil).get("link"), None, "usluga", profil)
            else:
                await FB.wyslij_do_akceptacji(b, profil, tekst)
        except Exception as err:
            raise HomeAssistantError(f"Post na Facebooka nie wyszedł: {err}") from err

    hass.services.async_register(DOMAIN, "post_fb", post_fb, schema=SCHEMAT_SZKIC)

    async def powiedz(call: ServiceCall):
        """Grażyna mówi głosem Zofii na kanale głosowym (tam, gdzie jest, albo gdzie najwięcej osób)."""
        from . import glos as GL

        boty = [e.runtime_data for e in hass.config_entries.async_loaded_entries(DOMAIN)]
        if not boty:
            raise HomeAssistantError("Bot Discord nie jest skonfigurowany")
        b = boty[0]
        gid = call.data.get("serwer_id")
        serwery = [g for g in b.client.guilds if not gid or g.id == int(gid)]
        wynik = {}
        for g in serwery:
            try:
                wynik[g.name] = await GL.mow(b, g, call.data["tekst"])
            except Exception as err:  # noqa: BLE001
                raise HomeAssistantError(f"Nie udało się powiedzieć: {err}") from err
        return {"kanaly": wynik}

    hass.services.async_register(DOMAIN, "powiedz", powiedz, schema=vol.Schema({
        vol.Required("tekst"): cv.string, vol.Optional("serwer_id"): vol.Coerce(int)}),
        supports_response=SupportsResponse.OPTIONAL)
    async def przekaz_zapasowi(call: ServiceCall) -> dict:
        boty = [e.runtime_data for e in hass.config_entries.async_loaded_entries(DOMAIN)]
        if not boty:
            raise HomeAssistantError("Bot Discord nie jest skonfigurowany")
        from . import zapas as ZP

        return {"wynik": await ZP.przekaz(boty[0])}

    hass.services.async_register(DOMAIN, "przekaz_zapasowi", przekaz_zapasowi, supports_response=SupportsResponse.OPTIONAL)
    from .panel import async_setup_panel

    await async_setup_panel(hass)
    return True


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    kanal = _opcja(entry, CONF_KANAL)
    bot = DomBot(
        hass,
        entry.data[CONF_TOKEN],
        int(kanal) if str(kanal or "").strip().isdigit() else None,
        _ids(_opcja(entry, CONF_UZYTKOWNICY, "")),
        _opcja(entry, CONF_AGENT) or None,
        entry.entry_id,
    )
    entry.runtime_data = bot
    await bot.start()
    from . import donaty as DN

    zad_don = hass.async_create_background_task(DN.petla(bot), f"{DOMAIN}_donaty")
    entry.async_on_unload(lambda: zad_don.cancel() and None)  # cancel() zwraca bool – HA chce None

    if _opcja(entry, CONF_SWIETA, True):
        godz = str(_opcja(entry, CONF_GODZINA, DOMYSLNA_GODZINA) or DOMYSLNA_GODZINA)
        try:
            h, m = (int(x) for x in godz.split(":")[:2])
        except ValueError:
            h, m = 8, 0

        async def codziennie(_now) -> None:
            try:
                await bot.codzienny_wpis()
            except Exception:  # noqa: BLE001
                _LOGGER.exception("Nie udało się wysłać codziennego wpisu na Discord")

        entry.async_on_unload(async_track_time_change(hass, codziennie, hour=h, minute=m, second=0))

        async def nadrob_codzienny(_now) -> None:
            """Po restarcie/braku prądu: wpis dnia, jeśli jego godzina już minęła, a dziś go nie było."""
            teraz = dt_util.now()
            if (teraz.hour, teraz.minute) >= (h, m) and bot.dane.get("codzienny_dzien") not in (None, teraz.date().isoformat()):
                await codziennie(teraz)

        entry.async_on_unload(async_call_later(hass, 120, nadrob_codzienny))

        # quiz dnia osobno – o 10:00 (okienko adwentowe zostaje na godzinie wpisu dnia)
        qh, qm = QUIZ_GODZINA
        dzis = dt_util.now().date().isoformat()
        if "quiz_dzien" not in bot.dane and bot.dane.get("codzienny_dzien") == dzis:
            bot.dane["quiz_dzien"] = dzis  # stary kod wysłał dziś quiz razem z okienkiem – bez dubla

        async def quiz(_now) -> None:
            try:
                await bot.quiz_wpis()
            except Exception:  # noqa: BLE001
                _LOGGER.exception("Nie udało się wysłać quizu dnia")

        entry.async_on_unload(async_track_time_change(hass, quiz, hour=qh, minute=qm, second=0))

        async def nadrob_quiz(_now) -> None:
            teraz = dt_util.now()
            if (teraz.hour, teraz.minute) >= (qh, qm):
                await quiz(teraz)

        entry.async_on_unload(async_call_later(hass, 140, nadrob_quiz))

    async def status(_now) -> None:
        """Godzinna obsługa – każdy krok osobno, żeby błąd jednego nie blokował reszty (np. postów FB)."""
        from . import donaty as DN
        from .fb import co_godzine
        from .straznik import sprawdz_sezon

        async def ranking() -> None:
            await DN.wygas_rangi(bot)
            if DN.ust(bot)["ranking"]["wl"]:
                await DN.odswiez_ranking(bot)

        for nazwa, krok in (("posty FB", lambda: co_godzine(bot)), ("status", bot.aktualizuj_status), ("wygaszanie", bot.wygas),
                            ("awatar", bot.ustaw_awatar), ("liczniki", lambda: LC.aktualizuj_kanaly(bot)),
                            ("sezon", lambda: sprawdz_sezon(bot)), ("donaty", ranking)):
            try:
                await krok()
            except Exception:  # noqa: BLE001
                _LOGGER.warning("Godzinna obsługa bota – krok „%s” nie powiódł się", nazwa, exc_info=True)

    entry.async_on_unload(async_track_time_change(hass, status, minute=0, second=5))

    async def godzina2137(_now) -> None:
        from .godzina2137 import wybij

        try:
            await wybij(bot)
        except Exception:  # noqa: BLE001
            _LOGGER.warning("Godzina 21:37 nie wybiła", exc_info=True)

    entry.async_on_unload(async_track_time_change(hass, godzina2137, hour=21, minute=37, second=0))

    async def mp3_2137(_now) -> None:
        from .godzina2137 import pobierz_wszystkie

        await pobierz_wszystkie(bot)

    entry.async_on_unload(async_call_later(hass, 90, mp3_2137))

    async def nadrob(_now) -> None:  # restart w okolicy godziny postów – nie czekaj do następnej pełnej godziny
        from .fb import co_godzine

        try:
            await co_godzine(bot)
        except Exception:  # noqa: BLE001
            _LOGGER.warning("Nadrabianie postów FB po starcie nie powiodło się", exc_info=True)

    entry.async_on_unload(async_call_later(hass, 150, nadrob))

    async def streamy(_now) -> None:
        from .streamy import sprawdz

        try:
            await sprawdz(bot)
        except Exception:  # noqa: BLE001
            _LOGGER.debug("Sprawdzanie streamów nie powiodło się", exc_info=True)
        try:
            from .ankiety import sprawdz as ankiety_koniec

            await ankiety_koniec(bot)
        except Exception:  # noqa: BLE001
            _LOGGER.debug("Ankiety – zamykanie nie powiodło się", exc_info=True)

    entry.async_on_unload(async_track_time_change(hass, streamy, minute=list(range(1, 60, 3)), second=30))
    entry.async_on_unload(entry.add_update_listener(_przeladuj))

    from homeassistant.const import EVENT_HOMEASSISTANT_STOP

    from . import zapas as ZP

    async def _zamykanie(_ev) -> None:
        await ZP.zapowiedz_restart(bot)

    entry.async_on_unload(hass.bus.async_listen_once(EVENT_HOMEASSISTANT_STOP, _zamykanie))
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    return True


async def _przeladuj(hass: HomeAssistant, entry: ConfigEntry) -> None:
    await hass.config_entries.async_reload(entry.entry_id)


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    ok = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    await entry.runtime_data.stop()
    return ok
