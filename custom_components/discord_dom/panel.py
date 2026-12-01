"""Panel admina bota (API dla strony na GitHub Pages i w HA).

Bezpieczeństwo:
- hasła tylko jako PBKDF2-SHA256 (sól, 240 000 iteracji) w .storage/discord_dom.panel – nigdy w kodzie ani w repo,
- logowanie daje losowy token sesji (w pamięci HA trzymany jest tylko jego SHA-256), ważny 7 dni,
- po 5 złych próbach z jednego IP blokada na 15 minut,
- wszystkie zapytania to POST z JSON w treści typu text/plain (bez preflight CORS), odpowiedź z nagłówkiem CORS
  tylko dla dozwolonych adresów (GitHub Pages właściciela + sam HA),
- każda akcja trafia do dziennika (kto, co, kiedy).
"""
from __future__ import annotations

from datetime import timedelta
import hashlib
import hmac
import json
import logging
from pathlib import Path
import secrets
import time
from typing import Any

from aiohttp import web
import nextcord

from homeassistant.components.http import HomeAssistantView, StaticPathConfig
from homeassistant.core import HomeAssistant
from homeassistant.helpers.storage import Store
from homeassistant.util import dt as dt_util

from .const import DOMAIN

_LOGGER = logging.getLogger(__name__)
ORIGINS = {"https://webdroonix.github.io"}
URL_API = "/api/discord_dom/panel"
URL_STRONA = "/discord_dom_panel"
ITERACJE = 240_000
SESJA = timedelta(days=7)
MAX_PROB, BLOKADA = 5, 15 * 60
ROLE = ("wlasciciel", "moderator")


def hashuj(haslo: str, sol: str | None = None) -> str:
    sol = sol or secrets.token_hex(16)
    h = hashlib.pbkdf2_hmac("sha256", haslo.encode(), bytes.fromhex(sol), ITERACJE).hex()
    return f"pbkdf2${ITERACJE}${sol}${h}"


def sprawdz(haslo: str, zapis: str) -> bool:
    try:
        _, it, sol, h = zapis.split("$")
        nowy = hashlib.pbkdf2_hmac("sha256", haslo.encode(), bytes.fromhex(sol), int(it)).hex()
        return hmac.compare_digest(nowy, h)
    except (ValueError, TypeError):
        return False


class Blad(Exception):
    def __init__(self, tekst: str, kod: int = 400) -> None:
        super().__init__(tekst)
        self.kod = kod


class Panel:
    def __init__(self, hass: HomeAssistant) -> None:
        self.hass = hass
        self.store = Store(hass, 1, f"{DOMAIN}.panel")
        self.dane: dict[str, Any] = {}
        self.proby: dict[str, list[float]] = {}

    async def wczytaj(self) -> None:
        self.dane = await self.store.async_load() or {}
        self.dane.setdefault("konta", {})
        self.dane.setdefault("sesje", {})
        self.dane.setdefault("dziennik", [])
        teraz = time.time()
        self.dane["sesje"] = {k: v for k, v in self.dane["sesje"].items() if v["do"] > teraz}

    async def zapisz(self) -> None:
        await self.store.async_save(self.dane)

    def bot(self):
        for e in self.hass.config_entries.async_entries(DOMAIN):
            b = getattr(e, "runtime_data", None)
            if b is not None and getattr(b, "client", None) is not None:
                return b
        raise Blad("Bot nie działa", 503)

    def loguj(self, kto: str, co: str) -> None:
        self.dane["dziennik"].insert(0, {"t": dt_util.now().isoformat(timespec="seconds"), "kto": kto, "co": co[:300]})
        del self.dane["dziennik"][200:]

    # ------------------------------------------------------------ logowanie
    async def zaloguj(self, ip: str, login: str, haslo: str) -> dict:
        teraz = time.time()
        p = [t for t in self.proby.get(ip, []) if teraz - t < BLOKADA]
        self.proby[ip] = p
        if len(p) >= MAX_PROB:
            raise Blad("Za dużo prób – spróbuj za 15 minut", 429)
        konto = self.dane["konta"].get(login.strip().lower())
        ok = await self.hass.async_add_executor_job(sprawdz, haslo, konto["haslo"] if konto else hashuj("x"))
        if not konto or not ok:
            p.append(teraz)
            self.loguj(login[:40] or "?", f"❌ nieudane logowanie z {ip}")
            await self.zapisz()
            raise Blad("Zły login albo hasło", 401)
        self.proby.pop(ip, None)
        token = secrets.token_urlsafe(32)
        self.dane["sesje"][hashlib.sha256(token.encode()).hexdigest()] = {"login": login.strip().lower(), "do": teraz + SESJA.total_seconds()}
        self.loguj(login, f"✅ logowanie z {ip}")
        await self.zapisz()
        return {"token": token, "login": login.strip().lower(), "rola": konto["rola"], "nazwa": konto.get("nazwa") or login}

    def kto(self, token: str | None) -> tuple[str, dict]:
        s = self.dane["sesje"].get(hashlib.sha256((token or "").encode()).hexdigest())
        if not s or s["do"] < time.time():
            raise Blad("Sesja wygasła – zaloguj się ponownie", 401)
        konto = self.dane["konta"].get(s["login"])
        if not konto:
            raise Blad("Konto usunięte", 401)
        return s["login"], konto

    # ------------------------------------------------------------ akcje
    async def wykonaj(self, login: str, konto: dict, akcja: str, d: dict) -> Any:
        wl = konto["rola"] == "wlasciciel"
        if akcja == "ja":
            return {"login": login, "rola": konto["rola"], "nazwa": konto.get("nazwa") or login}
        if akcja == "wyloguj":
            self.dane["sesje"] = {k: v for k, v in self.dane["sesje"].items() if v["login"] != login or k != d.get("_th")}
            return True
        if akcja == "haslo":
            if len(d.get("nowe", "")) < 8:
                raise Blad("Hasło musi mieć co najmniej 8 znaków")
            if not await self.hass.async_add_executor_job(sprawdz, d.get("stare", ""), konto["haslo"]):
                raise Blad("Stare hasło się nie zgadza", 403)
            konto["haslo"] = await self.hass.async_add_executor_job(hashuj, d["nowe"])
            self.loguj(login, "🔑 zmiana hasła")
            return True
        if akcja in ("konta", "konto_dodaj", "konto_usun", "dziennik") and not wl:
            raise Blad("Tylko właściciel panelu", 403)
        if akcja == "konta":
            return [{"login": k, "rola": v["rola"], "nazwa": v.get("nazwa") or k} for k, v in self.dane["konta"].items()]
        if akcja == "konto_dodaj":
            nl = str(d.get("login", "")).strip().lower()
            if not nl.isascii() or not nl.replace("_", "").replace(".", "").isalnum() or not 3 <= len(nl) <= 30:
                raise Blad("Login: 3–30 znaków, litery/cyfry/._")
            if len(d.get("haslo", "")) < 8:
                raise Blad("Hasło musi mieć co najmniej 8 znaków")
            rola = d.get("rola") if d.get("rola") in ROLE else "moderator"
            if nl == login and rola != "wlasciciel":
                raise Blad("Nie odbieraj sobie roli właściciela")
            self.dane["konta"][nl] = {"haslo": await self.hass.async_add_executor_job(hashuj, d["haslo"]), "rola": rola,
                                      "nazwa": str(d.get("nazwa") or nl)[:40]}
            self.loguj(login, f"👤 konto {nl} ({rola})")
            return True
        if akcja == "konto_usun":
            nl = str(d.get("login", "")).lower()
            if nl == login:
                raise Blad("Nie możesz usunąć sam siebie")
            self.dane["konta"].pop(nl, None)
            self.dane["sesje"] = {k: v for k, v in self.dane["sesje"].items() if v["login"] != nl}
            self.loguj(login, f"🗑️ usunięte konto {nl}")
            return True
        if akcja == "dziennik":
            return self.dane["dziennik"][:200]
        if akcja == "claude":
            b = self.bot()
            pyt = str(d.get("pytanie", "")).strip()[:2000]
            if not pyt:
                raise Blad("Napisz pytanie")
            return {"odp": await b.zapytaj(pyt, f"panel:{login}")}

        b = self.bot()
        c = b.client
        if akcja == "serwery":
            return [{"id": str(g.id), "nazwa": g.name, "ikona": g.icon.url if g.icon else None, "ludzie": g.member_count}
                    for g in c.guilds]
        g = c.get_guild(int(d.get("g") or 0))
        if g is None:
            raise Blad("Nie znam tego serwera", 404)
        mod = self._modul
        if akcja == "serwer":
            return {
                "id": str(g.id), "nazwa": g.name, "ikona": g.icon.url if g.icon else None, "ludzie": g.member_count,
                "kanaly": [{"id": str(ch.id), "nazwa": ch.name, "typ": "glos" if isinstance(ch, nextcord.VoiceChannel) else "tekst"}
                           for ch in sorted(g.channels, key=lambda x: x.position)
                           if isinstance(ch, (nextcord.TextChannel, nextcord.VoiceChannel))],
                "rangi": [{"id": str(r.id), "nazwa": r.name, "kolor": f"#{r.colour.value:06x}", "moge": r < g.me.top_role and not r.managed}
                          for r in sorted(g.roles, key=lambda r: -r.position) if not r.is_default()],
                "przebrany": bool(b.serwer(g.id).get("przebranie")),
            }
        if akcja == "czlonkowie":
            out = []
            for m in g.members:
                do = getattr(m, "communication_disabled_until", None) or getattr(m, "_timeout", None)
                out.append({"id": str(m.id), "nazwa": m.display_name, "login": str(m), "awatar": m.display_avatar.url, "bot": m.bot,
                            "rangi": [str(r.id) for r in m.roles if not r.is_default()],
                            "wlasciciel": m.id == g.owner_id, "dolaczyl": m.joined_at.isoformat() if m.joined_at else None,
                            "wyciszony": do.isoformat() if do and do > dt_util.utcnow() else None})
            return sorted(out, key=lambda x: (x["bot"], x["nazwa"].lower()))
        if akcja == "bany":
            return [{"id": str(e.user.id), "nazwa": str(e.user), "awatar": e.user.display_avatar.url, "powod": e.reason}
                    async for e in g.bans(limit=500)]

        powod = f"Panel: {konto.get('nazwa') or login}" + (f" – {d['powod']}" if d.get("powod") else "")
        try:
            if akcja in ("ban", "kick", "wycisz", "odcisz", "ranga", "dm"):
                m = g.get_member(int(d.get("u") or 0)) or (await g.fetch_member(int(d.get("u") or 0)) if akcja != "ban" else None)
                uid = int(d.get("u") or 0)
                if m and m.id == g.owner_id and akcja in ("ban", "kick", "wycisz"):
                    raise Blad("Właściciela serwera nie da się ukarać", 403)
                nazwa = m.display_name if m else str(uid)
                if akcja == "ban":
                    await g.ban(nextcord.Object(uid), reason=powod, delete_message_seconds=int(d.get("usun_dni", 0)) * 86400)
                    co = f"🔨 ban {nazwa}"
                elif akcja == "kick":
                    await m.kick(reason=powod)
                    co = f"👢 wyrzucony {nazwa}"
                elif akcja == "wycisz":
                    minuty = max(1, min(int(d.get("minuty", 10)), 40320))
                    await m.edit(timeout=timedelta(minutes=minuty), reason=powod)
                    co = f"🔇 wyciszony {nazwa} na {minuty} min"
                elif akcja == "odcisz":
                    await m.edit(timeout=None, reason=powod)
                    co = f"🔊 odciszony {nazwa}"
                elif akcja == "ranga":
                    r = g.get_role(int(d.get("r") or 0))
                    if r is None:
                        raise Blad("Nie ma takiej rangi", 404)
                    if d.get("dodaj"):
                        await m.add_roles(r, reason=powod)
                        co = f"🏷️ {nazwa} + {r.name}"
                    else:
                        await m.remove_roles(r, reason=powod)
                        co = f"🏷️ {nazwa} − {r.name}"
                else:
                    e = mod("wiadomosci")._embed(g, g.me, str(d.get("tytul") or "✉️ Wiadomość"), str(d.get("tresc", ""))[:4000])
                    e.set_author(name=f"{konto.get('nazwa') or login} · {g.name}", icon_url=g.me.display_avatar.url)
                    if not await mod("wiadomosci")._wyslij(m, e):
                        raise Blad(f"{nazwa} ma zablokowane wiadomości prywatne", 409)
                    co = f"✉️ DM do {nazwa}"
                self.loguj(login, f"{co} ({g.name})")
                return True
            if akcja == "odbanuj":
                await g.unban(nextcord.Object(int(d["u"])), reason=powod)
                self.loguj(login, f"🕊️ odbanowany {d.get('nazwa') or d['u']} ({g.name})")
                return True
            if akcja == "napisz":
                ch = g.get_channel(int(d.get("kanal") or 0))
                if not isinstance(ch, (nextcord.TextChannel, nextcord.VoiceChannel)):
                    raise Blad("Wybierz kanał", 404)
                tresc = str(d.get("tresc", ""))[:4000]
                if d.get("ramka"):
                    e = nextcord.Embed(title=str(d.get("tytul") or "")[:256] or None, description=tresc, color=0xC0392B)
                    await ch.send(embed=e)
                else:
                    await ch.send(tresc[:2000], allowed_mentions=nextcord.AllowedMentions(everyone=bool(d.get("everyone")), users=True, roles=False))
                self.loguj(login, f"💬 wiadomość na #{ch.name} ({g.name})")
                return True
            if akcja == "dm_wszyscy":
                wd = mod("wiadomosci")
                e = wd._embed(g, g.me, str(d.get("tytul") or "✉️ Wiadomość"), str(d.get("tresc", ""))[:4000])
                e.set_author(name=f"{konto.get('nazwa') or login} · {g.name}", icon_url=g.me.display_avatar.url)
                ranga = g.get_role(int(d.get("r") or 0)) if d.get("r") else None
                ludzie = [m for m in g.members if not m.bot and (ranga is None or ranga in m.roles)]
                self.loguj(login, f"📨 DM do {len(ludzie)} os. ({g.name})")

                async def rozeslij():
                    import asyncio

                    for m in ludzie:
                        await wd._wyslij(m, e)
                        await asyncio.sleep(1.2)

                self.hass.async_create_background_task(rozeslij(), f"{DOMAIN}_dm_wszyscy")
                return {"ile": len(ludzie)}
            if akcja == "przebranie":
                pb = mod("przebranie")
                log = await (pb.wlacz(b, g) if d.get("wlacz") else pb.wylacz(b, g))
                self.loguj(login, ("🎄 przebranie serwera" if d.get("wlacz") else "↩️ zdjęte przebranie") + f" ({g.name})")
                return {"zmiany": len(log)}
            if akcja.startswith("muzyka"):
                mz = mod("muzyka")
                o = mz.odtwarzacz(b, g)
                if akcja == "muzyka":
                    return {"teraz": o.teraz.tytul if o.teraz else None, "link": o.teraz.link if o.teraz else None,
                            "kanal": str(o.vc.channel.id) if o.vc and o.vc.channel else None, "pauza": bool(o.vc and o.vc.is_paused()),
                            "petla": o.petla, "kolejka": [u.tytul for u in o.kolejka[:50]], "ile": len(o.kolejka)}
                if akcja == "muzyka_graj":
                    ch = g.get_channel(int(d.get("kanal") or 0))
                    if not isinstance(ch, nextcord.VoiceChannel):
                        raise Blad("Wybierz kanał głosowy")
                    opis, utwory = await mz.rozwiaz(self.hass, str(d.get("co", "")), konto.get("nazwa") or login)
                    if not utwory:
                        raise Blad("Nic nie znalazłem", 404)
                    await o.polacz(ch)
                    o.kolejka += utwory[: mz.MAX_KOLEJKA - len(o.kolejka)]
                    if not o.vc.is_playing() and not o.vc.is_paused() and not o.teraz:
                        await o.graj_nastepny()
                    self.loguj(login, f"🎶 {utwory[0].tytul if len(utwory) == 1 else f'{len(utwory)} utworów'} na 🔊{ch.name}")
                    return {"dodane": len(utwory)}
                if not o.vc:
                    raise Blad("Nic nie gra")
                if akcja == "muzyka_pomin":
                    o.pomin = True
                    o.vc.stop()
                elif akcja == "muzyka_pauza":
                    o.vc.resume() if o.vc.is_paused() else o.vc.pause()
                elif akcja == "muzyka_petla":
                    o.petla = not o.petla
                elif akcja == "muzyka_stop":
                    await o.stop()
                return True
        except nextcord.Forbidden as err:
            raise Blad("Bot nie ma do tego uprawnień (rola bota musi być wyżej niż osoba/ranga)", 403) from err
        except nextcord.NotFound as err:
            raise Blad("Nie znaleziono (osoba wyszła z serwera?)", 404) from err
        except nextcord.HTTPException as err:
            raise Blad(f"Discord: {err.text or err}", 502) from err
        raise Blad("Nieznana akcja", 404)

    @staticmethod
    def _modul(nazwa: str):
        import importlib

        return importlib.import_module(f"{__package__}.{nazwa}")


class PanelView(HomeAssistantView):
    url = URL_API
    name = "api:discord_dom:panel"
    requires_auth = False

    def __init__(self, panel: Panel) -> None:
        self.panel = panel

    @staticmethod
    def _odp(request: web.Request, dane: Any, kod: int = 200) -> web.Response:
        r = web.Response(text=json.dumps(dane, ensure_ascii=False), status=kod, content_type="application/json")
        origin = request.headers.get("Origin")
        if origin in ORIGINS:
            r.headers["Access-Control-Allow-Origin"] = origin
            r.headers["Vary"] = "Origin"
        r.headers["Cache-Control"] = "no-store"
        return r

    async def post(self, request: web.Request) -> web.Response:
        origin = request.headers.get("Origin")
        from urllib.parse import urlparse

        if origin and origin not in ORIGINS and urlparse(origin).netloc != request.host:
            return self._odp(request, {"blad": "Niedozwolona strona"}, 403)
        try:
            d = json.loads(await request.text() or "{}")
            if not isinstance(d, dict):
                raise ValueError
        except ValueError:
            return self._odp(request, {"blad": "Złe dane"}, 400)
        ip = request.remote or "?"
        akcja = str(d.get("akcja", ""))
        try:
            if akcja == "zaloguj":
                return self._odp(request, await self.panel.zaloguj(ip, str(d.get("login", ""))[:40], str(d.get("haslo", ""))[:200]))
            login, konto = self.panel.kto(d.get("token"))
            d["_th"] = hashlib.sha256(str(d.get("token")).encode()).hexdigest()
            wynik = await self.panel.wykonaj(login, konto, akcja, d)
            await self.panel.zapisz()
            return self._odp(request, {"ok": wynik})
        except Blad as err:
            return self._odp(request, {"blad": str(err)}, err.kod)
        except Exception:  # noqa: BLE001
            _LOGGER.exception("Panel: błąd akcji %s", akcja)
            return self._odp(request, {"blad": "Błąd po stronie bota – szczegóły w logach HA"}, 500)


async def async_setup_panel(hass: HomeAssistant) -> None:
    panel = Panel(hass)
    await panel.wczytaj()
    if not panel.dane["konta"]:
        _LOGGER.warning("Panel discord_dom: brak kont – utwórz je usługą discord_dom.panel_konto")
    hass.http.register_view(PanelView(panel))
    await hass.http.async_register_static_paths(
        [StaticPathConfig(URL_STRONA, str(Path(__file__).parent / "panel_www"), cache_headers=False)]
    )
    hass.data[f"{DOMAIN}_panel"] = panel
