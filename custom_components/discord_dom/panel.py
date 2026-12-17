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
import ipaddress
import json
import logging
import re
from pathlib import Path
import secrets
import time
from typing import Any

from aiohttp import ClientTimeout, web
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
SIECI = ((ipaddress.ip_network("100.64.0.0/10"), "🔒 VPN Tailscale"), (ipaddress.ip_network("172.30.32.0/23"), "🔁 dodatek HA (proxy)"))


def urzadzenie(ua: str) -> str:
    """User-Agent → „📱 Android · Chrome”."""
    ua = ua or ""
    sys_ = next((n for k, n in (("iPhone", "📱 iPhone"), ("iPad", "📱 iPad"), ("Android", "📱 Android"), ("Windows", "💻 Windows"),
                                ("Mac OS X", "💻 Mac"), ("CrOS", "💻 Chromebook"), ("Linux", "🐧 Linux")) if k in ua), "❔ nieznane")
    prz = next((n for k, n in (("Edg/", "Edge"), ("OPR/", "Opera"), ("SamsungBrowser", "Samsung"), ("Firefox/", "Firefox"), ("FxiOS", "Firefox"),
                               ("CriOS", "Chrome"), ("Chrome/", "Chrome"), ("Safari/", "Safari"), ("Home Assistant", "aplikacja HA")) if k in ua), "")
    return sys_ + (f" · {prz}" if prz else "")


PROXY = {"klucz": ""}  # klucz osobnego kontenera z panelem (nginx dokleja X-Panel-Klucz + X-Panel-IP)


def od_kontenera(request) -> bool:
    """Panel działa tylko w osobnym kontenerze – nginx tam dokleja X-Panel-Klucz (panel w HA jest wyłączony)."""
    k = request.headers.get("X-Panel-Klucz", "")
    return bool(PROXY["klucz"] and k and secrets.compare_digest(k, PROXY["klucz"]))


def prawdziwe_ip(request) -> str:
    """IP klienta; nagłówki proxy brane tylko od zaufanych: sieć dodatków HA (np. Cloudflared) albo kontener panelu z kluczem."""
    ip = request.remote or "?"
    k = request.headers.get("X-Panel-Klucz", "")
    if PROXY["klucz"] and k and secrets.compare_digest(k, PROXY["klucz"]):
        try:
            return str(ipaddress.ip_address(request.headers.get("X-Panel-IP", "").strip()))
        except ValueError:
            return ip
    try:
        if ipaddress.ip_address(ip) in SIECI[1][0]:
            fw = request.headers.get("CF-Connecting-IP") or (request.headers.get("X-Forwarded-For") or "").split(",")[0].strip()
            if fw:
                ipaddress.ip_address(fw)
                return fw
    except ValueError:
        pass
    return ip
REPO_STRONY = "Webdroonix/ha-niezbednik"
PLIK_CFG, PLIK_PROJ = "site-config.json", "projects.json"
DOMYSLNA_CFG = {"ogloszenie": {"wl": False, "tekst": "", "link": "", "kolor": "czerwony", "do": ""}, "swieto": "", "ukryte": [], "wylaczone": []}
UPR = ("view_channel", "send_messages", "read_message_history", "add_reactions", "attach_files", "embed_links", "use_external_emojis",
       "use_application_commands", "connect", "speak", "stream", "change_nickname", "create_instant_invite", "mention_everyone",
       "manage_messages", "moderate_members", "kick_members", "ban_members", "manage_nicknames", "manage_channels", "manage_roles",
       "manage_guild", "view_audit_log", "administrator")
GROZNE = {"administrator", "manage_guild", "manage_roles", "manage_channels", "ban_members", "kick_members", "mention_everyone", "moderate_members"}
SEKCJE = ("projekty", "start", "instalacja", "lista", "dodatki", "wyglad", "polskie", "przepisy", "bezpieczenstwo", "problemy", "slowniczek")
DODATKI = ("kalendarz", "snieg", "girlanda", "sekrety", "grazyna")  # dodatki strony, które panel włącza/wyłącza
SWIETA = ("", "brak", "adwent", "mikolajki", "wigilia", "swieta", "sylwester", "nowyrok", "walentynki", "tlusty", "wielkanoc",
          "majowka", "niepodleglosci", "zaduszki", "andrzejki", "urodziny")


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
        self.czaty: dict[str, list[dict]] = {}  # login -> historia rozmowy z Claude w panelu (tylko w pamięci)
        self.stany: dict[str, dict] = {}  # OAuth2 state -> {wroc, do}

    async def wczytaj(self) -> None:
        self.dane = await self.store.async_load() or {}
        self.dane.setdefault("konta", {})
        self.dane.setdefault("sesje", {})
        self.dane.setdefault("dziennik", [])
        from . import ai

        ai.USTAW.update(self.dane.setdefault("ai", {}))
        PROXY["klucz"] = self.dane.setdefault("proxy_klucz", secrets.token_urlsafe(32))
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
    async def zaloguj(self, ip: str, login: str, haslo: str, ua: str = "") -> dict:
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
            self.hass.async_create_task(self.straznik(login.strip().lower(), ip, ua, False, "hasło"))
            raise Blad("Zły login albo hasło", 401)
        self.proby.pop(ip, None)
        token = self._sesja(login.strip().lower(), ip, ua)
        self.loguj(login, f"✅ logowanie z {ip}")
        self.hass.async_create_task(self.straznik(login.strip().lower(), ip, ua, True, "hasło", token))
        await self.zapisz()
        return {"token": token, "login": login.strip().lower(), "rola": konto["rola"], "nazwa": konto.get("nazwa") or login}

    async def _claude_czat(self, login: str, pyt: str) -> str:
        """Czat w panelu: prosto do Claude przez OmniRoute – BEZ dostępu do domu (żadnych narzędzi Home Assistanta)."""
        from . import ai

        system = ("Jesteś Claude – pomocnik w panelu administratora serwera Discord „Webdroonix” i bota Grażyna_Bot. Pomagasz pisać ogłoszenia, "
                  "posty, regulaminy, wymyślać konkursy i zabawy, rozwiązywać konflikty na czacie, doradzasz w Home Assistancie i projektach Webdroonix. "
                  "NIE masz dostępu do urządzeń w domu ani do Home Assistanta użytkownika – niczego nie włączasz ani nie sprawdzasz; jeśli ktoś o to prosi, "
                  "powiedz krótko, że w panelu tego nie robisz. Odpowiadaj po polsku, konkretnie, z emoji gdy pasuje.")
        try:
            return (await ai.czat(self.hass, self.czaty.setdefault(login, []), pyt, system, 1200, cel="panel"))[:6000]
        except ai.BladAI as err:
            raise Blad(f"{err} – spróbuj za chwilę", 503) from err

    def _sesja(self, login: str, ip: str = "", ua: str = "") -> str:
        token = secrets.token_urlsafe(32)
        self.dane["sesje"][hashlib.sha256(token.encode()).hexdigest()] = {"login": login, "do": time.time() + SESJA.total_seconds(),
                                                                         "ip": ip, "urz": urzadzenie(ua), "od": dt_util.now().isoformat(timespec="seconds")}
        return token

    # ------------------------------------------------------------ strażnik logowań
    async def _miejsce(self, ip: str) -> str:
        try:
            a = ipaddress.ip_address(ip)
        except ValueError:
            return "❔"
        for siec, nazwa in SIECI:
            if a in siec:
                return nazwa
        if a.is_loopback:
            return "🖥️ ten serwer"
        if a.is_private:
            return "🏠 sieć domowa"
        geo = getattr(self, "geo", None)
        if geo is None:
            geo = self.geo = {}
        if ip in geo:
            return geo[ip]
        from homeassistant.helpers.aiohttp_client import async_get_clientsession

        txt = "🌍 publiczne IP"
        try:
            async with async_get_clientsession(self.hass).get(f"https://ipwho.is/{ip}", timeout=ClientTimeout(total=6)) as r:
                j = await r.json(content_type=None)
            if j.get("success"):
                txt = f"{(j.get('flag') or {}).get('emoji', '🌍')} {j.get('city') or '?'}, {j.get('country') or ''}".strip(", ")
                if (j.get("connection") or {}).get("isp"):
                    txt += f" · {j['connection']['isp']}"
        except Exception:  # noqa: BLE001
            pass
        if len(geo) > 500:
            geo.clear()
        geo[ip] = txt
        return txt

    async def straznik(self, login: str, ip: str, ua: str, ok: bool, jak: str, token: str | None = None) -> None:
        """Zapis logowania + PV do właścicieli przy nowym urządzeniu/miejscu albo serii nieudanych prób."""
        miejsce = await self._miejsce(ip)
        urz = urzadzenie(ua)
        lista = self.dane.setdefault("logowania", [])
        login = (login or "?")[:40]
        if token:
            s = self.dane["sesje"].get(hashlib.sha256(token.encode()).hexdigest())
            if s:
                s["miejsce"] = miejsce
        nowe = ok and not any(w.get("ok") and w["login"] == login and w.get("miejsce") == miejsce and w.get("urz") == urz for w in lista)
        lista.insert(0, {"t": dt_util.now().isoformat(timespec="seconds"), "login": login, "ip": ip, "miejsce": miejsce, "urz": urz,
                         "ok": ok, "jak": jak, "nowe": nowe})
        del lista[300:]
        await self.zapisz()
        alert = None
        if nowe:
            alert = (f"🔐 **Nowe logowanie do panelu**\n👤 **{login}** ({jak})\n{urz}\n📍 {miejsce}\n🌐 `{ip}`\n"
                     "Jeśli to nie Ty / nie ta osoba – w panelu: 📒 Dziennik → wyloguj sesję i zmień hasło.")
        elif not ok:
            granica = (dt_util.now() - timedelta(minutes=15)).isoformat(timespec="seconds")
            ile = sum(1 for w in lista if not w["ok"] and w["t"] >= granica and (w["login"] == login or w["ip"] == ip))
            if ile == 3 or ile == 10:
                alert = f"⚠️ **{ile} nieudane próby logowania do panelu** w 15 min\n👤 login: **{login}**\n{urz}\n📍 {miejsce}\n🌐 `{ip}`"
        if not alert:
            return
        try:
            b = self.bot()
        except Blad:
            return
        odbiorcy = set(getattr(b, "wlasciciele", set()))
        for k in self.dane["konta"].values():
            if k["rola"] == "wlasciciel" and k.get("discord_id"):
                odbiorcy.add(int(k["discord_id"]))
        konto = self.dane["konta"].get(login)
        if nowe and konto and konto.get("discord_id"):
            odbiorcy.add(int(konto["discord_id"]))
        for uid in odbiorcy:
            try:
                u = b.client.get_user(uid) or await b.client.fetch_user(uid)
                await u.send(alert)
            except (nextcord.HTTPException, AttributeError):
                pass

    def konto_discord(self, uid: int) -> str | None:
        for login, k in self.dane["konta"].items():
            if str(k.get("discord_id") or "") == str(uid):
                return login
        try:
            wl = getattr(self.bot(), "wlasciciele", set())
        except Blad:
            wl = set()
        if uid in wl:  # właściciel aplikacji Discord = właściciel panelu
            for login, k in self.dane["konta"].items():
                if k["rola"] == "wlasciciel":
                    k["discord_id"] = str(uid)
                    return login
        return None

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
        if akcja == "bot_stan":
            b = self.bot()
            us = b.usuniecie() if b.polaczony and not b.client.guilds else None
            return {"polaczony": b.polaczony, "serwery": b.ile_serwerow, "zaproszenie": b.zaproszenie,
                    "usuniety": {"serwer": us.get("serwer") or "", "kiedy": b.kiedy_usuniety(us)} if us else None}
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
        if akcja in ("konta", "konto_dodaj", "konto_usun", "konto_discord", "dziennik", "discord_sekret") and not wl:
            raise Blad("Tylko właściciel panelu", 403)
        if akcja == "konta":
            return {"konta": [{"login": k, "rola": v["rola"], "nazwa": v.get("nazwa") or k, "discord_id": v.get("discord_id")}
                              for k, v in self.dane["konta"].items()],
                    "discord_gotowy": bool(self.dane.get("discord_secret"))}
        if akcja == "discord_sekret":
            if not wl:
                raise Blad("Tylko właściciel panelu", 403)
            t = str(d.get("sekret", "")).strip()
            if t and not (20 <= len(t) <= 64 and t.replace("-", "").replace("_", "").isalnum()):
                raise Blad("To nie wygląda na Client Secret z Discord Developer Portal")
            if t:
                self.dane["discord_secret"] = t
            else:
                self.dane.pop("discord_secret", None)
            self.loguj(login, "🔐 logowanie przez Discord " + ("włączone" if t else "wyłączone"))
            return True
        if akcja == "konto_dodaj":
            nl = str(d.get("login", "")).strip().lower()
            if not nl.isascii() or not nl.replace("_", "").replace(".", "").isalnum() or not 3 <= len(nl) <= 30:
                raise Blad("Login: 3–30 znaków, litery/cyfry/._")
            did = str(d.get("discord_id") or "").strip()
            if did and not did.isdigit():
                raise Blad("Złe ID Discorda")
            istnieje = self.dane["konta"].get(nl)
            if len(d.get("haslo", "")) < 8 and not did and not istnieje:
                raise Blad("Hasło musi mieć co najmniej 8 znaków (albo wybierz konto Discord)")
            if did and any(str(k.get("discord_id")) == did for n, k in self.dane["konta"].items() if n != nl):
                raise Blad("To konto Discord jest już przypisane komuś innemu")
            rola = d.get("rola") if d.get("rola") in ROLE else "moderator"
            if nl == login and rola != "wlasciciel":
                raise Blad("Nie odbieraj sobie roli właściciela")
            if len(d.get("haslo", "")) >= 8:
                hasz = await self.hass.async_add_executor_job(hashuj, d["haslo"])
            elif istnieje:
                hasz = istnieje["haslo"]
            else:
                hasz = await self.hass.async_add_executor_job(hashuj, secrets.token_urlsafe(24))
            did = did or (istnieje or {}).get("discord_id") or ""
            self.dane["konta"][nl] = {"haslo": hasz, "rola": rola,
                                      "nazwa": str(d.get("nazwa") or nl)[:40], "discord_id": did or None}
            self.loguj(login, f"👤 konto {nl} ({rola})")
            return True
        if akcja == "konto_discord":
            nl = str(d.get("login", "")).lower()
            did = str(d.get("discord_id") or "").strip()
            if nl not in self.dane["konta"] or (did and not did.isdigit()):
                raise Blad("Złe dane")
            if did and any(str(k.get("discord_id")) == did for n, k in self.dane["konta"].items() if n != nl):
                raise Blad("To konto Discord jest już przypisane komuś innemu")
            self.dane["konta"][nl]["discord_id"] = did or None
            self.loguj(login, f"🔗 Discord {'podpięty do' if did else 'odpięty od'} {nl}")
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
        if akcja == "logowania":
            teraz = time.time()
            sesje = [{"id": h[:16], "login": s["login"], "ip": s.get("ip", ""), "urz": s.get("urz", "❔"), "miejsce": s.get("miejsce", ""),
                      "od": s.get("od", ""), "ty": h == d.get("_th")}
                     for h, s in self.dane["sesje"].items() if s["do"] > teraz and (wl or s["login"] == login)]
            log = [w for w in self.dane.get("logowania", []) if wl or w["login"] == login][:150]
            return {"sesje": sorted(sesje, key=lambda x: x["od"], reverse=True), "log": log}
        if akcja == "sesja_usun":
            sid = str(d.get("id") or "")
            for h, s in list(self.dane["sesje"].items()):
                if len(sid) == 16 and h.startswith(sid) and (wl or s["login"] == login) and h != d.get("_th"):
                    del self.dane["sesje"][h]
                    self.loguj(login, f"🚪 wylogowano sesję {s['login']} ({s.get('urz', '')}, {s.get('ip', '')})")
                    return True
            raise Blad("Nie ma takiej sesji (albo to Twoja bieżąca)")
        if akcja.startswith(("strona", "github")):
            if not wl:
                raise Blad("Stroną zarządza tylko właściciel", 403)
            return await self._strona(login, akcja, d)
        if akcja.startswith("fb"):
            if not wl:
                raise Blad("Facebookiem zarządza tylko właściciel", 403)
            f = self._modul("fb")
            b = self.bot()
            profil = str(d.get("profil") or "webdroonix")
            if profil != "webdroonix" and profil not in f.PROFILE_DOMYSLNE and profil not in (b.dane.get("fb_profile") or {}):
                raise Blad("Nieznany profil")
            u = f.ust(b, profil)
            if akcja == "fb":
                w = u.get("webhook") or ""
                profile = [{"id": "webdroonix", "nazwa": "Webdroonix"}] + [{"id": k, "nazwa": f.ust(b, k).get("nazwa", k)} for k in
                                                                          dict.fromkeys(list(f.PROFILE_DOMYSLNE) + list(b.dane.get("fb_profile") or {}))]
                szkice = [{"id": k, **{x: v.get(x) for x in ("tekst", "obraz", "t", "status")}} for k, v in (b.dane.get("fb_szkice") or {}).items()
                          if v.get("profil") == profil and v.get("status") == "czeka"]
                out = {"profil": profil, "profile": profile, "polaczony": bool(w), "webhook": (w[:34] + "…") if w else "", "auto": u["auto"],
                       "dc_kanal": str(u.get("dc_kanal") or ""), "fanpage": u.get("fanpage") or "", "instagram": u.get("instagram") or "",
                       "historia": u["historia"][:30], "szkice": szkice}
                if profil != "webdroonix":
                    out.update({k: u.get(k) for k in ("nazwa", "link", "opis", "hashtagi", "zdjecia", "harmonogram", "akceptacja", "wizytowka")})
                return out
            if akcja == "fb_ust":
                if "webhook" in d:
                    w = str(d.get("webhook") or "").strip()
                    if w and not f.WEBHOOK_RE.match(w):
                        raise Blad("To nie wygląda na adres webhooka z Make.com (https://hook.eu1.make.com/…)")
                    u["webhook"] = w or None
                for k in ("adwent", "streamy", "ogloszenia", "swieta", "zdjecia", "sezon"):
                    if k in (d.get("auto") or {}):
                        u["auto"][k] = bool(d["auto"][k])
                if "dc_kanal" in d:
                    kid = str(d.get("dc_kanal") or "")
                    if kid and not isinstance(b.client.get_channel(int(kid)), nextcord.TextChannel):
                        raise Blad("Wybierz kanał tekstowy")
                    u["dc_kanal"] = int(kid) if kid else None
                for k in ("fanpage", "instagram"):
                    if k in d:
                        x = str(d.get(k) or "").strip()
                        if x and not x.startswith("https://"):
                            raise Blad("Adres musi zaczynać się od https://")
                        u[k] = x or None
                if profil != "webdroonix":
                    if "opis" in d:
                        u["opis"] = str(d["opis"])[:1500]
                    if "hashtagi" in d:
                        u["hashtagi"] = str(d["hashtagi"])[:300]
                    if "akceptacja" in d:
                        u["akceptacja"] = bool(d["akceptacja"])
                    if "zdjecia" in d:
                        zz = [x.strip() for x in str(d["zdjecia"]).split() if x.strip().startswith("https://")][:20]
                        u["zdjecia"] = zz
                    if "harmonogram" in d:
                        h = d["harmonogram"] or {}
                        u["harmonogram"] = {"dni": sorted({int(x) for x in h.get("dni", []) if 0 <= int(x) <= 6}),
                                            "godz": max(0, min(23, int(h.get("godz", 9))))}
                await b.zapisz()
                self.loguj(login, f"📘 ustawienia Facebooka ({u.get('nazwa', profil)})")
                return True
            if akcja == "fb_post":
                tekst = str(d.get("tekst", "")).strip()
                link = str(d.get("link", "")).strip()
                obraz = str(d.get("obraz", "")).strip()
                if not tekst:
                    raise Blad("Napisz treść posta")
                for x in (link, obraz):
                    if x and not x.startswith("https://"):
                        raise Blad("Link i obrazek muszą zaczynać się od https://")
                try:
                    await f.wyslij(b, tekst, link or (u.get("link") if profil != "webdroonix" else None), obraz or None,
                                   "panel" if not d.get("test") else "test", profil)
                except ValueError as err:
                    raise Blad(str(err)) from err
                self.loguj(login, f"📘 post ({u.get('nazwa', 'Webdroonix')}): {tekst[:60]}")
                return True
            if akcja == "fb_szkic":
                temat = str(d.get("temat", "")).strip()[:500]
                if profil != "webdroonix":
                    try:
                        return {"tekst": await f.napisz_szkic(b, profil, temat or None)}
                    except ValueError as err:
                        raise Blad(str(err)) from err
                pyt = ("Napisz po polsku krótki, chwytliwy post na fanpage na Facebooku (max 600 znaków, kilka emoji, 3-5 hashtagów na końcu, "
                       "bez nagłówków i bez cudzysłowów, tylko sam tekst posta) na temat: " + (temat or "promocja strony Niezbędnik Home Assistanta") +
                       ". Kontekst: twórca Webdroonix robi darmowe dodatki do Home Assistanta i stronę https://webdroonix.github.io/ha-niezbednik/ .")
                return {"tekst": await b.zapytaj(pyt, f"fb:{login}")}
            if akcja == "fb_do_akceptacji":
                tekst = str(d.get("tekst", "")).strip()
                try:
                    tekst = tekst or await f.napisz_szkic(b, profil)
                except ValueError as err:
                    raise Blad(str(err)) from err
                sid = await f.wyslij_do_akceptacji(b, profil, tekst)
                self.loguj(login, f"📨 szkic do akceptacji ({u.get('nazwa', profil)})")
                return {"id": sid}
            raise Blad("Nieznana akcja", 404)
        if akcja in ("ai", "ai_ust", "ai_test", "ai_zestaw"):
            from . import ai

            if not wl:
                raise Blad("Modelami AI zarządza tylko właściciel", 403)
            try:
                if akcja == "ai":
                    return await ai.modele(self.hass)
                if akcja == "ai_test":
                    return await ai.testuj(self.hass, str(d.get("model") or "")[:120])
                if akcja == "ai_zestaw":
                    lista = await ai.zapisz_zestaw(self.hass, list(d.get("lista") or []))
                    self.loguj(login, f"🧠 zestaw Grażyny: {', '.join(lista)[:200]}")
                    return lista
                for cel in ("bot", "panel"):
                    if d.get(cel):
                        ai.USTAW[cel] = self.dane["ai"][cel] = str(d[cel])[:120]
                self.loguj(login, f"🧠 modele AI: bot={ai.USTAW.get('bot')}, panel={ai.USTAW.get('panel')}")
                return dict(ai.USTAW)
            except ai.BladAI as err:
                raise Blad(str(err), 502) from err
        if akcja == "claude_reset":
            self.czaty.pop(login, None)
            return True
        if akcja == "claude":
            pyt = str(d.get("pytanie", "")).strip()[:2000]
            if not pyt:
                raise Blad("Napisz pytanie")
            return {"odp": await self._claude_czat(login, pyt)}

        b = self.bot()
        c = b.client
        if akcja in ("skrzynka", "dm_odpowiedz", "dm_przekazuj"):
            if not wl:
                raise Blad("Skrzynkę bota widzi tylko właściciel", 403)
            if akcja == "skrzynka":
                return {"lista": (b.dane.get("dm_skrzynka") or [])[:300], "przekazuj": b.dane.get("dm_przekazuj") is not False}
            if akcja == "dm_przekazuj":
                b.dane["dm_przekazuj"] = bool(d.get("wl"))
                await b.zapisz()
                return True
            tresc = str(d.get("tresc", "")).strip()[:2000]
            if not tresc:
                raise Blad("Napisz odpowiedź")
            try:
                u = c.get_user(int(d.get("u") or 0)) or await c.fetch_user(int(d.get("u") or 0))
                await u.send(tresc)
            except nextcord.HTTPException as err:
                raise Blad("Nie mogę napisać do tej osoby (zablokowane DM albo brak wspólnego serwera)") from err
            b.dane.setdefault("dm_skrzynka", []).insert(0, {"t": dt_util.now().isoformat(timespec="seconds"), "kto": f"➡️ do {u.display_name}",
                                                             "kto_id": str(u.id), "tresc": tresc, "zal": [], "odpowiedz": True, "awatar": c.user.display_avatar.url})
            await b.zapisz()
            self.loguj(login, f"📬 odpowiedź DM do {u.display_name}")
            return True
        if akcja in ("stream_stan", "stream_cmd"):
            if not wl:
                raise Blad("Streamem steruje tylko właściciel", 403)
            ds_ = self._modul("donaty_stream")
            if akcja == "stream_cmd":
                cmd = str(d.get("cmd") or "")
                if cmd not in ("pause", "resume", "skip", "clear", "papiezowa", "lastchristmas", "tts-cmd", "say"):
                    raise Blad("Nieznane polecenie")
                dane = {}
                if cmd == "tts-cmd":
                    dane = {"enabled": bool(d.get("wl"))}
                if cmd == "say":
                    t = str(d.get("tekst") or "").strip()[:400]
                    if not t:
                        raise Blad("Wpisz tekst")
                    dane = {"text": t, "voice": str(d.get("glos") or "zofia")[:20]}
                try:
                    await ds_._polecenie(b, cmd, dane)
                except Exception as err:  # noqa: BLE001
                    raise Blad(f"Serwer donatów nie odpowiada: {err}") from err
                self.loguj(login, f"💸 stream: {cmd}")
            st = lambda e, a=None: ds_._st(self.hass, e, a)  # noqa: E731
            return {"stan": st("sensor.donaty_stan"), "czeka": st("sensor.donaty_czekajace"), "tipply": st("sensor.donaty_tipply"),
                    "twitch": st("sensor.donaty_czat_twitch"), "lumia": st("sensor.donaty_lumia"),
                    "tts": bool(st("sensor.donaty_stan", "ttsCmd")), "papiezowa": bool(st("sensor.donaty_stan", "papiezowa")),
                    "barka": bool(st("sensor.donaty_stan", "barka")), "swieta": bool(st("sensor.donaty_stan", "swieta")),
                    "cel": st("sensor.donaty_cel"), "cel_tytul": st("sensor.donaty_cel", "title"), "cel_kwota": st("sensor.donaty_cel", "target"),
                    "cel_proc": st("sensor.donaty_cel", "percent"), "ostatni": st("sensor.donaty_ostatni"),
                    "ostatni_msg": st("sensor.donaty_ostatni", "message")}
        if akcja.startswith("donaty"):
            if not wl:
                raise Blad("Donatami zarządza tylko właściciel", 403)
            dn_ = self._modul("donaty")
            u = dn_.ust(b)
            if akcja == "donaty":
                return {"url": u["url"], "ma_klucz": bool(u.get("klucz")), "tryb": u.get("tryb"), "stan": u.get("stan"), "link_wplat": u.get("link_wplat", ""),
                        "oglos": u["oglos"], "ranga": u["ranga"], "ranking_ust": {k: v for k, v in u["ranking"].items() if k != "msg"},
                        "pv": u["pv"], "historia": u["historia"][:50], "ranking": dn_.ranking(u)[:20], "surowe": u["surowe"][:5],
                        "nadane": len(u["nadane"]), "gid": str(u.get("gid") or "")}
            if akcja == "donaty_klucz":
                url = str(d.get("url") or u["url"]).strip().rstrip("/")
                if not url.startswith(("http://", "https://")):
                    raise Blad("Adres API musi zaczynać się od http:// albo https://")
                u["url"] = url
                if d.get("klucz"):
                    u["klucz"] = str(d["klucz"]).strip()[:300]
                    u["tryb"] = None
                wynik = await dn_.polacz_test(b)
                self.loguj(login, "💸 połączenie z API donatów: " + ("ok" if wynik.get("ok") else "błąd"))
                await b.zapisz()
                if not wynik.get("ok"):
                    raise Blad(wynik.get("blad", "Nie udało się połączyć"), 502)
                return wynik
            if akcja == "donaty_ust":
                for sek in ("oglos", "ranga", "ranking", "pv"):
                    for k, v in (d.get(sek) or {}).items():
                        if k in ("kanal", "rola"):
                            v = int(v) if str(v or "").isdigit() else None
                        elif k in ("dni",):
                            v = max(1, min(365, int(v or 30)))
                        elif k in ("cel_kwota",):
                            v = max(0.0, float(str(v or 0).replace(",", ".")))
                        elif k in ("wl",):
                            v = bool(v)
                        else:
                            v = str(v or "")[:1000]
                        if k in u[sek] and k != "msg":
                            u[sek][k] = v
                if "link_wplat" in d:
                    lw = str(d.get("link_wplat") or "").strip()
                    if lw and not lw.startswith("https://"):
                        raise Blad("Link do wpłat musi zaczynać się od https://")
                    u["link_wplat"] = lw
                if d.get("gid"):
                    u["gid"] = int(d["gid"])
                await b.zapisz()
                self.loguj(login, "💸 ustawienia donatów")
                return True
            if akcja == "donaty_test":
                if d.get("gid"):
                    u["gid"] = int(d["gid"])
                await dn_.obsluz(b, {"nick": str(d.get("nick") or "Testowy Darczyńca")[:60], "kwota": float(str(d.get("kwota") or 10).replace(",", ".")),
                                     "waluta": "zł", "wiadomosc": str(d.get("wiadomosc") or "To tylko test 🙂")[:300], "discord_id": ""}, test=True)
                return True
            if akcja == "donaty_ranking":
                await dn_.odswiez_ranking(b)
                return True
            if akcja == "donaty_reset":
                u["suma"] = {}
                await b.zapisz()
                await dn_.odswiez_ranking(b)
                self.loguj(login, "💸 wyzerowany ranking donatów")
                return True
            raise Blad("Nieznana akcja", 404)
        if akcja == "serwery":
            return [{"id": str(g.id), "nazwa": g.name, "ikona": g.icon.url if g.icon else None, "ludzie": g.member_count}
                    for g in c.guilds]
        g = c.get_guild(int(d.get("g") or 0))
        if g is None:
            raise Blad("Nie znam tego serwera", 404)
        mod = self._modul
        for nazwa, pref in (("poziomy", "poziomy"), ("urodziny", "urodziny"), ("przypomnienia", "plan"), ("kanaly", "kanaly"), ("kanaly", "licznik"), ("kalendarz", "kalendarz")):
            if akcja == pref or akcja.startswith(pref + "_"):
                try:
                    wynik = await mod(nazwa).panel(b, g, akcja, d)
                except ValueError as err:
                    raise Blad(str(err)) from err
                except nextcord.Forbidden as err:
                    raise Blad("Bot nie ma uprawnień do tego na serwerze (sprawdź jego rangę i uprawnienia)") from err
                except nextcord.HTTPException as err:
                    raise Blad(f"Discord odmówił: {err.text or err}") from err
                if "_" in akcja:
                    self.loguj(login, f"✨ {akcja} ({g.name})")
                return wynik
        if akcja == "serwer":
            return {
                "id": str(g.id), "nazwa": g.name, "ikona": g.icon.url if g.icon else None, "ludzie": g.member_count,
                "kanaly": [{"id": str(ch.id), "nazwa": ch.name, "typ": "glos" if isinstance(ch, nextcord.VoiceChannel) else "tekst"}
                           for ch in sorted(g.channels, key=lambda x: x.position)
                           if isinstance(ch, (nextcord.TextChannel, nextcord.VoiceChannel))],
                "rangi": [{"id": str(r.id), "nazwa": r.name, "kolor": f"#{r.colour.value:06x}", "moge": r < g.me.top_role and not r.managed}
                          for r in sorted(g.roles, key=lambda r: -r.position) if not r.is_default()],
                "kategorie": [{"id": str(k.id), "nazwa": k.name} for k in g.categories],
                "przebrany": bool(b.serwer(g.id).get("przebranie")),
                "ikona_swieta": bool(b.serwer(g.id).get("ikona_swieta")),
                "status_wlasny": b.dane.get("status_wlasny") or "", "powitanie": b.serwer(g.id).get("powitanie") or "", "powitanie_kanal": str(b.serwer(g.id).get("powitanie_kanal") or ""),
                "g2137": (lambda m, u: {**u, "kanal": str(u.get("kanal") or ""), "mp3": m.mp3_url(u.get("link") or m.LINK)})(
                    self._modul("godzina2137"), self._modul("godzina2137").ust(b, g.id)),
            }
        if akcja == "czlonkowie":
            out = []
            for m in g.members:
                do = getattr(m, "communication_disabled_until", None) or getattr(m, "_timeout", None)
                out.append({"id": str(m.id), "nazwa": m.display_name, "login": str(m), "awatar": m.display_avatar.url, "bot": m.bot,
                            "rangi": [str(r.id) for r in m.roles if not r.is_default()],
                            "wlasciciel": m.id == g.owner_id, "dolaczyl": m.joined_at.isoformat() if m.joined_at else None,
                            "wyciszony": do.isoformat() if do and do > dt_util.utcnow() else None,
                            "warny": len(((b.serwer(g.id).get("warny") or {}).get(str(m.id))) or [])})
            return sorted(out, key=lambda x: (x["bot"], x["nazwa"].lower()))
        if akcja == "pulpit":
            tydzien = dt_util.utcnow() - timedelta(days=7)
            ludzie = [m for m in g.members if not m.bot]
            mz = mod("muzyka").ODTWARZACZE.get(g.id)
            return {
                "nazwa": g.name, "ikona": g.icon.url if g.icon else None, "ludzie": len(ludzie), "boty": len(g.members) - len(ludzie),
                "nowi": sorted(({"nazwa": m.display_name, "awatar": m.display_avatar.url, "kiedy": m.joined_at.isoformat()}
                                for m in ludzie if m.joined_at and m.joined_at > tydzien), key=lambda x: x["kiedy"], reverse=True)[:10],
                "nowi_ile": sum(1 for m in ludzie if m.joined_at and m.joined_at > tydzien),
                "kanaly": len(g.text_channels), "glosowe": len(g.voice_channels), "rangi": len(g.roles) - 1,
                "boost": g.premium_subscription_count or 0, "poziom": g.premium_tier,
                "na_glosowych": sum(1 for ch in g.voice_channels for m in ch.members if not m.bot),
                "zalozony": g.created_at.isoformat(), "ping": round((b.client.latency or 0) * 1000),
                "gra": mz.teraz.tytul if mz and mz.teraz else None,
                "dziennik": [w for w in self.dane["dziennik"] if "logowanie" not in w["co"]][:8],
                "aktywnosc": mod("poziomy").aktywnosc(b, g.id, 14),
                "top": mod("poziomy").ranking(b, g, 5),
                "urodziny": [x for x in (await mod("urodziny").panel(b, g, "urodziny", {}))["lista"] if x["jest"]][:4],
            }
        if akcja == "linki":
            sz = mod("straznik")
            dn = b.serwer(g.id)
            return {"lista": sz.dziennik(b, g.id)[:400], "blokuj": dn.get("blokuj_zaproszenia", True),
                    "nsfw_wl": (dn.get("nsfw") or {}).get("wl", True), "nsfw_kara": (dn.get("nsfw") or {}).get("kara", "kick"),
                    "log_kanal": str(dn.get("log_kanal") or ""), "widzi_tresc": bool(getattr(b, "tresc", False))}
        if akcja == "uprawnienia":
            ev = g.default_role
            rangi = sorted(g.roles, key=lambda r: -r.position)
            out_r = [{"id": str(r.id), "nazwa": "@everyone (wszyscy)" if r.is_default() else r.name, "kolor": f"#{r.colour.value:06x}",
                      "ile": len(g.members) if r.is_default() else len(r.members), "bot": r.managed,
                      "moge": (r < g.me.top_role) and not r.managed,
                      "upr": {k: bool(getattr(r.permissions, k, False)) for k in UPR}} for r in rangi]
            kanaly = []
            for ch in sorted(g.channels, key=lambda c: (c.category.position if c.category else -1, isinstance(c, nextcord.CategoryChannel) is False, c.position)):
                if isinstance(ch, (nextcord.CategoryChannel, nextcord.Thread)):
                    continue
                glos = isinstance(ch, (nextcord.VoiceChannel, nextcord.StageChannel))
                pe = ch.permissions_for(ev)
                def mozna(r, pe=None, ch=ch, glos=glos):
                    p = pe or ch.permissions_for(r)
                    return p.view_channel, (p.connect if glos else p.send_messages)
                wszyscy_w, wszyscy_p = mozna(ev, pe)
                widza = [] if wszyscy_w else [r.name for r in rangi if not r.is_default() and not r.managed and mozna(r)[0]]
                pisza = [] if wszyscy_p else [r.name for r in rangi if not r.is_default() and not r.managed and all(mozna(r))]
                kanaly.append({"id": str(ch.id), "nazwa": ch.name, "glos": glos, "kategoria": ch.category.name if ch.category else "",
                               "wszyscy_widza": wszyscy_w, "wszyscy_pisza": wszyscy_w and wszyscy_p, "widza": widza[:20], "pisza": pisza[:20]})
            wl = g.get_member(g.owner_id)
            return {"rangi": out_r, "kanaly": kanaly, "upr": UPR, "grozne": sorted(GROZNE),
                    "wlasciciel": wl.display_name if wl else "?", "bot_ranga": g.me.top_role.name}
        if akcja == "logi":
            dn = b.serwer(g.id)
            from .logi import ZAPR

            zapr = sorted(({"kod": k.replace("vanity:", ""), **v} for k, v in ZAPR.get(g.id, {}).items()), key=lambda x: -x["uses"])
            ranking = sorted((dn.get("zaproszenia_ranking") or {}).values(), key=lambda x: -x["ile"])
            return {"lista": dn.get("logi", [])[:1000], "log_kanal": str(dn.get("log_kanal") or ""), "zaproszenia": zapr[:50], "ranking": ranking[:20],
                    "kanaly": {k: str(v) for k, v in (dn.get("log_kanaly") or {}).items() if v},
                    "na_kanal": bool(dn.get("log_wszystko")), "wyl": bool(dn.get("logi_wyl"))}
        if akcja == "ankiety":
            return [{"id": k, **{x: v.get(x) for x in ("pytanie", "opcje", "anonimowa", "koniec", "zamknieta", "t", "autor")},
                     "kanal": str(v.get("kanal")), "wyniki": [list(v["glosy"].values()).count(i) for i in range(len(v["opcje"]))],
                     "razem": len(v["glosy"])} for k, v in sorted(b.serwer(g.id).get("ankiety", {}).items(), key=lambda x: x[1].get("t", ""), reverse=True)]
        if akcja == "streamy":
            dn = b.serwer(g.id)
            return {"lista": [{k: w.get(k) for k in ("id", "platforma", "nazwa", "pokaz", "ping", "live", "osoba_nazwa")} | {"kanal": str(w["kanal"])}
                              for w in dn.get("streamy", [])],
                    "kanaly": {k: str(v) for k, v in (dn.get("streamy_kanaly") or {}).items()}}
        if akcja == "warny":
            return mod("straznik").warny(b, g.id, int(d.get("u") or 0))
        if akcja == "wyszli":
            dn = b.serwer(g.id)
            zbanowani = {e.user.id async for e in g.bans(limit=1000)}
            wynik, byli = [], set()
            zrodla = [(w, "🚪 wyszedł/wyszła") for w in dn.get("logi", []) if w.get("r") == "wyjscie"]
            zrodla += [(w, "🔞 wyrzucony za link 18+") for w in dn.get("linki", []) if str(w.get("kara", "")).startswith("🔞")]
            zrodla.sort(key=lambda x: x[0].get("t", ""), reverse=True)
            for w, jak in zrodla:
                uid = str(w.get("kto_id") or "")
                if not uid.isdigit() or uid in byli or int(uid) in zbanowani or g.get_member(int(uid)):
                    continue
                byli.add(uid)
                u = b.client.get_user(int(uid))
                wynik.append({"id": uid, "nazwa": str(u) if u else w.get("kto", uid), "awatar": u.display_avatar.url if u else "",
                              "t": w.get("t", ""), "jak": jak})
                if len(wynik) >= 100:
                    break
            return wynik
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
                        em = e
                        if "{nick}" in (e.description or "") or "{nick}" in (e.title or ""):
                            em = e.copy()
                            em.description = (e.description or "").replace("{nick}", m.display_name)
                            em.title = (e.title or "").replace("{nick}", m.display_name) or None
                        await wd._wyslij(m, em)
                        await asyncio.sleep(1.2)

                self.hass.async_create_background_task(rozeslij(), f"{DOMAIN}_dm_wszyscy")
                return {"ile": len(ludzie)}
            if akcja == "odliczanie_post":
                ch = g.get_channel(int(d.get("kanal") or 0))
                if not isinstance(ch, nextcord.TextChannel):
                    raise Blad("Wybierz kanał tekstowy")
                await ch.send(embed=mod("licznik").embed_odliczania(g))
                self.loguj(login, f"⏳ odliczanie na #{ch.name} ({g.name})")
                return True
            if akcja == "losuj_rangi":
                wyn = await b.losuj(g)
                self.loguj(login, f"🎲 losowanie rang ({g.name}): {', '.join(wyn) if wyn else 'brak'}")
                return {"wynik": wyn}
            if akcja == "czysc":
                ch = g.get_channel(int(d.get("kanal") or 0))
                if not isinstance(ch, nextcord.TextChannel):
                    raise Blad("Wybierz kanał tekstowy")
                ile = max(1, min(int(d.get("ile", 10)), 200))
                kto = int(d.get("u") or 0)
                licz = [0]

                def pasuje(m: nextcord.Message) -> bool:
                    if kto and m.author.id != kto:
                        return False
                    licz[0] += 1
                    return licz[0] <= ile

                usuniete = await ch.purge(limit=ile if not kto else 500, check=pasuje, reason=powod, bulk=True)
                self.loguj(login, f"🧹 usunięte {len(usuniete)} wiadomości z #{ch.name} ({g.name})")
                return {"ile": len(usuniete)}
            if akcja == "slowmode":
                ch = g.get_channel(int(d.get("kanal") or 0))
                if not isinstance(ch, nextcord.TextChannel):
                    raise Blad("Wybierz kanał tekstowy")
                sek = max(0, min(int(d.get("sek", 0)), 21600))
                await ch.edit(slowmode_delay=sek, reason=powod)
                self.loguj(login, f"🐢 tryb powolny #{ch.name}: {sek} s ({g.name})")
                return True
            if akcja.startswith("weryfikacja") or akcja == "zweryfikuj":
                wf = mod("weryfikacja")
                if akcja == "weryfikacja":
                    return wf.stan(b, g) | {"regulamin": wf.regulamin(b, g.id), "domyslny": wf.REGULAMIN}
                if akcja == "weryfikacja_role":
                    ids = [str(int(x)) for x in (d.get("role") or []) if str(x).isdigit()][:10]
                    for i in ids:
                        r = g.get_role(int(i))
                        if r is None or r.managed or not r < g.me.top_role:
                            raise Blad("Bot nie może nadać tej rangi (musi być niżej niż ranga bota)", 403)
                    b.serwer(g.id).setdefault("weryfikacja", {})["role_po"] = ids
                    await b.zapisz()
                    if d.get("obecnym"):
                        w = b.serwer(g.id)["weryfikacja"]
                        zw = g.get_role(int(w.get("rola") or 0))
                        n = 0
                        for m in (zw.members if zw else []):
                            brak = [r for r in wf.role_po(b, g) if r not in m.roles]
                            if brak:
                                try:
                                    await m.add_roles(*brak, reason=powod)
                                    n += 1
                                except nextcord.HTTPException:
                                    pass
                        self.loguj(login, f"🏷️ rangi po weryfikacji + nadane {n} os. ({g.name})")
                        return {"nadane": n}
                    self.loguj(login, f"🏷️ rangi po weryfikacji ({g.name})")
                    return {"nadane": 0}
                if akcja == "weryfikacja_regulamin":
                    await wf.ustaw_regulamin(b, g, str(d.get("tekst", "")))
                    self.loguj(login, f"📜 zmieniony regulamin ({g.name})")
                    return True
                if akcja == "zweryfikuj":
                    w = b.serwer(g.id).get("weryfikacja") or {}
                    r = g.get_role(int(w.get("rola") or 0))
                    m = g.get_member(int(d.get("u") or 0))
                    if not r or not m:
                        raise Blad("Weryfikacja wyłączona albo osoby nie ma", 404)
                    await m.add_roles(r, reason=powod)
                    self.loguj(login, f"✅ zweryfikowany ręcznie {m.display_name} ({g.name})")
                    return True
                log = await (wf.wlacz(b, g) if akcja == "weryfikacja_wl" else wf.wylacz(b, g))
                self.loguj(login, ("🛡️ weryfikacja włączona" if akcja == "weryfikacja_wl" else "🔓 weryfikacja wyłączona") + f" ({g.name})")
                return {"log": log}
            if akcja == "bot_ust":
                st = str(d.get("status", "")).strip()[:120]
                pw = str(d.get("powitanie", "")).strip()[:500]
                b.dane["status_wlasny"] = st or None
                b.serwer(g.id)["powitanie"] = pw or None
                if "powitanie_kanal" in d:
                    pk = str(d.get("powitanie_kanal") or "")
                    if pk and not isinstance(g.get_channel(int(pk)), nextcord.TextChannel):
                        raise Blad("Wybierz kanał tekstowy na powitania")
                    b.serwer(g.id)["powitanie_kanal"] = int(pk) if pk else None
                await b.zapisz()
                await b.aktualizuj_status()
                self.loguj(login, f"⚙️ ustawienia bota: status „{st or 'automatyczny'}” ({g.name})")
                return True
            if akcja in ("g2137_ust", "g2137_test"):
                g37 = self._modul("godzina2137")
                u37 = g37.ust(b, g.id)
                if akcja == "g2137_test":
                    w = await g37.wybij_serwer(b, g, wymus=True)
                    self.loguj(login, f"🕯️ test 21:37 ({g.name})")
                    return w
                link = str(d.get("link") or "").strip()
                if link and not link.startswith(("http://", "https://")):
                    raise Blad("Link musi zaczynać się od http:// albo https://")
                kk = str(d.get("kanal") or "")
                if kk and not isinstance(g.get_channel(int(kk)), nextcord.TextChannel):
                    raise Blad("Wybierz kanał tekstowy")
                u37.update({"wl": bool(d.get("wl")), "glos": bool(d.get("glos")), "slowo": bool(d.get("slowo", True)), "link": link or g37.LINK, "kanal": int(kk) if kk else None})
                await b.zapisz()
                self.hass.async_create_background_task(g37.pobierz_wszystkie(b), "discord_dom_2137_mp3")
                self.loguj(login, f"🕯️ 21:37 {'włączona' if u37['wl'] else 'wyłączona'} ({g.name})")
                return True
            if akcja == "logi_ust":
                dn = b.serwer(g.id)
                if "na_kanal" in d:
                    dn["log_wszystko"] = bool(d["na_kanal"])
                if "wyl" in d:
                    dn["logi_wyl"] = bool(d["wyl"])
                if "log_kanal" in d:
                    lk = str(d.get("log_kanal") or "")
                    if lk and not isinstance(g.get_channel(int(lk)), nextcord.TextChannel):
                        raise Blad("Wybierz kanał tekstowy")
                    dn["log_kanal"] = int(lk) if lk else None
                if isinstance(d.get("kanaly"), dict):
                    kk = {}
                    for rodz, kid in d["kanaly"].items():
                        if not kid:
                            continue
                        if not isinstance(g.get_channel(int(kid)), nextcord.TextChannel):
                            raise Blad("Wybierz kanały tekstowe")
                        kk[str(rodz)[:20]] = int(kid)
                    dn["log_kanaly"] = kk
                if d.get("wyczysc"):
                    dn["logi"] = []
                await b.zapisz()
                self.loguj(login, f"📜 ustawienia logów ({g.name})")
                return True
            if akcja == "linki_ust":
                dn = b.serwer(g.id)
                dn["blokuj_zaproszenia"] = bool(d.get("blokuj"))
                if "nsfw_wl" in d:
                    dn["nsfw"] = {"wl": bool(d.get("nsfw_wl")), "kara": d.get("nsfw_kara") if d.get("nsfw_kara") in ("kick", "ban", "wycisz", "usun") else "kick"}
                lk = str(d.get("log_kanal") or "")
                if lk and not isinstance(g.get_channel(int(lk)), nextcord.TextChannel):
                    raise Blad("Wybierz kanał tekstowy")
                dn["log_kanal"] = int(lk) if lk else None
                await b.zapisz()
                self.loguj(login, f"🔗 ustawienia linków ({g.name}): blokada {'wł' if dn['blokuj_zaproszenia'] else 'wył'}")
                return True
            if akcja == "ranga_upr":
                r = g.get_role(int(d.get("r") or 0))
                if r is None or r.managed or not r < g.me.top_role:
                    raise Blad("Tej rangi bot nie może zmienić (musi być niżej niż ranga bota)", 403)
                nowe = d.get("upr") or {}
                p = nextcord.Permissions(r.permissions.value)
                zmiany = []
                for k in UPR:
                    if k in nowe and bool(nowe[k]) != getattr(p, k):
                        setattr(p, k, bool(nowe[k]))
                        zmiany.append(("+" if nowe[k] else "−") + k)
                if not zmiany:
                    return {"zmiany": 0}
                await r.edit(permissions=p, reason=powod)
                self.loguj(login, f"🔐 {r.name}: {' '.join(zmiany)[:200]} ({g.name})")
                return {"zmiany": len(zmiany)}
            if akcja == "streamy_dodaj":
                kid = int(d.get("kanal") or 0) or None
                if kid and not isinstance(g.get_channel(kid), nextcord.TextChannel):
                    raise Blad("Wybierz kanał tekstowy")
                os_ = g.get_member(int(d.get("osoba") or 0)) if d.get("osoba") else None
                wyn = await mod("streamy").dodaj_wiele(b, g, str(d.get("kto", ""))[:10000], str(d.get("platforma")), kid, str(d.get("ping") or ""), os_)
                ok = [x["pokaz"] for x in wyn if x["ok"]]
                if ok:
                    self.loguj(login, f"📺 obserwuję: {', '.join(ok)[:200]} ({g.name})")
                return wyn
            if akcja == "streamy_kanaly":
                mapa = await mod("streamy").utworz_kanaly(b, g)
                self.loguj(login, f"📺 kanały promo ({g.name})")
                return {k: str(v) for k, v in mapa.items()}
            if akcja == "streamy_usun":
                dn = b.serwer(g.id)
                dn["streamy"] = [w for w in dn.get("streamy", []) if w["id"] != d.get("id")]
                await b.zapisz()
                self.loguj(login, f"📺 usunięty obserwowany ({g.name})")
                return True
            if akcja == "warn":
                m = g.get_member(int(d.get("u") or 0))
                if not m or m.bot or m.id == g.owner_id:
                    raise Blad("Tej osobie nie da się dać ostrzeżenia")
                w = await mod("straznik").warn(b, g, m, str(d.get("powod", "")), konto.get("nazwa") or login)
                self.loguj(login, f"⚠️ ostrzeżenie dla {m.display_name} ({w['ile']}/3){' → ' + w['kara'] if w['kara'] else ''} ({g.name})")
                return w
            if akcja == "warn_usun":
                w = await mod("straznik").usun_warn(b, g.id, int(d.get("u") or 0), int(d.get("i", -1)))
                if not w:
                    raise Blad("Nie ma takiego ostrzeżenia", 404)
                self.loguj(login, f"🗑️ usunięte ostrzeżenie ({w['powod'][:60]}) ({g.name})")
                return True
            if akcja.startswith("ankieta_"):
                an = mod("ankiety")
                if akcja == "ankieta_nowa":
                    ch = g.get_channel(int(d.get("kanal") or 0))
                    if not isinstance(ch, nextcord.TextChannel):
                        raise Blad("Wybierz kanał tekstowy")
                    try:
                        aid = await an.nowa(b, g, ch, str(d.get("pytanie", "")), [x for x in str(d.get("opcje", "")).replace(";", "\n").split("\n")],
                                            float(d.get("godziny") or 0), bool(d.get("anonimowa", True)), konto.get("nazwa") or login)
                    except ValueError as err:
                        raise Blad(str(err)) from err
                    self.loguj(login, f"📊 ankieta: {str(d.get('pytanie'))[:60]} ({g.name})")
                    return {"id": aid}
                if akcja == "ankieta_zamknij":
                    await an.zamknij(b, g, str(d.get("id")))
                    return True
                if akcja == "ankieta_usun":
                    a = b.serwer(g.id).get("ankiety", {}).pop(str(d.get("id")), None)
                    if a:
                        ch = g.get_channel(int(a["kanal"]))
                        try:
                            if ch:
                                await (await ch.fetch_message(int(a["msg"]))).delete()
                        except nextcord.HTTPException:
                            pass
                    await b.zapisz()
                    return True
            if akcja == "warny_usun":
                dn = b.serwer(g.id)
                (dn.get("warny") or {}).pop(str(d.get("u")), None)
                await b.zapisz()
                self.loguj(login, f"🧽 wyczyszczone ostrzeżenia {d.get('nazwa') or d.get('u')} ({g.name})")
                return True
            if akcja in ("ikona_swieta", "ikona_przywroc", "koniec_swiat"):
                sz = mod("straznik")
                try:
                    if akcja == "ikona_swieta":
                        wyn = [await sz.ikona_swieta(b, g)]
                    elif akcja == "ikona_przywroc":
                        wyn = [await sz.ikona_przywroc(b, g) or "nic do przywrócenia"]
                    else:
                        wyn = await sz.koniec_swiat(b, g)
                except FileNotFoundError as err:
                    raise Blad(str(err), 404) from err
                self.loguj(login, f"🖼️ {akcja} ({g.name})")
                return {"log": wyn}
            if akcja == "przebranie":
                pb = mod("przebranie")
                log = await (pb.wlacz(b, g) if d.get("wlacz") else pb.wylacz(b, g))
                self.loguj(login, ("🎄 przebranie serwera" if d.get("wlacz") else "↩️ zdjęte przebranie") + f" ({g.name})")
                return {"zmiany": len(log)}
            if akcja in ("sugestie", "sugestie_ust", "self_role_wyslij"):
                sg = mod("sugestie")
                dn = b.serwer(g.id)
                if akcja == "sugestie":
                    ch = sg._kanal_sugestii(b, g)
                    sr = dn.get("self_role") or {}
                    return {"kanal": str(ch.id) if ch else "", "lista": sorted((dn.get("sugestie") or {}).values(), key=lambda x: -x["nr"])[:30],
                            "sr": {"kanal": str(sr.get("kanal") or ""), "tytul": sr.get("tytul", ""), "opis": sr.get("opis", ""),
                                   "role": [{**r, "id": str(r["id"])} for r in sr.get("role", [])]}}
                if akcja == "sugestie_ust":
                    k = str(d.get("kanal") or "")
                    if k and not isinstance(g.get_channel(int(k)), nextcord.TextChannel):
                        raise Blad("Wybierz kanał tekstowy")
                    dn["sugestie_kanal"] = int(k) if k else None
                    await b.zapisz()
                    self.loguj(login, f"💡 kanał sugestii ({g.name})")
                    return True
                role = []
                for r in (d.get("role") or [])[:25]:
                    rola = g.get_role(int(r.get("id") or 0))
                    if not rola or rola.managed or rola >= g.me.top_role or rola.permissions.administrator or rola.permissions.manage_guild:
                        raise Blad(f"Rangi „{rola.name if rola else '?'}” nie można dawać przyciskiem (za wysoko albo ma uprawnienia admina)")
                    role.append({"id": rola.id, "emoji": str(r.get("emoji") or "")[:8], "opis": str(r.get("opis") or "")[:80]})
                if not role:
                    raise Blad("Dodaj przynajmniej jedną rangę")
                try:
                    await sg.wyslij_role(b, g, int(d.get("kanal") or 0), role, str(d.get("tytul") or "")[:200], str(d.get("opis") or "")[:1000])
                except ValueError as err:
                    raise Blad(str(err)) from err
                self.loguj(login, f"🎭 self-role ({g.name}): {len(role)} rang")
                return True
            if akcja in ("zasady", "zasady_ust", "ocena"):
                zs = mod("zasady")
                if akcja == "zasady":
                    u = zs.ust(b, g.id)
                    ch = zs._kanal_ocen(b, g)
                    oc = sorted(((k, o) for k, o in (b.serwer(g.id).get("oceny") or {}).items()), key=lambda x: -int(x[0]))
                    return {**u, "ping": [str(r.id) for r in zs.role_ekipy(b, g)], "ping_auto": u.get("ping") is None,
                            "kanal_ocen": str(ch.id) if ch else "", "punkty": [{"nr": n, "t": t} for n, t in zs.punkty(b, g.id).items()],
                            "oceny": [{"id": k, **{x: v for x, v in o.items() if x not in ("uid", "msg", "kanal", "wiad", "dm")}, "uid": str(o["uid"]),
                                       "opcje": [[op, *zs.DECYZJE[op][:2]] for op in o.get("opcje", [])]} for k, o in oc[:60]]}
                if akcja == "ocena":
                    kto = (self.dane["konta"].get(login) or {}).get("nazwa") or login
                    try:
                        return await zs.decyduj(b, g, str(d.get("id")), str(d.get("co")), f"{kto} (panel)")
                    except (ValueError, KeyError) as err:
                        raise Blad(str(err)) from err
                u = b.serwer(g.id).setdefault("zasady", {})
                for k in ("wl", "ai", "dane", "caps", "scam", "nick", "pv"):
                    u[k] = bool(d.get(k))
                u["kick_po"] = max(0, min(int(d.get("kick_po") or 0), 50))
                u["tryb"] = "auto" if d.get("tryb") == "auto" else "ocena"
                k = str(d.get("kanal_ocen") or "")
                if k and not isinstance(g.get_channel(int(k)), nextcord.TextChannel):
                    raise Blad("Wybierz kanał tekstowy")
                u["kanal_ocen"] = int(k) if k else None
                u["ping"] = None if d.get("ping_auto") else [int(x) for x in (d.get("ping") or []) if g.get_role(int(x))][:10]
                await b.zapisz()
                self.loguj(login, f"📜 pilnowanie regulaminu ({g.name})")
                return True
            if akcja in ("ochrona", "ochrona_ust"):
                oc = mod("ochrona")
                if akcja == "ochrona":
                    return {**oc.ust(b, g.id), "raid_teraz": oc.tryb_raid(g.id)}
                u = b.serwer(g.id).setdefault("ochrona", {})
                u.update(spam=bool(d.get("spam")), raid=bool(d.get("raid")), raid_ile=max(3, min(int(d.get("raid_ile") or 8), 50)),
                         mlode_dni=max(0, min(int(d.get("mlode_dni") or 0), 365)),
                         mlode_kara=d.get("mlode_kara") if d.get("mlode_kara") in ("log", "timeout", "kick") else "log")
                if d.get("raid_stop"):
                    oc.RAID_DO.pop(g.id, None)
                await b.zapisz()
                self.loguj(login, f"🛡️ ustawienia ochrony ({g.name})")
                return True
            if akcja in ("tickety", "tickety_ust", "ticket_zamknij"):
                tk = mod("tickety")
                u = tk.ust(b, g.id)
                if akcja == "tickety":
                    return {"kanal": str(u.get("kanal") or ""), "kategoria": str(u.get("kategoria") or ""), "rola": str(u.get("rola") or ""),
                            "tytul": u.get("tytul", ""), "opis": u.get("opis", ""),
                            "kategorie": [{"id": str(k.id), "nazwa": k.name} for k in g.categories],
                            "otwarte": [{"kanal": cid, "nazwa": getattr(g.get_channel(int(cid)), "name", "?"), **{k: v for k, v in t.items() if k != "autor"},
                                         "autor": str(t["autor"])} for cid, t in (u.get("otwarte") or {}).items()],
                            "historia": [{**h, "autor": str(h.get("autor"))} for h in (u.get("historia") or [])[:30]]}
                if akcja == "ticket_zamknij":
                    ch = g.get_channel(int(d.get("kanal") or 0))
                    if not isinstance(ch, nextcord.TextChannel):
                        u.get("otwarte", {}).pop(str(d.get("kanal")), None)
                        await b.zapisz()
                        return True
                    kto = g.get_member(int((self.dane["konta"].get(login) or {}).get("discord_id") or 0))
                    b.hass.async_create_task(tk.zamknij(b, g, ch, kto or g.me))
                    self.loguj(login, f"🎫 zamknięte zgłoszenie {ch.name} ({g.name})")
                    return True
                for pole, typ in (("kategoria", nextcord.CategoryChannel), ("rola", None)):
                    v = str(d.get(pole) or "")
                    if v and typ and not isinstance(g.get_channel(int(v)), typ):
                        raise Blad("Wybierz kategorię")
                    if v and pole == "rola" and not g.get_role(int(v)):
                        raise Blad("Nie ma takiej rangi")
                    u[pole] = int(v) if v else None
                try:
                    await tk.wyslij_panel(b, g, int(d.get("kanal") or 0), str(d.get("tytul") or "")[:200], str(d.get("opis") or "")[:1500])
                except ValueError as err:
                    raise Blad(str(err)) from err
                self.loguj(login, f"🎫 panel zgłoszeń ({g.name})")
                return True
            if akcja in ("konkursy", "konkurs", "konkurs_koniec", "konkurs_ponownie"):
                kk = mod("konkursy")
                lista = kk._lista(b, g.id)
                if akcja == "konkursy":
                    return sorted([{"id": mid, **{k: v for k, v in x.items() if k not in ("uczestnicy", "wygrani", "od")},
                                    "ludzie": len(x["uczestnicy"]),
                                    "wygrani": [getattr(g.get_member(int(w)), "display_name", str(w)) for w in x.get("wygrani", [])]}
                                   for mid, x in lista.items()], key=lambda x: (x["zakonczony"], x["koniec"]))[:40]
                try:
                    if akcja == "konkurs":
                        dl = kk.czas(str(d.get("czas") or ""))
                        if not dl:
                            raise Blad("Czas wpisz np. 30m, 2h, 1d, 1d12h")
                        if not str(d.get("nagroda") or "").strip():
                            raise Blad("Wpisz nagrodę")
                        await kk.utworz(b, g, int(d.get("kanal") or 0), str(d["nagroda"]).strip(), dl, int(d.get("ile") or 1), str(d.get("opis") or ""),
                                       None, int(d.get("rola") or 0) or None, int(d.get("dni") or 0), bool(d.get("bonus")))
                        self.loguj(login, f"🎉 konkurs „{d['nagroda']}” ({g.name})")
                        return True
                    w = await kk.zakoncz(b, g, str(d.get("id")), ponownie=akcja == "konkurs_ponownie")
                except ValueError as err:
                    raise Blad(str(err)) from err
                self.loguj(login, f"🎉 {akcja} ({g.name})")
                return {"wygrani": [getattr(g.get_member(int(x)), "display_name", str(x)) for x in w]}
            if akcja in ("boost", "boost_ust", "boost_test"):
                bs = mod("boost")
                u = bs.ust(b, g.id)
                if akcja == "boost":
                    return {"wl": u["wl"], "kanal": str(u.get("kanal") or ""), "tekst": u.get("tekst") or "", "pv": u["pv"],
                            "domyslny": bs.DOMYSLNY, "ile": g.premium_subscription_count or 0, "poziom": g.premium_tier,
                            "boosterzy": [{"nazwa": m.display_name, "awatar": m.display_avatar.url, "od": m.premium_since.isoformat() if m.premium_since else ""}
                                          for m in g.premium_subscribers]}
                if akcja == "boost_ust":
                    k = str(d.get("kanal") or "")
                    if k and not isinstance(g.get_channel(int(k)), nextcord.TextChannel):
                        raise Blad("Wybierz kanał tekstowy")
                    u.update(wl=bool(d.get("wl")), kanal=int(k) if k else None, tekst=str(d.get("tekst") or "")[:800], pv=bool(d.get("pv")))
                    await b.zapisz()
                    self.loguj(login, f"💎 ustawienia boostów ({g.name})")
                    return True
                m = g.get_member(int(konto.get("discord_id") or 0)) or next((g.get_member(w) for w in getattr(b, "wlasciciele", set()) if g.get_member(w)), None) or g.owner
                if not (u.get("kanal") or g.system_channel):
                    raise Blad("Najpierw wybierz i zapisz kanał boostów")
                await bs.oglos(b, m, test=True)
                return True
            if akcja == "powitanie_test":
                dn = b.serwer(g.id)
                if not g.get_channel(int(dn.get("powitanie_kanal") or 0)):
                    raise Blad("Najpierw wybierz i zapisz kanał powitań")
                m = g.get_member(int(konto.get("discord_id") or 0)) or next((g.get_member(w) for w in getattr(b, "wlasciciele", set()) if g.get_member(w)), None) or g.owner
                if not m:
                    raise Blad("Nie znalazłem Cię na serwerze – zaloguj się przez Discorda")
                await mod("serwer").powitaj(b, m)
                return True
            if akcja == "film":
                ch = g.get_channel(int(d.get("kanal") or 0))
                if not isinstance(ch, nextcord.VoiceChannel):
                    raise Blad("Wybierz kanał głosowy")
                fm = mod("film")
                url = await fm.seans(ch, konto.get("nazwa") or login)
                tk = g.get_channel(int(d.get("tekst") or 0))
                if isinstance(tk, nextcord.TextChannel):
                    e, v = fm.embed(ch, url, str(d.get("link") or "") if str(d.get("link") or "").startswith("http") else "", konto.get("nazwa") or login)
                    await tk.send(embed=e, view=v)
                self.loguj(login, f"🎬 seans na 🔊{ch.name} ({g.name})")
                return {"url": url}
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

    # ------------------------------------------------------------ strona (GitHub)
    async def _gh(self, metoda: str, plik: str, tresc: Any = None, sha: str | None = None, opis: str = "") -> Any:
        import base64

        from homeassistant.helpers.aiohttp_client import async_get_clientsession

        token = self.dane.get("github_token")
        if not token:
            raise Blad("Najpierw wklej token GitHuba (zakładka Strona → Połączenie)", 412)
        url = f"https://api.github.com/repos/{REPO_STRONY}/contents/{plik}"
        nagl = {"Authorization": f"Bearer {token}", "Accept": "application/vnd.github+json", "X-GitHub-Api-Version": "2022-11-28"}
        sesja = async_get_clientsession(self.hass)
        if metoda == "GET":
            async with sesja.get(url, headers=nagl) as r:
                if r.status == 404:
                    return None, None
                if r.status in (401, 403):
                    raise Blad("GitHub odrzucił token – sprawdź, czy ma dostęp „Contents: Read and write” do ha-niezbednik", 502)
                j = await r.json()
                return json.loads(base64.b64decode(j["content"]).decode()), j["sha"]
        body = {"message": opis or f"Panel: zmiana {plik}",
                "content": base64.b64encode((json.dumps(tresc, ensure_ascii=False, indent=2) + "\n").encode()).decode()}
        if sha:
            body["sha"] = sha
        async with sesja.put(url, headers=nagl, json=body) as r:
            if r.status == 409:
                raise Blad("Ktoś zmienił plik w międzyczasie – odśwież i spróbuj jeszcze raz", 409)
            if r.status == 403:
                raise Blad("Token GitHuba ma tylko odczyt – na GitHubie w ustawieniach tokena zmień Contents na „Read and write” (repo ha-niezbednik)", 502)
            if r.status >= 300:
                raise Blad(f"GitHub: błąd {r.status}", 502)
            return True

    async def _strona(self, login: str, akcja: str, d: dict) -> Any:
        if akcja == "github_token":
            t = str(d.get("token_gh", "")).strip()
            if t and not t.startswith(("github_pat_", "ghp_")):
                raise Blad("To nie wygląda na token GitHuba")
            if t:
                self.dane["github_token"] = t
            else:
                self.dane.pop("github_token", None)
            self.loguj(login, "🔐 token GitHuba " + ("zapisany" if t else "usunięty"))
            return True
        if akcja == "strona":
            if not self.dane.get("github_token"):
                return {"polaczona": False, "sekcje": SEKCJE, "swieta": SWIETA, "dodatki": DODATKI}
            cfg, _ = await self._gh("GET", PLIK_CFG)
            proj, _ = await self._gh("GET", PLIK_PROJ)
            return {"polaczona": True, "cfg": {**DOMYSLNA_CFG, **(cfg or {})}, "projekty": proj or [], "sekcje": SEKCJE, "swieta": SWIETA, "dodatki": DODATKI}
        if akcja == "strona_zapisz":
            c = d.get("cfg") or {}
            o = c.get("ogloszenie") or {}
            link = str(o.get("link", "")).strip()[:300]
            if link and not link.startswith("https://"):
                raise Blad("Link w ogłoszeniu musi zaczynać się od https://")
            nowa = {
                "ogloszenie": {"wl": bool(o.get("wl")), "tekst": str(o.get("tekst", ""))[:400], "link": link,
                               "kolor": o.get("kolor") if o.get("kolor") in ("czerwony", "zielony", "zloty", "niebieski") else "czerwony",
                               "do": str(o.get("do", ""))[:10]},
                "swieto": c.get("swieto") if c.get("swieto") in SWIETA else "",
                "ukryte": [x for x in (c.get("ukryte") or []) if x in SEKCJE],
                "wylaczone": [x for x in (c.get("wylaczone") or []) if x in DODATKI],
                "ukryte_projekty": [str(x)[:100] for x in (c.get("ukryte_projekty") or [])][:60],
                "zmiana": dt_util.now().isoformat(timespec="seconds"),
            }
            stara, sha = await self._gh("GET", PLIK_CFG)
            if "ukryte_projekty" not in c:
                nowa["ukryte_projekty"] = (stara or {}).get("ukryte_projekty") or []
            if "wylaczone" not in c:
                nowa["wylaczone"] = (stara or {}).get("wylaczone") or []
            await self._gh("PUT", PLIK_CFG, nowa, sha, "Panel: ustawienia strony")
            if nowa["ogloszenie"]["wl"] and nowa["ogloszenie"]["tekst"]:
                try:
                    await self._modul("fb").auto(self.bot(), "ogloszenia", "📣 " + nowa["ogloszenie"]["tekst"],
                                                 nowa["ogloszenie"]["link"] or "https://webdroonix.github.io/ha-niezbednik/")
                except Blad:
                    pass
            self.loguj(login, "🌐 zmiana ustawień strony")
            return True
        if akcja == "strona_projekty":
            lista = []
            for p in (d.get("projekty") or [])[:60]:
                repo = str(p.get("repo", "")).strip()
                if not re.fullmatch(r"[A-Za-z0-9._-]{1,100}", repo):
                    raise Blad(f"Zła nazwa repo: {repo[:40]}")
                wpis = {"repo": repo, "title": str(p.get("title", ""))[:80], "type": str(p.get("type", "integration"))[:20],
                        "desc": str(p.get("desc", ""))[:400]}
                if p.get("beta"):
                    wpis["beta"] = True
                # link do pobrania (np. aplikacja) i własna ikonka – wcześniej ginęły przy zapisie
                for k in ("download", "icon"):
                    v = str(p.get(k) or "").strip()[:300]
                    if not v:
                        continue
                    if k == "download" and not v.startswith("https://"):
                        raise Blad(f"Link do pobrania w „{wpis['title'] or repo}” musi zaczynać się od https://")
                    if k == "icon" and not (v.startswith("https://") or re.fullmatch(r"icons/[A-Za-z0-9._-]{1,100}", v)):
                        raise Blad(f"Ikonka w „{wpis['title'] or repo}”: link https://… albo icons/nazwa.png")
                    wpis[k] = v
                lista.append(wpis)
            if len({w["repo"].lower() for w in lista}) != len(lista):
                raise Blad("To samo repo jest na liście dwa razy")
            stare, sha = await self._gh("GET", PLIK_PROJ)
            await self._gh("PUT", PLIK_PROJ, lista, sha, "Panel: lista projektów")
            # usunięte w panelu → ukryte na stronie (strona sama dociąga repo z tagiem webdroonix-ha)
            nowe = {p["repo"].lower() for p in lista}
            usuniete = {p.get("repo", "").lower() for p in (stare or [])} - nowe
            cfg, sha_c = await self._gh("GET", PLIK_CFG)
            cfg = {**DOMYSLNA_CFG, **(cfg or {})}
            ukr = {x.lower() for x in cfg.get("ukryte_projekty") or []}
            ukr = (ukr | usuniete) - nowe  # przywrócony projekt znowu widoczny
            if ukr != {x.lower() for x in cfg.get("ukryte_projekty") or []}:
                cfg["ukryte_projekty"] = sorted(ukr)
                await self._gh("PUT", PLIK_CFG, cfg, sha_c, "Panel: ukryte projekty")
            self.loguj(login, f"🌐 projekty na stronie ({len(lista)})")
            return True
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
        if not od_kontenera(request):
            return self._odp(request, {"blad": "Panel Grażyny działa w osobnym kontenerze, nie w Home Assistancie"}, 403)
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
        ip = prawdziwe_ip(request)
        akcja = str(d.get("akcja", ""))
        try:
            if akcja == "zaloguj":
                return self._odp(request, await self.panel.zaloguj(ip, str(d.get("login", ""))[:40], str(d.get("haslo", ""))[:200], request.headers.get("User-Agent", "")[:300]))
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


def _bezpieczny_powrot(wroc: str, request: web.Request) -> bool:
    from urllib.parse import urlparse

    u = urlparse(wroc)
    if u.scheme not in ("http", "https") or not u.netloc:
        return False
    return f"{u.scheme}://{u.netloc}" in ORIGINS or u.netloc == request.host


_REDIRECTY: dict[str, Any] = {"lista": [], "kiedy": 0.0}


async def _adres_powrotu(panel: "Panel", cb: str, host: str) -> str:
    """Discord przyjmuje tylko adresy powrotu wpisane w Developer Portal. Gdy panel jest otwarty z innego adresu
    (np. osobny kontener albo Tailscale), bierzemy wpisany adres HA – po logowaniu i tak wracamy do panelu (wroc)."""
    from homeassistant.helpers.aiohttp_client import async_get_clientsession

    if time.time() - _REDIRECTY["kiedy"] > 600:
        try:
            async with async_get_clientsession(panel.hass).get("https://discord.com/api/v10/applications/@me", timeout=15,
                                                               headers={"Authorization": f"Bot {panel.bot().token}"}) as r:
                if r.status == 200:
                    _REDIRECTY["lista"] = [u for u in ((await r.json()).get("redirect_uris") or []) if u.endswith(URL_API + "/discord_cb")]
                    _REDIRECTY["kiedy"] = time.time()
        except Exception:  # noqa: BLE001
            _LOGGER.debug("Panel: nie pobrałem adresów powrotu z Discorda", exc_info=True)
    lista = _REDIRECTY["lista"]
    if not lista or cb in lista:
        return cb
    from urllib.parse import urlparse

    przez_ts = host.startswith("100.") or ".ts.net" in host

    def ts(u: str) -> bool:
        h = urlparse(u).hostname or ""
        return h.startswith("100.") or h.endswith(".ts.net")

    return next((u for u in lista if ts(u) == przez_ts), lista[0])


class DiscordStartView(HomeAssistantView):
    url = URL_API + "/discord"
    name = "api:discord_dom:panel:discord"
    requires_auth = False

    def __init__(self, panel: Panel) -> None:
        self.panel = panel

    async def get(self, request: web.Request) -> web.StreamResponse:
        from urllib.parse import urlencode

        if not od_kontenera(request):
            return web.Response(text="Panel Grażyny działa w osobnym kontenerze", status=403)
        wroc = request.query.get("wroc", "")
        if not _bezpieczny_powrot(wroc, request):
            return web.Response(text="Zły adres powrotu", status=400)
        if not self.panel.dane.get("discord_secret"):
            raise web.HTTPFound(wroc.split("#")[0] + "#dd_blad=" + "Logowanie przez Discord nie jest jeszcze włączone")
        try:
            bot = self.panel.bot()
        except Blad:
            raise web.HTTPFound(wroc.split("#")[0] + "#dd_blad=Bot nie działa") from None
        teraz = time.time()
        self.panel.stany = {k: v for k, v in self.panel.stany.items() if v["do"] > teraz}
        if len(self.panel.stany) > 200:
            return web.Response(text="Za dużo prób", status=429)
        stan = secrets.token_urlsafe(24)
        cb = await _adres_powrotu(self.panel, f"{request.scheme}://{request.host}{URL_API}/discord_cb", request.host)
        self.panel.stany[stan] = {"wroc": wroc.split("#")[0], "do": teraz + 600, "cb": cb}
        q = urlencode({"client_id": bot.client.user.id, "response_type": "code", "scope": "identify", "redirect_uri": cb,
                       "state": stan, "prompt": "none"})
        raise web.HTTPFound("https://discord.com/oauth2/authorize?" + q)


class DiscordPowrotView(HomeAssistantView):
    url = URL_API + "/discord_cb"
    name = "api:discord_dom:panel:discord_cb"
    requires_auth = False

    def __init__(self, panel: Panel) -> None:
        self.panel = panel

    async def get(self, request: web.Request) -> web.StreamResponse:
        from urllib.parse import quote

        from homeassistant.helpers.aiohttp_client import async_get_clientsession

        st = self.panel.stany.pop(request.query.get("state", ""), None)
        if not st or st["do"] < time.time():
            return web.Response(text="Link logowania wygasł – spróbuj jeszcze raz", status=400)
        wroc = st["wroc"]

        def blad(t: str) -> web.HTTPFound:
            return web.HTTPFound(wroc + "#dd_blad=" + quote(t))

        ip = prawdziwe_ip(request)
        ua = request.headers.get("User-Agent", "")[:300]
        p = [t for t in self.panel.proby.get(ip, []) if time.time() - t < BLOKADA]
        if len(p) >= MAX_PROB:
            raise blad("Za dużo prób – spróbuj za 15 minut")
        kod = request.query.get("code")
        if not kod:
            raise blad("Logowanie anulowane")
        bot = self.panel.bot()
        sesja = async_get_clientsession(self.panel.hass)
        async with sesja.post("https://discord.com/api/v10/oauth2/token", data={
            "client_id": str(bot.client.user.id), "client_secret": self.panel.dane.get("discord_secret", ""),
            "grant_type": "authorization_code", "code": kod, "redirect_uri": st["cb"],
        }) as r:
            if r.status != 200:
                _LOGGER.warning("Panel: Discord OAuth token %s: %s", r.status, (await r.text())[:200])
                raise blad("Discord odrzucił logowanie – sprawdź Client Secret i Redirect w Developer Portal")
            at = (await r.json()).get("access_token")
        async with sesja.get("https://discord.com/api/v10/users/@me", headers={"Authorization": f"Bearer {at}"}) as r:
            ja = await r.json()
        uid = int(ja.get("id") or 0)
        login = self.panel.konto_discord(uid)
        nazwa = ja.get("global_name") or ja.get("username") or str(uid)
        if not login:
            p.append(time.time())
            self.panel.proby[ip] = p
            self.panel.loguj(nazwa[:40], f"❌ Discord bez dostępu ({uid}) z {ip}")
            self.panel.hass.async_create_task(self.panel.straznik(f"{nazwa[:30]} (Discord)", ip, ua, False, "Discord"))
            await self.panel.zapisz()
            raise blad(f"{nazwa}, nie masz dostępu do panelu. Poproś właściciela o dodanie Twojego konta Discord.")
        token = self.panel._sesja(login, ip, ua)
        self.panel.loguj(login, f"✅ logowanie przez Discord ({nazwa}) z {ip}")
        self.panel.hass.async_create_task(self.panel.straznik(login, ip, ua, True, "Discord", token))
        await self.panel.zapisz()
        raise web.HTTPFound(wroc + "#dd_token=" + token)


class PlikView(HomeAssistantView):
    """Strona panelu – tylko dla kontenera (synchronizacja co 5 min), nikt inny jej z HA nie pobierze."""

    url = URL_API + "/plik"
    name = "api:discord_dom:panel:plik"
    requires_auth = False

    async def get(self, request: web.Request) -> web.StreamResponse:
        if not od_kontenera(request):
            return web.Response(status=404)
        return web.FileResponse(Path(__file__).parent / "panel_www" / "index.html", headers={"Cache-Control": "no-store"})


async def async_setup_panel(hass: HomeAssistant) -> None:
    panel = Panel(hass)
    await panel.wczytaj()
    if not panel.dane["konta"]:
        _LOGGER.warning("Panel discord_dom: brak kont – utwórz je usługą discord_dom.panel_konto")
    hass.http.register_view(PanelView(panel))
    hass.http.register_view(DiscordStartView(panel))
    hass.http.register_view(DiscordPowrotView(panel))
    hass.http.register_view(PlikView())
    # strona panelu w HA (/discord_dom_panel) wyłączona 17.12.2026 – panel jest tylko w osobnym kontenerze
    hass.data[f"{DOMAIN}_panel"] = panel
