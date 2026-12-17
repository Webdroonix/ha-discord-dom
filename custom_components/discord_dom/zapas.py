"""Zapasowa Grażyna – przekazywanie pracy między domowym HA a kopią na GitHub Actions.

Komunikacja wyłącznie przez Discord (PV bota z właścicielem, przypięte wiadomości, REST API z tokenem bota):
  „🏠 dom <ts> [oddaj|restart|przekaz]” – puls domowego HA (edytowana jedna wiadomość);
                           przekaz = dom sam oddaje pracę (np. zaplanowane wyłączenie prądu) – kopia startuje od razu
  „☁️ gh <ts|0>”          – puls kopii na GitHubie (0 = nie działa)
  „💾 stan <ts> <skąd>”   – zaszyfrowane dane bota (Fernet) jako załącznik stan.enc

Tryb ustala zmienna środowiskowa DISCORD_DOM_TRYB: „zapas” na GitHubie, brak = dom.
Moduł nie importuje Home Assistanta, bo używa go też skrypt startowy na GitHubie.
"""
from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import os
import time
from typing import Any

import aiohttp

_LOGGER = logging.getLogger(__name__)
API = "https://discord.com/api/v10"
PULS_DOM = "🏠 dom"
PULS_GH = "☁️ gh"
STAN = "💾 stan"
CZUWAM = "👀 czuwam"  # puls czuwania na GitHubie (gotowa kopia czeka)
CZUWANIE_ZGUBIONE = 15 * 60  # brak pulsu czuwania tyle s -> dom wznawia czuwanie przez API GitHuba
MARTWY_PO = 6 * 60  # puls kopii starszy niż 6 min = kopia nie działa
DOM_CISZA = 45  # dom milczy tyle s (bez zapowiedzianego restartu) -> kopia przejmuje
DOM_CISZA_RESTART = 6 * 60  # dom zapowiedział restart HA -> poczekaj dłużej
TRYB_ZAPAS = os.environ.get("DISCORD_DOM_TRYB") == "zapas"


class Kanal:
    """Klient REST dla kanału zapasu – domyślnie PV bota z właścicielem aplikacji.

    Wiadomości techniczne są przypięte i tylko edytowane (bez powiadomień), więc rozmowa
    z botem na PV ich nie „przewija”.
    """

    CICHO = 1 << 12  # SUPPRESS_NOTIFICATIONS

    def __init__(self, sesja: aiohttp.ClientSession, token: str, kanal_id: Any = "pv") -> None:
        self.s = sesja
        self.kid = int(kanal_id) if str(kanal_id or "").isdigit() else None
        self.h = {"Authorization": f"Bot {token}", "User-Agent": "DiscordBot (discord_dom, 1)"}
        self.ja: str | None = None

    async def _req(self, metoda: str, sciezka: str, **kw) -> Any:
        for _ in range(4):
            async with self.s.request(metoda, API + sciezka, headers=self.h, timeout=aiohttp.ClientTimeout(total=30), **kw) as r:
                if r.status == 429:
                    await asyncio.sleep(float((await r.json()).get("retry_after", 2)) + 0.2)
                    continue
                if r.status >= 400:
                    raise RuntimeError(f"Discord {metoda} {sciezka}: {r.status} {await r.text()}")
                return None if r.status == 204 else await r.json()
        raise RuntimeError("Discord: za dużo 429")

    async def kanal(self) -> int:
        if self.kid is None:
            app = await self._req("GET", "/oauth2/applications/@me")
            wl = (app.get("team") or {}).get("owner_user_id") or app["owner"]["id"]
            self.kid = int((await self._req("POST", "/users/@me/channels", json={"recipient_id": str(wl)}))["id"])
        return self.kid

    async def wiadomosci(self) -> list[dict]:
        """Przypięte wiadomości bota w kanale zapasu."""
        if self.ja is None:
            self.ja = (await self._req("GET", "/users/@me"))["id"]
        kid = await self.kanal()
        try:
            lista = [x["message"] for x in (await self._req("GET", f"/channels/{kid}/messages/pins?limit=50"))["items"]]
        except RuntimeError:
            lista = await self._req("GET", f"/channels/{kid}/pins")
        return [m for m in lista if m["author"]["id"] == self.ja]

    async def _nowa(self, **kw) -> None:
        kid = await self.kanal()
        m = await self._req("POST", f"/channels/{kid}/messages", **kw)
        await self._req("PUT", f"/channels/{kid}/pins/{m['id']}")

    async def puls(self, prefiks: str, wartosc: str) -> None:
        tresc = f"{prefiks} {wartosc}"
        for m in await self.wiadomosci():
            if m["content"].startswith(prefiks):
                if m["content"] != tresc:
                    await self._req("PATCH", f"/channels/{self.kid}/messages/{m['id']}", json={"content": tresc})
                return
        await self._nowa(json={"content": tresc, "flags": self.CICHO})

    async def odczyt(self) -> dict:
        """{'dom': (ts, oddaj), 'restart': bool, 'gh': ts, 'czuwam': ts, 'stan': (ts, skąd, url)}"""
        out: dict[str, Any] = {"dom": (0.0, False), "restart": False, "przekaz": False, "gh": 0.0, "czuwam": 0.0, "stan": None}
        for m in await self.wiadomosci():
            cz = m["content"].split()
            try:
                if m["content"].startswith(PULS_DOM):
                    out["dom"] = (float(cz[2]), "oddaj" in cz)
                    out["restart"] = "restart" in cz
                    out["przekaz"] = "przekaz" in cz
                elif m["content"].startswith(CZUWAM):
                    out["czuwam"] = float(cz[2])
                elif m["content"].startswith(PULS_GH):
                    out["gh"] = float(cz[2])
                elif m["content"].startswith(STAN) and m.get("attachments"):
                    out["stan"] = (float(cz[2]), cz[3] if len(cz) > 3 else "?", m["attachments"][0]["url"])
            except (IndexError, ValueError):
                continue
        return out

    async def wyslij_stan(self, dane: dict, klucz: str, skad: str) -> None:
        from cryptography.fernet import Fernet

        blob = Fernet(klucz.encode()).encrypt(json.dumps(dane, ensure_ascii=False).encode())
        tresc = f"{STAN} {time.time():.0f} {skad}"

        def formularz(payload: dict) -> aiohttp.FormData:
            fd = aiohttp.FormData()
            fd.add_field("payload_json", json.dumps(payload), content_type="application/json")
            fd.add_field("files[0]", blob, filename="stan.enc", content_type="application/octet-stream")
            return fd

        for m in await self.wiadomosci():
            if m["content"].startswith(STAN):
                await self._req("PATCH", f"/channels/{self.kid}/messages/{m['id']}",
                                data=formularz({"content": tresc, "attachments": [{"id": 0, "filename": "stan.enc"}]}))
                return
        await self._nowa(data=formularz({"content": tresc, "flags": self.CICHO}))

    async def pobierz_stan(self, url: str, klucz: str) -> dict:
        from cryptography.fernet import Fernet

        async with self.s.get(url, timeout=aiohttp.ClientTimeout(total=60)) as r:
            r.raise_for_status()
            return json.loads(Fernet(klucz.encode()).decrypt(await r.read()))


def dom_milczy(st: dict) -> bool:
    """Czy kopia powinna przejąć pracę (dom milczy, a kopia nie działa)."""
    teraz = time.time()
    kopia_stoi = st["gh"] == 0 or teraz - st["gh"] > MARTWY_PO
    if st.get("przekaz"):
        return kopia_stoi  # dom sam oddał pracę – nie czekaj na ciszę
    cisza = DOM_CISZA_RESTART if st.get("restart") else DOM_CISZA
    return teraz - st["dom"][0] > cisza and (st["gh"] == 0 or teraz - st["gh"] > MARTWY_PO)


def skrot(dane: dict) -> str:
    return hashlib.sha256(json.dumps(dane, sort_keys=True, ensure_ascii=False, default=str).encode()).hexdigest()


# ---------------------------------------------------------------------- w Home Assistant
async def konfig(bot) -> dict:
    """Ustawienia zapasu z .storage/discord_dom.zapas: {"kanal": id, "klucz": Fernet, "ts": ...}."""
    if getattr(bot, "_zapas_cfg", None) is None:
        sciezka = bot.hass.config.path(".storage", "discord_dom.zapas")

        def _czytaj() -> dict:
            try:
                with open(sciezka, encoding="utf-8") as f:
                    return json.load(f)
            except (OSError, ValueError):
                return {}

        bot._zapas_cfg = await bot.hass.async_add_executor_job(_czytaj)
        bot._zapas_sciezka = sciezka
    return bot._zapas_cfg


async def _zapisz_konfig(bot) -> None:
    def _pisz() -> None:
        with open(bot._zapas_sciezka, "w", encoding="utf-8") as f:
            json.dump(bot._zapas_cfg, f)

    await bot.hass.async_add_executor_job(_pisz)


async def przed_startem(bot) -> None:
    """Dom: jeśli działa kopia na GitHubie, poproś o oddanie pracy i weź jej dane."""
    z = await konfig(bot)
    if TRYB_ZAPAS or not z.get("kanal") or not z.get("klucz"):
        return
    from homeassistant.helpers.aiohttp_client import async_get_clientsession

    k = Kanal(async_get_clientsession(bot.hass), bot.token, z["kanal"])
    try:
        st = await k.odczyt()
        if time.time() - st["gh"] < MARTWY_PO:
            _LOGGER.warning("Zapas: działa kopia na GitHubie – proszę o oddanie pracy")
            await k.puls(PULS_DOM, f"{time.time():.0f} oddaj")
            for _ in range(90):  # do ~6 min
                await asyncio.sleep(4)
                st = await k.odczyt()
                if st["gh"] == 0:
                    break
            else:
                _LOGGER.error("Zapas: kopia na GitHubie nie oddała pracy w 6 min – startuję mimo to")
        if st["stan"] and st["stan"][1] == "gh" and st["stan"][0] > float(z.get("ts", 0)):
            bot.dane = await k.pobierz_stan(st["stan"][2], z["klucz"])
            bot.dane.pop("__panel__", None)
            bot.dane.setdefault("serwery", {})
            await bot.zapisz()
            z["ts"] = st["stan"][0]
            await _zapisz_konfig(bot)
            _LOGGER.warning("Zapas: wczytano dane z kopii na GitHubie (%s)", time.strftime("%H:%M", time.localtime(st["stan"][0])))
        await k.puls(PULS_DOM, f"{time.time():.0f}")
    except Exception:  # noqa: BLE001 – zapas nigdy nie może zablokować bota
        _LOGGER.exception("Zapas: przekazanie pracy nie powiodło się")


async def petla(bot) -> None:
    """Puls + kopia danych co 10 min (dom), a na GitHubie też oddawanie pracy i zmiana zmiany przed limitem 6 h."""
    z = await konfig(bot)
    if not z.get("kanal") or not z.get("klucz"):
        return
    from homeassistant.helpers.aiohttp_client import async_get_clientsession

    k = Kanal(async_get_clientsession(bot.hass), bot.token, z["kanal"])
    start, ostatni, n = time.time(), None, 0
    limit = max(float(os.environ.get("ZAPAS_LIMIT_MIN") or 320), 30) * 60
    link_wyslany = not os.environ.get("ZAPAS_URL")
    while True:
        try:
            if TRYB_ZAPAS:
                await k.puls(PULS_GH, f"{time.time():.0f}")
                if not link_wyslany and bot.client.is_ready():
                    link_wyslany = await _wyslij_link(bot)
                dom_ts, oddaj = (await k.odczyt())["dom"]
                koniec = (oddaj and dom_ts > start) or (time.time() - start > limit)
                if koniec or n % 30 == 0:
                    panel = await bot.hass.async_add_executor_job(_czytaj_panel, bot.hass.config.path(".storage", "discord_dom.panel"))
                    paczka = {**bot.dane, "__panel__": panel} if panel else bot.dane
                    h = skrot(paczka)
                    if h != ostatni or koniec:
                        await k.wyslij_stan(paczka, z["klucz"], "gh")
                        ostatni = h
                if koniec:
                    powod = "dom wrócił" if oddaj and dom_ts > start else "limit czasu GitHuba"
                    _LOGGER.warning("Zapas: kończę (%s)", powod)
                    await _nastepna_zmiana()  # limit: kolejna kopia; powrót domu: znowu czuwanie
                    await k.puls(PULS_GH, "0")
                    await bot.stop()
                    bot.hass.async_create_task(bot.hass.async_stop(0))
                    return
            else:
                if n % 2 == 1 and time.time() - (await k.odczyt())["gh"] < 90:
                    # kopia pracuje, choć dom żyje (np. wrócił internet po awarii) – odbierz pracę, żeby nie było dwóch botów
                    await _odbierz(bot)
                await k.puls(PULS_DOM, f"{time.time():.0f}")
                if n % 10 == 5:
                    await _pilnuj_czuwania(bot, k)
                if n % 20 == 0 and time.time() - (await k.odczyt())["gh"] > MARTWY_PO:
                    panel = await bot.hass.async_add_executor_job(_czytaj_panel, bot.hass.config.path(".storage", "discord_dom.panel"))
                    paczka = {**bot.dane, "__panel__": panel} if panel else bot.dane
                    h = skrot(paczka)
                    if h != ostatni:
                        await k.wyslij_stan(paczka, z["klucz"], "dom")
                        ostatni = h
        except asyncio.CancelledError:
            raise
        except Exception:  # noqa: BLE001
            _LOGGER.warning("Zapas: błąd pulsu", exc_info=True)
        n += 1
        await asyncio.sleep(20 if TRYB_ZAPAS else 15)


async def _odbierz(bot) -> None:
    """Dom: rozłącz bota, poproś kopię o oddanie pracy (z danymi) i połącz się ponownie."""
    _LOGGER.warning("Zapas: kopia na GitHubie pracuje, a dom działa – odbieram pracę")
    try:
        await bot.client.close()
    except Exception:  # noqa: BLE001
        pass
    if bot._task:
        bot._task.cancel()
    await przed_startem(bot)
    bot._nowy_klient()
    bot._task = bot.hass.async_create_background_task(bot._petla(), "discord_dom_bot")


async def _nastepna_zmiana() -> None:
    """GitHub Actions: uruchom następny przebieg (czeka w kolejce, aż ten się skończy)."""
    repo, tok = os.environ.get("GITHUB_REPOSITORY"), os.environ.get("GITHUB_TOKEN")
    if not repo or not tok:
        return
    async with aiohttp.ClientSession() as s, s.post(
        f"https://api.github.com/repos/{repo}/actions/workflows/zapas.yml/dispatches",
        headers={"Authorization": f"Bearer {tok}", "Accept": "application/vnd.github+json"},
        json={"ref": os.environ.get("GITHUB_REF_NAME", "main")},
    ) as r:
        _LOGGER.warning("Zapas: następna zmiana na GitHubie – HTTP %s", r.status)


async def przekaz(bot) -> str:
    """Dom: oddaj pracę kopii na GitHubie od razu (np. za chwilę wyłączą prąd).

    Wysyła świeże dane, ustawia puls „przekaz”, czeka aż kopia ruszy (maks. 5 min) i wyłącza bota w domu.
    Po powrocie prądu HA startuje od nowa i sam odbiera pracę (przed_startem → „oddaj”).
    """
    z = await konfig(bot)
    if TRYB_ZAPAS or not z.get("kanal") or not z.get("klucz"):
        return "zapas nie jest skonfigurowany"
    from homeassistant.helpers.aiohttp_client import async_get_clientsession

    k = Kanal(async_get_clientsession(bot.hass), bot.token, z["kanal"])
    st = await k.odczyt()
    if time.time() - st["gh"] < MARTWY_PO:
        return "kopia już pracuje"
    if time.time() - st["czuwam"] > CZUWANIE_ZGUBIONE:
        await _pilnuj_czuwania(bot, k)
        return "kopia nie czuwa – nie oddaję pracy (bot zostaje w domu)"
    zt = getattr(bot, "_zapas_task", None)
    if zt:
        zt.cancel()  # bez tego dom dalej wysyłałby zwykły puls
    panel = await bot.hass.async_add_executor_job(_czytaj_panel, bot.hass.config.path(".storage", "discord_dom.panel"))
    await k.wyslij_stan({**bot.dane, "__panel__": panel} if panel else bot.dane, z["klucz"], "dom")
    z["ts"] = time.time()
    await _zapisz_konfig(bot)
    await k.puls(PULS_DOM, f"{time.time():.0f} przekaz")
    _LOGGER.warning("Zapas: oddaję pracę kopii na GitHubie")
    for _ in range(60):  # do 5 min
        await asyncio.sleep(5)
        if time.time() - (await k.odczyt())["gh"] < 60:
            await bot.stop()
            bot._zapas_przekazany = True
            _LOGGER.warning("Zapas: kopia pracuje – bot w domu wyłączony do restartu/przeładowania")
            return "przekazano"
    _LOGGER.error("Zapas: kopia nie ruszyła w 5 min – bot zostaje w domu")
    await k.puls(PULS_DOM, f"{time.time():.0f}")
    bot._zapas_task = bot.hass.async_create_background_task(petla(bot), "discord_dom_zapas")
    return "kopia nie ruszyła – bot zostaje w domu"


async def zapowiedz_restart(bot) -> None:
    """Dom: HA się zamyka (restart/aktualizacja) – kopia ma poczekać dłużej, zanim przejmie."""
    z = await konfig(bot)
    if TRYB_ZAPAS or not z.get("kanal"):
        return
    from homeassistant.helpers.aiohttp_client import async_get_clientsession

    try:
        await asyncio.wait_for(Kanal(async_get_clientsession(bot.hass), bot.token, z["kanal"]).puls(PULS_DOM, f"{time.time():.0f} restart"), 8)
    except Exception:  # noqa: BLE001
        _LOGGER.debug("Zapas: nie zapisano zapowiedzi restartu", exc_info=True)


def _czytaj_panel(sciezka: str) -> dict | None:
    try:
        with open(sciezka, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


async def _wyslij_link(bot) -> bool:
    """Kopia: wyślij właścicielowi aplikacji bota link do panelu (tunel Cloudflare)."""
    try:
        info = await bot.client.application_info()
        wlasciciel = info.team.owner if info.team else info.owner
        url = os.environ["ZAPAS_URL"].rstrip("/") + "/discord_dom_panel/index.html"
        await bot.wyslij(
            "Domowy serwer nie odpowiada, więc działam z zapasowego serwera na GitHubie.\n\n"
            f"🔧 Panel (tymczasowy adres): {url}\nLogowanie hasłem – przez Discorda tu nie działa.\n"
            "Gdy dom wróci, przeniosę się z powrotem sama.",
            uzytkownik_id=wlasciciel.id, tytul="☁️ Grażyna na zapasie")
        _LOGGER.warning("Zapas: wysłano link do panelu właścicielowi")
        return True
    except Exception:  # noqa: BLE001
        _LOGGER.warning("Zapas: nie wysłano linku do panelu", exc_info=True)
        return False


async def _gh_token(bot) -> str | None:
    """Token GitHuba (fine-grained, tylko Actions na repo zapasu): z .storage/discord_dom.zapas albo secrets.yaml."""
    z = await konfig(bot)
    if z.get("gh_token"):
        return z["gh_token"]

    def _sekret() -> str | None:
        try:
            with open(bot.hass.config.path("secrets.yaml"), encoding="utf-8") as f:
                for linia in f:
                    if linia.split(":", 1)[0].strip() == "grazyna_zapas_github":
                        return linia.split(":", 1)[1].strip().strip("\"'") or None
        except OSError:
            return None
        return None

    return await bot.hass.async_add_executor_job(_sekret)


async def _kopia_startuje(bot, repo: str, token: str | None) -> bool:
    """Czy na GitHubie jest uruchomione/zakolejkowane zadanie zapasu (repo publiczne – działa też bez tokenu)."""
    from homeassistant.helpers.aiohttp_client import async_get_clientsession
    from homeassistant.util import dt as dt_util

    h = {"Accept": "application/vnd.github+json"}
    if token:
        h["Authorization"] = f"Bearer {token}"
    try:
        for stan in ("in_progress", "queued"):
            async with async_get_clientsession(bot.hass).get(
                f"https://api.github.com/repos/{repo}/actions/workflows/zapas.yml/runs",
                params={"status": stan, "per_page": "1"}, headers=h, timeout=aiohttp.ClientTimeout(total=20),
            ) as r:
                if r.status != 200:
                    continue
                for run in (await r.json()).get("workflow_runs", []):
                    start = dt_util.parse_datetime(run.get("run_started_at") or run.get("created_at") or "")
                    # tylko świeży start (do 40 min) – zawieszona kopia nie może wyciszać alarmu godzinami
                    if start and (dt_util.utcnow() - start).total_seconds() < 40 * 60:
                        return True
    except Exception:  # noqa: BLE001 – brak sieci: zachowaj się jak dotąd
        return False
    return False


async def _pilnuj_czuwania(bot, k: Kanal) -> None:
    """Dom: jeśli czuwanie na GitHubie zniknęło (przerwany łańcuch), uruchom je ponownie."""
    st = await k.odczyt()
    teraz = time.time()
    if teraz - st["gh"] < MARTWY_PO or teraz - st["czuwam"] < CZUWANIE_ZGUBIONE:
        return  # kopia pracuje albo czuwanie żyje
    if teraz - getattr(bot, "_zapas_wznowiono", 0) < 20 * 60:
        return  # niedawno wznawiane – daj mu czas na start
    from homeassistant.helpers.aiohttp_client import async_get_clientsession

    token = await _gh_token(bot)
    z = await konfig(bot)
    repo = z.get("repo", "Webdroonix/grazyna-zapas")
    link = f"https://github.com/{repo}/actions/workflows/zapas.yml"
    if await _kopia_startuje(bot, repo, token):
        return  # nowa kopia właśnie się instaluje (bywa wolno) – to nie awaria
    if not token:
        bot._zapas_wznowiono = teraz  # przypomnienie na PV najwyżej co 20 min
        await _pv_wlasciciel(bot, "⚠️ Zapas Grażyny nie czuwa",
            "Kopia zapasowa na GitHubie nie czuwa, więc przy awarii prądu/serwera nikt nie przejmie bota.\n\n"
            f"Uruchom ręcznie: {link} → **Run workflow**.\n"
            "Żebym robiła to sama, dodaj `grazyna_zapas_github: <token>` w secrets.yaml.")
        return
    bot._zapas_wznowiono = teraz
    async with async_get_clientsession(bot.hass).post(
        f"https://api.github.com/repos/{repo}/actions/workflows/zapas.yml/dispatches",
        headers={"Authorization": f"Bearer {token}", "Accept": "application/vnd.github+json"},
        json={"ref": "main"}, timeout=aiohttp.ClientTimeout(total=20),
    ) as r:
        if r.status == 204:
            _LOGGER.warning("Zapas: czuwanie na GitHubie zniknęło – wznowiono")
        else:
            blad = (await r.text())[:200]
            _LOGGER.error("Zapas: nie udało się wznowić czuwania (HTTP %s): %s", r.status, blad)
            await _pv_wlasciciel(bot, "⚠️ Nie mogę wznowić zapasu Grażyny",
                f"GitHub odpowiedział HTTP {r.status} (może token wygasł?).\nUruchom ręcznie: {link} → **Run workflow**.")


async def _pv_wlasciciel(bot, tytul: str, tresc: str) -> None:
    """Wiadomość na PV do właściciela aplikacji bota."""
    try:
        info = await bot.client.application_info()
        wl = info.team.owner if info.team else info.owner
        await bot.wyslij(tresc, uzytkownik_id=wl.id, tytul=tytul)
    except Exception:  # noqa: BLE001
        _LOGGER.warning("Zapas: nie wysłano PV do właściciela", exc_info=True)
