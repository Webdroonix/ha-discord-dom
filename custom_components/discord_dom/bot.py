"""Bot Discord działający wewnątrz Home Assistanta (nextcord)."""
from __future__ import annotations

import asyncio
import os
import re
from datetime import date, datetime, timedelta
import logging
from pathlib import Path
import random
from typing import Any

import nextcord

from homeassistant.components import conversation, persistent_notification
from homeassistant.components.homeassistant.exposed_entities import async_should_expose
from homeassistant.core import Context, HomeAssistant, callback
from homeassistant.helpers import intent
from homeassistant.helpers.dispatcher import async_dispatcher_send
from homeassistant.helpers.storage import Store
from homeassistant.util import dt as dt_util

from . import swieta as S
from . import serwer as SW
from . import zabawy as ZB
from . import licznik as LC
from . import wiadomosci as WD
from . import przebranie as PB
from . import muzyka as MZ
from . import weryfikacja as WF
from . import straznik as SZ
from . import streamy as ST
from .const import DOMAIN, STRONA, UPRAWNIENIA

_LOGGER = logging.getLogger(__name__)
SYGNAL = f"{DOMAIN}_status"
KOLOR = 0x41BDF5
KOLOR_SW = 0xC0392B
ON_OFF = ("light", "switch", "fan", "input_boolean", "media_player", "climate", "cover", "vacuum", "humidifier", "siren", "automation", "script", "scene", "button", "lock")


class DomBot:
    """Opakowanie klienta nextcord: komendy, rozmowa z Assist, wysyłanie wiadomości."""

    def __init__(self, hass: HomeAssistant, token: str, kanal: int | None, uzytkownicy: set[int], agent_id: str | None, klucz: str = "bot") -> None:
        self.hass = hass
        self.token = token
        self.kanal = kanal
        self.uzytkownicy = set(uzytkownicy)
        self.agent_id = agent_id
        self.polaczony = False
        self.nazwa = None
        self.zaproszenie = None
        self._rozmowy: dict[int, str] = {}
        self._task: asyncio.Task | None = None
        self.czlonkowie = True  # intencja Server Members (do losowania rang i powitań)
        self.tresc = True  # intencja Message Content (dziennik linków, blokada zaproszeń)
        self.store = Store(hass, 1, f"{DOMAIN}.{klucz}")
        self.dane: dict[str, Any] = {"serwery": {}}
        self._nowy_klient()

    def _nowy_klient(self) -> None:
        intents = nextcord.Intents.default()
        intents.members = self.czlonkowie
        intents.message_content = self.tresc
        self.client = nextcord.Client(intents=intents, activity=nextcord.Game("🏠 Pilnuję domu"))
        self._rejestruj()

    def serwer(self, gid: int) -> dict:
        return self.dane["serwery"].setdefault(str(gid), {"kanal": None, "rangi": [], "losowanie": None, "nagrody": []})

    async def zapisz(self) -> None:
        await self.store.async_save(self.dane)

    # ------------------------------------------------------------------ cykl życia
    async def start(self) -> None:
        try:  # diagnostyka głosu: Discord wymaga szyfrowania DAVE (kod 4017 bez niego)
            import nextcord as _nc
            from nextcord import voice_client as _vc

            _dave = getattr(_vc, "has_dave", False)
            _LOGGER.warning("Głos: nextcord %s, DAVE %s, PyNaCl %s", _nc.__version__, _dave, getattr(_vc, "has_nacl", "?"))
        except Exception as err:  # noqa: BLE001
            _LOGGER.warning("Głos: diagnostyka nieudana: %s", err)
        self.dane = await self.store.async_load() or {"serwery": {}}
        self.dane.setdefault("serwery", {})
        self._task = self.hass.async_create_background_task(self._start_z_zapasem(), f"{DOMAIN}_bot")

    async def _start_z_zapasem(self) -> None:
        """Najpierw odbierz pracę od kopii na GitHubie (jeśli działa), potem łącz z Discordem."""
        from . import zapas as ZP

        await ZP.przed_startem(self)
        if os.environ.get("ZAPAS_TEST") == "1":
            _LOGGER.warning("ZAPAS_TEST: integracja wczytana, bot NIE łączy się z Discordem")
            return
        self._zapas_task = self.hass.async_create_background_task(ZP.petla(self), f"{DOMAIN}_zapas")
        await self._petla()

    async def _petla(self) -> None:
        opoznienie = 5
        while True:
            try:
                await self.client.start(self.token, reconnect=True)
                return
            except nextcord.PrivilegedIntentsRequired:
                if self.tresc:
                    _LOGGER.warning("Włącz 'Message Content Intent' w Discord Developer Portal (Bot) – bez tego nie ma dziennika linków")
                    persistent_notification.async_create(
                        self.hass,
                        "Żeby bot widział linki (dziennik linków i usuwanie zaproszeń do innych serwerów), włącz w "
                        "[Discord Developer Portal](https://discord.com/developers/applications) → Twoja aplikacja → **Bot** → "
                        "**Message Content Intent** i przeładuj integrację. Reszta bota działa normalnie.",
                        title="Discord – bot domowy", notification_id=f"{DOMAIN}_intencja_tresc",
                    )
                    self.tresc = False
                    self._nowy_klient()
                    continue
                _LOGGER.warning("Włącz 'Server Members Intent' w Discord Developer Portal (Bot) – na razie losuję spośród piszących")
                persistent_notification.async_create(
                    self.hass,
                    "Żeby bot mógł losować rangi spośród wszystkich osób na serwerze i witać nowych, włącz w "
                    "[Discord Developer Portal](https://discord.com/developers/applications) → Twoja aplikacja → **Bot** → "
                    "**Server Members Intent** i przeładuj integrację. Bez tego losuje spośród osób, które ostatnio pisały.",
                    title="Discord – bot domowy", notification_id=f"{DOMAIN}_intencja",
                )
                self.czlonkowie = False
                self._nowy_klient()
                continue
            except nextcord.LoginFailure:
                _LOGGER.error("Discord odrzucił token bota – sprawdź go w konfiguracji integracji")
                return
            except asyncio.CancelledError:
                raise
            except Exception as err:  # noqa: BLE001
                _LOGGER.warning("Bot Discord rozłączony (%s), ponawiam za %s s", err, opoznienie)
                self._ustaw(False)
                await asyncio.sleep(opoznienie)
                opoznienie = min(opoznienie * 2, 300)
                try:
                    await self.client.close()
                except Exception:  # noqa: BLE001
                    pass
                self._nowy_klient()

    async def stop(self) -> None:
        try:
            await self.client.close()
        finally:
            if self._task:
                self._task.cancel()
            zt = getattr(self, "_zapas_task", None)
            if zt and zt is not asyncio.current_task():
                zt.cancel()
            self._ustaw(False)

    def usuniecie(self) -> dict | None:
        """Kiedy i skąd bota ostatnio usunięto (z zapisu albo – dla starszych przypadków – z dziennika serwera)."""
        if self.dane.get("usuniety"):
            return self.dane["usuniety"]
        ja = str(self.client.user.id) if self.client.user else None
        best = None
        for gid, s in self.dane.get("serwery", {}).items():
            for w in s.get("logi") or []:
                if w.get("r") == "wyjscie" and ja and str(w.get("kto_id")) == ja and (best is None or w.get("t", "") > best["t"]):
                    best = {"serwer": s.get("nazwa") or "", "id": gid, "t": w.get("t", "")}
                    break
        return best

    async def kto_usunal(self, guild) -> dict | None:
        """Po powrocie na serwer: kto wcześniej wyrzucił/zbanował bota (dziennik zdarzeń, jeśli bot go widzi)."""
        if not guild.me.guild_permissions.view_audit_log:
            return None
        A = nextcord.AuditLogAction
        nazwy = {A.kick: "wyrzucił(a)", A.ban: "zbanował(a)"}
        async for w in guild.audit_logs(limit=100):
            if w.action in nazwy and getattr(w.target, "id", None) == guild.me.id:
                return {"kto": str(w.user), "kto_id": str(w.user.id), "bot": bool(getattr(w.user, "bot", False)),
                        "co": nazwy[w.action], "powod": (w.reason or "")[:300], "t": w.created_at.isoformat()}
        return None

    @staticmethod
    def kiedy_usuniety(us: dict) -> str:
        t = dt_util.parse_datetime(us.get("t") or "")
        return f"{dt_util.as_local(t):%d.%m o %H:%M}" if t else ""

    @property
    def ile_serwerow(self) -> int:
        return len(self.client.guilds) if self.polaczony else 0

    @callback
    def _ustaw(self, stan: bool) -> None:
        self.polaczony = stan
        async_dispatcher_send(self.hass, SYGNAL)

    # ------------------------------------------------------------------ pomocnicze
    def wolno(self, uid: int) -> bool:
        return uid in self.uzytkownicy

    def _dzis(self) -> date:
        return dt_util.now().date()

    def _encje(self, zapytanie: str) -> list[str]:
        q = (zapytanie or "").lower()
        out = []
        for st in self.hass.states.async_all():
            if not async_should_expose(self.hass, conversation.DOMAIN, st.entity_id):
                continue
            nazwa = st.name or st.entity_id
            if q in st.entity_id.lower() or q in nazwa.lower():
                out.append(st.entity_id)
            if len(out) >= 25:
                break
        return out

    def _opis(self, eid: str) -> str:
        st = self.hass.states.get(eid)
        if st is None:
            return f"Nie znam encji `{eid}`."
        jedn = st.attributes.get("unit_of_measurement") or ""
        return f"**{st.name}**: {st.state} {jedn}".strip()

    async def _odmow(self, inter: nextcord.Interaction) -> None:
        await inter.response.send_message("🔒 Tylko domownicy mogą sterować domem.", ephemeral=True)

    def _agenci(self) -> list[str]:
        """Kolejność asystentów: ustawiony w opcjach → Claude → domyślny pipeline → reszta (zapas przy błędach)."""
        out: list[str] = []
        if self.agent_id:
            out.append(self.agent_id)
        try:
            from homeassistant.components.assist_pipeline import async_get_pipeline, async_get_pipelines

            potoki = list(async_get_pipelines(self.hass))
            claude = [p.conversation_engine for p in potoki if "claude" in (p.name or "").lower() and "zofia" not in (p.name or "").lower()]
            out += claude + [async_get_pipeline(self.hass).conversation_engine] + [p.conversation_engine for p in potoki]
        except Exception:  # noqa: BLE001
            pass
        wynik = []
        for a in out:
            if a and a not in wynik:
                wynik.append(a)
        return wynik or [None]

    async def zapytaj(self, tekst: str, klucz) -> str:
        ostatni_blad = None
        for agent in self._agenci():
            rozmowa = self._rozmowy.get((klucz, agent))
            try:
                wynik = await conversation.async_converse(self.hass, tekst, rozmowa, Context(), language="pl", agent_id=agent)
            except Exception as err:  # noqa: BLE001
                ostatni_blad = str(err)
                _LOGGER.debug("Asystent %s nie odpowiedział: %s", agent, err)
                continue
            mowa = wynik.response.speech.get("plain", {}).get("speech") if wynik.response.speech else None
            if wynik.response.response_type == intent.IntentResponseType.ERROR:
                ostatni_blad = mowa
                _LOGGER.info("Asystent %s zwrócił błąd, próbuję następnego: %s", agent, (mowa or "")[:120])
                continue
            if wynik.conversation_id:
                self._rozmowy[(klucz, agent)] = wynik.conversation_id
            return (mowa or "🤔 Nie mam odpowiedzi.")[:1990]
        return "😕 Żaden asystent teraz nie odpowiada" + (f" ({ostatni_blad[:150]})" if ostatni_blad else "") + ". Spróbuj za chwilę."

    async def wyslij(self, tresc: str, kanal_id: int | None = None, uzytkownik_id: int | None = None, tytul: str | None = None,
                     obraz: str | None = None, link: str | None = None, przycisk: str | None = None,
                     zalacznik: str | None = None, do_wlasciciela: bool = False) -> None:
        """Wiadomość albo karta (z tytułem). Opcjonalnie duży obrazek (https://… albo plik z /config), przycisk z linkiem
        i załącznik (np. filmik MP4 do 10 MB). do_wlasciciela – prywatnie do właściciela bota (z Developer Portalu)."""
        if do_wlasciciela:
            ids = sorted(getattr(self, "wlasciciele", set()))
            if not ids:
                raise ValueError("Bot jeszcze nie wie, kto jest właścicielem – poczekaj, aż się połączy")
            for uid in ids:
                await self.wyslij(tresc, None, uid, tytul, obraz, link, przycisk, zalacznik)
            return
        if uzytkownik_id:
            cel = await self.client.fetch_user(uzytkownik_id)
        else:
            kid = kanal_id or self.kanal
            if not kid:
                raise ValueError("Brak kanału – ustaw kanał powiadomień w opcjach integracji albo podaj kanal_id")
            cel = self.client.get_channel(kid) or await self.client.fetch_channel(kid)
        if link and not link.startswith("https://"):
            raise ValueError("Link musi zaczynać się od https://")
        widok = None
        if link:
            widok = nextcord.ui.View()
            widok.add_item(nextcord.ui.Button(label=(przycisk or "Otwórz")[:80], url=link))
        plik = None
        if obraz and not obraz.startswith("https://"):
            sciezka = Path(obraz)
            if not sciezka.is_absolute() or not self.hass.config.is_allowed_path(str(sciezka)) or not sciezka.is_file():
                raise ValueError("Obrazek: podaj link https://… albo istniejący plik z dozwolonego folderu (np. /config/www/…)")
            import io

            bajty = await self.hass.async_add_executor_job(sciezka.read_bytes)  # bez blokowania pętli HA
            plik = nextcord.File(io.BytesIO(bajty), filename="obraz" + (sciezka.suffix.lower() or ".png"))
        pliki = [plik] if plik else []
        if zalacznik:
            import io

            sciezka = Path(zalacznik)
            if not sciezka.is_absolute() or not self.hass.config.is_allowed_path(str(sciezka)) or not sciezka.is_file():
                raise ValueError("Plik: podaj istniejący plik z dozwolonego folderu (np. /config/www/…)")
            bajty = await self.hass.async_add_executor_job(sciezka.read_bytes)
            if len(bajty) > 10 * 1024 * 1024:
                raise ValueError(f"Plik ma {len(bajty) / 1048576:.1f} MB – Discord przyjmie od bota najwyżej 10 MB")
            pliki.append(nextcord.File(io.BytesIO(bajty), filename=sciezka.name))
        kw = {}
        if pliki:
            kw["files"] = pliki
        if widok:
            kw["view"] = widok
        if tytul or obraz:
            e = nextcord.Embed(title=(tytul or "")[:256] or None, description=tresc[:4000], color=KOLOR, url=link or None)
            if plik:
                e.set_image(url=f"attachment://{plik.filename}")
            elif obraz:
                e.set_image(url=obraz)
            await cel.send(embed=e, **kw)
        else:
            await cel.send(tresc[:2000], **kw)

    # Podbij, gdy zmieniają się pliki w awatary/ – bot jednorazowo wgra nowy awatar i baner (2: logo Webdroonix C2, 12.2026).
    AWATAR_WERSJA = 2

    async def ustaw_awatar(self) -> None:
        """Świąteczny awatar i baner 1.12–6.01, domowe przez resztę roku. Własnego awatara z portalu nie rusza."""
        u = self.client.user
        if u is None or not self.client.is_ready():
            return
        chce = "swieta" if S.sezon(self._dzis()) else "dom"
        if self.dane.get("awatar") == chce and self.dane.get("awatar_wersja") == self.AWATAR_WERSJA:
            return
        if u.avatar is not None and self.dane.get("awatar_hash") != u.avatar.key:
            return
        plik = Path(__file__).parent / "awatary" / f"{chce}.png"
        dane = await self.hass.async_add_executor_job(plik.read_bytes)
        try:
            await u.edit(avatar=dane)
        except nextcord.HTTPException as err:
            _LOGGER.debug("Nie udało się zmienić awatara: %s", err)
            return
        self.dane["awatar"] = chce
        self.dane["awatar_wersja"] = self.AWATAR_WERSJA
        self.dane["awatar_hash"] = self.client.user.avatar.key if self.client.user.avatar else None
        await self.zapisz()
        _LOGGER.info("Ustawiono awatar bota: %s", chce)
        await self._ustaw_baner(chce)

    async def _ustaw_baner(self, chce: str) -> None:
        """Baner profilu bota (awatary/baner-<swieta|dom>.png). Błąd nie przeszkadza – awatar i tak jest ustawiony."""
        import base64

        from nextcord.http import Route

        plik = Path(__file__).parent / "awatary" / f"baner-{chce}.png"
        if not plik.is_file():
            return
        try:
            dane = await self.hass.async_add_executor_job(plik.read_bytes)
            await self.client.http.request(Route("PATCH", "/users/@me"), json={"banner": "data:image/png;base64," + base64.b64encode(dane).decode()})
            _LOGGER.info("Ustawiono baner bota: %s", chce)
        except Exception as err:  # noqa: BLE001
            _LOGGER.warning("Nie udało się ustawić banera bota: %s", err)

    async def aktualizuj_status(self) -> None:
        d = self._dzis()
        if self.dane.get("status_wlasny"):
            if self.client.is_ready():
                await self.client.change_presence(activity=nextcord.CustomActivity(name=self.dane["status_wlasny"]))
            return
        if d.month == 12 and d.day < 24:
            txt = f"🎄 Do Wigilii: {S.dni(S.do_wigilii(d))}"
        elif d.month == 12 and d.day in (24, 25, 26):
            txt = "🎄 Wesołych Świąt!"
        elif d.month == 12 and d.day == 31:
            txt = "🥂 Sylwester!"
        else:
            sw = S.swieto_dzis(d)
            txt = f"{sw[2]} {sw[1]}" if sw else "🏠 Pilnuję domu"
        if self.client.is_ready():
            await self.client.change_presence(activity=nextcord.Game(txt))

    def _kanaly(self) -> list[int]:
        k = {int(v["kanal"]) for v in self.dane["serwery"].values() if v.get("kanal")}
        if self.kanal:
            k.add(self.kanal)
        return list(k)

    async def wpis_na_kanal(self, kid: int, d) -> bool:
        """Okienko adwentowe + święto dnia na jeden kanał; zapamiętuje, gdzie dziś doszło (do nadrabiania)."""
        try:
            if d.month == 12 and d.day <= 24:
                await self.wyslij_embed(SW.okienko(d), kid, SW.plik(d))
            sw = S.swieto_dzis(d)
            syl = SW.sylwester(d, sw)
            if syl:
                await self.wyslij_embed(syl[0], kid, syl[1])
            elif sw and not (d.month == 12 and d.day == 24):
                await self.wyslij_embed(nextcord.Embed(title=f"{sw[2]} {sw[1]}", description=sw[3], color=KOLOR_SW), kid)
        except Exception:  # noqa: BLE001
            _LOGGER.exception("Nie mogę wysłać wpisu na kanał %s", kid)
            return False
        self.dane.setdefault("wpis_kanaly", {})[str(kid)] = d.isoformat()
        await self.zapisz()
        return True

    async def nadrob_wpis(self, guild) -> None:
        """Po powrocie na serwer: dzisiejsze okienko/święto, jeśli przez nieobecność nie doszło."""
        d = self._dzis()
        if self.dane.get("codzienny_dzien") != d.isoformat():
            return  # dzisiejszy wpis jeszcze przed nami – wyśle się normalnie
        kid = self.serwer(guild.id).get("kanal")
        if kid and self.dane.get("wpis_kanaly", {}).get(str(kid)) != d.isoformat() and guild.get_channel(int(kid)):
            _LOGGER.warning("Nadrabiam dzisiejszy wpis dnia na serwerze %s", guild.name)
            await self.wpis_na_kanal(int(kid), d)
        from . import QUIZ_GODZINA

        teraz = dt_util.now()
        if (S.sezon(d) and self.dane.get("quiz_dzien") == d.isoformat() and (teraz.hour, teraz.minute) >= QUIZ_GODZINA
                and self.dane.get("quiz_serwery", {}).get(str(guild.id)) != d.isoformat()):
            _LOGGER.warning("Nadrabiam dzisiejszy quiz dnia na serwerze %s", guild.name)
            await ZB.quiz_dnia(self, [guild])

    async def codzienny_wpis(self) -> None:
        """Okienko adwentowe 1–24.12, życzenia w polskie święta, cotygodniowe losowanie rang."""
        if not self.client.is_ready():
            return
        d = self._dzis()
        if self.dane.get("codzienny_dzien") == d.isoformat():
            return  # już był dziś (np. nadrobiony po restarcie)
        self.dane["codzienny_dzien"] = d.isoformat()
        await self.zapisz()
        for kid in self._kanaly():
            await self.wpis_na_kanal(kid, d)
        for gid, dane in list(self.dane["serwery"].items()):
            ost = dane.get("losowanie")
            if dane.get("rangi") and not dane.get("bez_losowania") and (not ost or dt_util.utcnow() - dt_util.parse_datetime(ost) >= timedelta(days=7, hours=-2)):
                g = self.client.get_guild(int(gid))
                if g:
                    try:
                        await self.losuj(g)
                    except Exception:  # noqa: BLE001
                        _LOGGER.exception("Losowanie rang nie powiodło się")
        from . import fb as FB

        try:
            swiateczny = await FB.codziennie(self)
        except Exception:  # noqa: BLE001
            _LOGGER.exception("Facebook – codzienne zadania nie powiodły się")
            swiateczny = False
        if d.month == 12 and d.day <= 24 and not swiateczny:
            e = SW.okienko(d)
            tekst = re.sub(r"\*\*|__|`", "", f"{e.title}\n\n{e.description or ''}")
            await FB.auto(self, "adwent", tekst + "\n\n🎄 Cały kalendarz adwentowy Home Assistanta:", STRONA)
        await self.aktualizuj_status()

    async def quiz_wpis(self) -> None:
        """Quiz dnia w sezonie świątecznym – osobno od okienka (okienko o północy, quiz o 10:00)."""
        if not self.client.is_ready():
            return
        d = self._dzis()
        if not S.sezon(d) or self.dane.get("quiz_dzien") == d.isoformat():
            return
        self.dane["quiz_dzien"] = d.isoformat()
        await self.zapisz()
        try:
            await ZB.quiz_dnia(self)
        except Exception:  # noqa: BLE001
            _LOGGER.exception("Quiz dnia nie powiódł się")

    async def wyslij_embed(self, e: nextcord.Embed, kid: int | None = None, plik: nextcord.File | None = None) -> None:
        kid = kid or self.kanal
        kanal = self.client.get_channel(kid) or await self.client.fetch_channel(kid)
        await kanal.send(embed=e, file=plik or nextcord.utils.MISSING)

    # ------------------------------------------------------------------ rangi na 7 dni
    async def kandydaci(self, g: nextcord.Guild) -> list[nextcord.Member]:
        if self.czlonkowie and g.members:
            return [m for m in g.members if not m.bot]
        autorzy: dict[int, nextcord.Member] = {}
        for ch in g.text_channels:
            if not ch.permissions_for(g.me).read_message_history:
                continue
            try:
                async for msg in ch.history(limit=150, after=dt_util.utcnow() - timedelta(days=30)):
                    if isinstance(msg.author, nextcord.Member) and not msg.author.bot:
                        autorzy[msg.author.id] = msg.author
            except nextcord.HTTPException:
                continue
        return list(autorzy.values())

    async def losuj(self, g: nextcord.Guild, tylko: nextcord.Role | None = None) -> list[str]:
        dane = self.serwer(g.id)
        dane.pop("bez_losowania", None)
        role = [tylko] if tylko else [r for r in (g.get_role(int(i)) for i in dane.get("rangi", [])) if r]
        role = [r for r in role if SW.bezpieczna(r) and r < g.me.top_role]
        if not role:
            return []
        await self.wygas(g, wszystko=tylko is None, rola=tylko)
        ludzie = await self.kandydaci(g)
        random.shuffle(ludzie)
        if not ludzie:
            return []
        do = dt_util.utcnow() + timedelta(days=7)
        wynik = []
        for i, r in enumerate(role):
            m = ludzie[i % len(ludzie)]
            await m.add_roles(r, reason="Świąteczne losowanie rang na 7 dni")
            dane["nagrody"].append({"u": m.id, "r": r.id, "do": do.isoformat()})
            wynik.append(f"{m.mention} → **{r.name}**")
        if tylko is None:
            dane["losowanie"] = dt_util.utcnow().isoformat()
        await self.zapisz()
        e = nextcord.Embed(title="🎲 Losowanie rang na 7 dni!", color=KOLOR_SW, description="\n".join(wynik) + f"\n\nRangi wygasają <t:{int(do.timestamp())}:R>. Gratulacje! 🎁")
        kid = dane.get("kanal") or self.kanal
        if kid:
            try:
                await self.wyslij_embed(e, int(kid))
            except Exception:  # noqa: BLE001
                _LOGGER.warning("Nie mogę ogłosić losowania na kanale %s", kid)
        return wynik

    async def wygas(self, g: nextcord.Guild | None = None, wszystko: bool = False, rola: nextcord.Role | None = None) -> None:
        """Zdejmuje rangi, którym minęło 7 dni (albo wszystkie / jedną przed nowym losowaniem)."""
        teraz = dt_util.utcnow()
        zmiana = False
        for gid, dane in self.dane["serwery"].items():
            if g and int(gid) != g.id:
                continue
            gg = g or self.client.get_guild(int(gid))
            if not gg:
                continue
            zostaje = []
            for n in dane.get("nagrody", []):
                koniec = wszystko or (rola and n["r"] == rola.id) or dt_util.parse_datetime(n["do"]) <= teraz
                if not koniec:
                    zostaje.append(n)
                    continue
                zmiana = True
                r = gg.get_role(n["r"])
                try:
                    m = gg.get_member(n["u"]) or await gg.fetch_member(n["u"])
                    if r and m and r in m.roles:
                        await m.remove_roles(r, reason="Minęło 7 dni")
                except nextcord.HTTPException:
                    pass
            dane["nagrody"] = zostaje
        if zmiana:
            await self.zapisz()

    # ------------------------------------------------------------------ zdarzenia i komendy
    def _rejestruj(self) -> None:
        c = self.client
        bot = self
        SW.rejestruj(c, bot)
        ZB.rejestruj(c, bot)
        LC.rejestruj(c, bot)
        WD.rejestruj(c, bot)
        PB.rejestruj(c, bot)
        MZ.rejestruj(c, bot)
        from . import glos as GL
        from . import donaty_stream as DS

        GL.rejestruj(c, bot)
        DS.rejestruj(c, bot)
        WF.rejestruj(c, bot)
        SZ.rejestruj(c, bot)
        ST.rejestruj(c, bot)
        from . import fb as FB
        from . import logi as LG

        FB.rejestruj(c, bot)
        LG.rejestruj(c, bot)
        from . import ankiety as AN

        AN.rejestruj(c, bot)
        from . import film as FM

        FM.rejestruj(c, bot)
        from . import boost as BS

        BS.rejestruj(c, bot)
        from . import sugestie as SG

        SG.rejestruj(c, bot)
        from . import donaty as DN

        DN.rejestruj(c, bot)
        from . import tickety as TK
        from . import konkursy as KK

        TK.rejestruj(c, bot)
        KK.rejestruj(c, bot)
        from . import ochrona as OC

        OC.rejestruj(c, bot)
        from . import zasady as ZS

        ZS.rejestruj(c, bot)
        from . import poziomy as PZ
        from . import urodziny as UR
        from . import przypomnienia as PR
        from . import kanaly as KN

        PZ.rejestruj(c, bot)
        UR.rejestruj(c, bot)
        PR.rejestruj(c, bot)
        KN.rejestruj(c, bot)
        from . import ekonomia as EK
        from . import gry as GR
        from . import pamiec as PM

        EK.rejestruj(c, bot)
        GR.rejestruj(c, bot)
        PM.rejestruj(c, bot)

        @c.event
        async def on_ready():
            info = await c.application_info()
            wlasciciele = {m.id for m in info.team.members} if info.team else {info.owner.id}
            bot.uzytkownicy |= wlasciciele
            bot.wlasciciele = wlasciciele
            bot.nazwa = str(c.user)
            bot.zaproszenie = (
                f"https://discord.com/oauth2/authorize?client_id={c.user.id}&scope=bot%20applications.commands&permissions={UPRAWNIENIA}"
            )
            _LOGGER.info("Bot Discord %s połączony, serwery: %s", c.user, len(c.guilds))
            if not c.guilds:
                us = bot.usuniecie()
                kiedy = (f" Usunięto go z serwera{' **' + us['serwer'] + '**' if us.get('serwer') else ''} {bot.kiedy_usuniety(us)}." if us else "")
                _LOGGER.warning("Bot Discord %s nie jest na żadnym serwerze – trzeba go zaprosić ponownie", c.user)
                persistent_notification.async_create(
                    bot.hass,
                    f"Bot **{c.user}** działa, ale nie jest na żadnym serwerze.{kiedy}\n\n[Dodaj go do swojego serwera Discord]({bot.zaproszenie})",
                    title="Discord – bot domowy",
                    notification_id=f"{DOMAIN}_zaproszenie",
                )
            else:
                persistent_notification.async_dismiss(bot.hass, f"{DOMAIN}_zaproszenie")
                for g in c.guilds:
                    bot.serwer(g.id)["nazwa"] = g.name
            bot._ustaw(True)
            await bot.aktualizuj_status()
            try:
                await LC.aktualizuj_kanaly(bot)
            except Exception:  # noqa: BLE001
                _LOGGER.debug("Licznik", exc_info=True)
            for g in c.guilds:  # wpis/quiz, które przepadły, gdy bota nie było na serwerze
                try:
                    await bot.nadrob_wpis(g)
                except Exception:  # noqa: BLE001
                    _LOGGER.debug("Nadrabianie wpisu", exc_info=True)
            try:
                await bot.ustaw_awatar()
            except Exception:  # noqa: BLE001
                _LOGGER.debug("Awatar", exc_info=True)

        async def on_guild_remove(guild):
            """Bot wyrzucony / zbanowany / serwer usunięty – bez tego wyglądał na „połączony”, a nic nie robił."""
            bot.dane["usuniety"] = {"serwer": guild.name, "id": str(guild.id), "t": dt_util.now().isoformat()}
            await bot.zapisz()
            _LOGGER.warning("Bot Discord usunięty z serwera %s (%s)", guild.name, guild.id)
            persistent_notification.async_create(
                bot.hass,
                f"Bot **{c.user}** został usunięty z serwera **{guild.name}** ({dt_util.now():%d.%m o %H:%M}) – wyrzucił albo zbanował go "
                f"ktoś z uprawnieniami (albo bot ochronny). Sam nie wróci.\n\n[Zaproś go z powrotem]({bot.zaproszenie}) – jeśli ma bana, "
                "najpierw zdejmij go w Ustawieniach serwera → Bany.",
                title="Discord – bot usunięty z serwera",
                notification_id=f"{DOMAIN}_usuniety",
            )
            bot.hass.bus.async_fire(f"{DOMAIN}_usuniety", {"serwer": guild.name, "serwer_id": str(guild.id), "zaproszenie": bot.zaproszenie})
            bot._ustaw(bot.polaczony)

        async def on_guild_join(guild):
            bot.dane.pop("usuniety", None)
            await bot.zapisz()
            _LOGGER.warning("Bot Discord dołączył do serwera %s (%s)", guild.name, guild.id)
            for nid in ("usuniety", "zaproszenie"):
                persistent_notification.async_dismiss(bot.hass, f"{DOMAIN}_{nid}")
            kto = None
            try:
                kto = await bot.kto_usunal(guild)
            except Exception:  # noqa: BLE001
                _LOGGER.debug("Dziennik zdarzeń", exc_info=True)
            if kto:
                bot.dane["kto_usunal"] = kto
                await bot.zapisz()
                t = dt_util.parse_datetime(kto["t"])
                opis = (f"🔎 Sprawdziłam dziennik zdarzeń **{guild.name}**: {dt_util.as_local(t):%d.%m o %H:%M} "
                        f"**{kto['kto']}**{' (bot)' if kto['bot'] else ''} {kto['co']} mnie z serwera"
                        + (f" – powód: „{kto['powod']}”" if kto["powod"] else " (bez podanego powodu)") + ".")
                if kto["bot"]:
                    opis += ("\nTo najpewniej jego ochrona antyraidowa/anti-nuke. Dodaj mnie (i moją rangę) do białej listy "
                             "w jego ustawieniach ochrony, inaczej może mnie wyrzucić znowu.")
                _LOGGER.warning("Bota wcześniej usunął: %s (%s), powód: %s", kto["kto"], kto["co"], kto["powod"])
                for uid in getattr(bot, "wlasciciele", set()):
                    try:
                        await (await c.fetch_user(uid)).send(opis)
                    except Exception:  # noqa: BLE001
                        _LOGGER.debug("PV do właściciela", exc_info=True)
            bot.hass.bus.async_fire(f"{DOMAIN}_dolaczyl", {"serwer": guild.name, "serwer_id": str(guild.id),
                                                          "kto_usunal": kto["kto"] if kto else "", "powod": kto["powod"] if kto else ""})
            bot._ustaw(bot.polaczony)
            try:
                await LC.aktualizuj_kanaly(bot)
            except Exception:  # noqa: BLE001
                _LOGGER.debug("Licznik", exc_info=True)
            try:
                await bot.nadrob_wpis(guild)
            except Exception:  # noqa: BLE001
                _LOGGER.debug("Nadrabianie wpisu", exc_info=True)

        c.add_listener(on_guild_remove)
        c.add_listener(on_guild_join)

        @c.event
        async def on_disconnect():
            bot._ustaw(False)

        @c.event
        async def on_resumed():
            bot._ustaw(True)

        @c.event
        async def on_message(msg: nextcord.Message):
            if msg.author.bot or c.user is None:
                return
            prywatna = isinstance(msg.channel, nextcord.DMChannel)
            if not prywatna:
                try:
                    from .godzina2137 import na_wiadomosc

                    await na_wiadomosc(bot, msg)
                except Exception:  # noqa: BLE001
                    _LOGGER.debug("2137 – reakcja na wiadomość nie wyszła", exc_info=True)
            from . import pamiec as PM
            from . import rozmowa as RZ

            if RZ.czy_glosowa(msg):
                if RZ.czy_odpowiadac(bot, msg):
                    try:
                        await RZ.obsluz(bot, msg)
                    except Exception:  # noqa: BLE001
                        _LOGGER.warning("Rozmowa głosowa", exc_info=True)
                return
            if not prywatna and c.user not in msg.mentions and not PM.imie_w_tekscie(bot, msg):
                return
            tekst = msg.content.replace(f"<@{c.user.id}>", "").replace(f"<@!{c.user.id}>", "").strip()
            self.hass.bus.async_fire(
                f"{DOMAIN}_wiadomosc",
                {"uzytkownik": str(msg.author), "uzytkownik_id": msg.author.id, "kanal_id": msg.channel.id, "tresc": tekst, "domownik": bot.wolno(msg.author.id)},
            )
            if not tekst:
                await msg.reply("Cześć! 👋 Jestem Grażyna – helpop serwera. Napisz, w czym pomóc, albo wpisz `/pomoc`. "
                                "Jeśli potrzebujesz administracji – napisz o co chodzi, przekażę 🙂")
                return
            from . import helpop as HP

            async with msg.channel.typing():
                odp = await HP.odpowiedz(bot, msg, tekst)
            await msg.reply(odp, allowed_mentions=nextcord.AllowedMentions.none())
            if not prywatna:  # siedzi na głosowym → odpowiedź też na głos
                from . import glos as GL

                ch = GL.na_glosowym(msg.author)
                if ch:
                    try:
                        await GL.mow(bot, msg.guild, odp, ch, msg.channel)
                    except Exception:  # noqa: BLE001
                        _LOGGER.warning("Głos – odpowiedź nie przeczytana", exc_info=True)

        # --- dla wszystkich
        @c.slash_command(name="pomoc", description="Co potrafi Grażyna_Bot")
        async def pomoc(inter: nextcord.Interaction):
            e = nextcord.Embed(title="🏠 Bot domowy", color=KOLOR, description=(
                "**Dla wszystkich**\n`/rangi` – świąteczne rangi\n`/odliczanie` – licznik do Wigilii i wydarzeń na żywo\n`/kartka` – wyślij komuś świąteczną kartkę (też prywatnie)\n`/regulamin` – zasady serwera\n`/dm` – prywatna wiadomość do kogoś z serwera\n`/swieta` – odliczanie do Wigilii i najbliższe święta\n`/adwent` – dzisiejsze okienko kalendarza\n"
                "`/sylwester` – ile do Nowego Roku\n`/zart` – suchar (w grudniu świąteczny)\n\n**Muzyka** 🎶\n`/muzyka graj` – wklej link YouTube/Spotify albo nazwę piosenki (bot wejdzie na Twój kanał głosowy)\n`/muzyka swieta` – świąteczne radio\n`/film` – wspólne oglądanie YouTube na kanale głosowym (Watch Together)\n`/donate` – wesprzyj serwer 💖 · `/wspierajacy` – ranking wspierających\n`/ticket` – prywatne zgłoszenie do administracji 🎫 · `/zamknij` – zamknij zgłoszenie\n`/konkurs` – konkurs z losowaniem 🎉 (administracja)\n`/muzyka kolejka` · `pomin` · `pauza` · `powtarzaj` · `wymieszaj` · `stop`\n`/glos powiedz` – Grażyna przeczyta tekst na głosowym 🗣️ · `/glos zapytaj` – odpowie na głos\n`/donaty` – sterowanie donatami na streamie 💸 (streamer)\n\n"
                "**Zabawy** 🎮\n`/quiz` – świąteczny quiz z punktami\n`/sniezka` – rzuć śnieżką w kogoś\n`/bombka`, `/choinka` – wspólna choinka serwera\n"
                "`/mikolajki start` · `losuj` · `moj` · `zyczenia` – losowanie prezentów\n`/ranking` – kto prowadzi\n\n"
                "**🙋 Helpop**\n`/zapytaj` – zapytaj Grażynę o serwer, zasady, komendy\nNapisz do mnie na **PV** albo oznacz `@Grażyna` – pomogę, "
                "a sprawy dla administracji (zgłoszenia, skargi, rangi, bany) przekażę adminom.\n\n"
                "**Świąteczny serwer** (domownicy / admin)\n`/zbuduj_swieta` – kanały, rangi i kalendarz adwentowy jednym kliknięciem\n"
                "`/losuj` – losowanie świątecznych rang na 7 dni (co tydzień też samo)\n`/rangi` – kto ma rangę i do kiedy\n`/wydarzenie` – nowe wydarzenie na serwerze\n`/dm_wszyscy` – prywatna wiadomość do wszystkich (albo jednej rangi)\n`/licznik` – kanał „⏳ Wigilia za X dni”\n`/przebranie` – świąteczne nazwy WSZYSTKICH kanałów i rang (i powrót)\n`/rangi_zabierz` – zabierz wszystkim świąteczne rangi\n`/weryfikacja` – nowi widzą tylko #weryfikacja, dopóki nie klikną przycisku\n`/warn`, `/warny`, `/warn_usun` – ostrzeżenia (3 w 30 dni = wyciszenie 1 h)\n`/ankieta` – ankieta z przyciskami i wynikami na żywo\n`/streamy dodaj` · `kanaly` – ogłaszaj streamy i filmy; osobne kanały ▶️youtube 🟣twitch 🟢kick\n`/promuj dodaj` – promuj kanał osoby z serwera (ogłoszenie ją oznaczy)\n`/usun_swieta` – sprzątanie po świętach"))
            e.add_field(name="🆕 Grażyna 2.0", inline=False, value=(
                "🎙️ **Rozmowa na głos** – nagraj wiadomość głosową (mikrofon w czacie) na PV albo na czacie kanału głosowego – odpowiem na głos\n"
                "🧠 **Pamiętam Was** – `/pamiec pokaz` · `zapomnij`; zawołaj mnie po imieniu „Grażyna…”\n"
                "🪙 **Monety** – `/daily` · `/saldo` · `/przelew` · `/bogacze` · `/sklep` · `/kup` (kolory nicku!)\n"
                "🎮 **Gry** – `/wisielec` · `/kolko` (też ze mną) · `/slowko zgadnij` · `/gry ranking`"))
            e.add_field(name="✨ Nowości", inline=False, value=(
                "`/poziom` · `/top` – poziomy i XP za pisanie i rozmowy na głosowych 📈\n"
                "`/urodziny ustaw` · `lista` – bot złoży Ci życzenia 🎂\n"
                "`/przypomnij` – przypomnienie na PV albo na kanale ⏰ · `/przypomnienia` – Twoja lista\n"
                "`/kanal nazwa` · `limit` · `zamknij` · `otworz` · `oddaj` – Twój kanał z „➕ Stwórz kanał” 🔊"))
            e.add_field(name="💬 Serwer twórcy", value="[discord.gg/45AjPntgNy](https://discord.gg/45AjPntgNy) – pomysły, pomoc, zabawy", inline=False)
            e.add_field(name="👤 Autor", value="[Webdroonix](https://webdroonix.github.io/o-mnie/) – strona twórcy", inline=False)
            e.set_footer(text="Home Assistant · " + STRONA)
            await inter.response.send_message(embed=e)

        @c.slash_command(name="swieta", description="Odliczanie do Wigilii i najbliższe polskie święta")
        async def swieta_cmd(inter: nextcord.Interaction):
            d = bot._dzis()
            sw = S.swieto_dzis(d)
            n = S.do_wigilii(d)
            opis = (f"**Dziś: {sw[2]} {sw[1]}!** {sw[3]}\n\n" if sw else "") + (
                "⭐ **Dziś Wigilia!**" if n == 0 else f"🎄 Do Wigilii: **{S.dni(n)}**")
            opis += "\n\n" + "\n".join(f"{e} {nazwa} – za {S.dni((dd - d).days)}" for dd, nazwa, e, _ in S.nastepne(d, 6))
            await inter.response.send_message(embed=nextcord.Embed(title="📅 Polskie święta", description=opis, color=KOLOR_SW))

        @c.slash_command(name="adwent", description="Dzisiejsze okienko adwentowego kalendarza Home Assistanta")
        async def adwent(inter: nextcord.Interaction):
            d = bot._dzis()
            if d.month == 12 and d.day <= 24:
                e = SW.okienko(d)
                await inter.response.send_message(embed=e, file=SW.plik(d) or nextcord.utils.MISSING)
                return
            else:
                ile = (date(d.year if d.month < 12 else d.year + 1, 12, 1) - d).days
                e = nextcord.Embed(title="🎄 Kalendarz adwentowy", description=f"Pierwsze okienko otworzy się za **{S.dni(ile)}** (1 grudnia).", color=KOLOR_SW)
            e.set_footer(text=STRONA)
            await inter.response.send_message(embed=e)

        @c.slash_command(name="sylwester", description="Ile zostało do Nowego Roku")
        async def sylwester(inter: nextcord.Interaction):
            teraz = dt_util.now()
            cel = teraz.replace(year=teraz.year + 1, month=1, day=1, hour=0, minute=0, second=0, microsecond=0)
            s = int((cel - teraz).total_seconds())
            dd, h, m = s // 86400, s % 86400 // 3600, s % 3600 // 60
            txt = f"🥂 Do Nowego Roku {teraz.year + 1}: **{dd} d {h} h {m} min**" if dd else f"🎆 Do północy: **{h} h {m} min**!"
            await inter.response.send_message(txt)

        @c.slash_command(name="zart", description="Losowy suchar (w grudniu świąteczny)")
        async def zart(inter: nextcord.Interaction):
            await inter.response.send_message("😄 " + S.zart(bot._dzis()))

        # --- helpop (bez sterowania domem)
        @c.slash_command(name="zapytaj", description="Zapytaj Grażynę – pomoc na serwerze 🙋")
        async def zapytaj(inter: nextcord.Interaction, pytanie: str = nextcord.SlashOption(description="O co chcesz zapytać?", max_length=1500)):
            from . import helpop as HP

            await inter.response.defer(ephemeral=True)

            class _Msg:  # minimalny odpowiednik wiadomości dla helpopa
                author, guild, channel, jump_url = inter.user, inter.guild, inter.channel, ""

            odp = await HP.odpowiedz(bot, _Msg(), pytanie)
            await inter.followup.send(f"> {pytanie[:200]}\n{odp}"[:2000], ephemeral=True)
