"""Donaty z własnego API (Express, np. http://192.168.1.44:3000 – Tipply): zdarzenia na żywo z /events (SSE), cel z /api/goal.

Po każdej wpłacie (każda opcja włączana w panelu → 💸 Donaty):
  1) ogłoszenie na wybranym kanale,
  2) ranga „💖 Supporter” na X dni (gdy nick z wpłaty pasuje do osoby z serwera),
  3) ranking wspierających + cel z paskiem (wiadomość na kanale aktualizowana na żywo),
  4) podziękowanie na PV.
Klucz API trzymany tylko w .storage HA (wklejany w panelu).
"""
from __future__ import annotations

import asyncio
from datetime import timedelta
import json
import logging
import re

import aiohttp
import nextcord

from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.util import dt as dt_util

_LOGGER = logging.getLogger(__name__)
TRYBY = ("bearer", "x-api-key", "token", "key")
DOMYSLNE = {
    "url": "http://192.168.1.44:3000", "klucz": None, "tryb": None, "gid": None, "link_wplat": "",
    "oglos": {"wl": True, "kanal": None, "tekst": "💖 **{nick}** wsparł(a) serwer kwotą **{kwota}**! {wiadomosc}"},
    "ranga": {"wl": False, "rola": None, "dni": 30},
    "ranking": {"wl": True, "kanal": None, "msg": None, "cel_nazwa": "Utrzymanie serwera i bota", "cel_kwota": 0.0},
    "pv": {"wl": True, "tekst": "💖 Dziękuję za wsparcie, {nick}! Twoja wpłata ({kwota}) bardzo pomaga w rozwoju serwera i bota. 🙏"},
    "historia": [], "suma": {}, "surowe": [], "stan": "nie połączono", "nadane": {},
}


def ust(bot) -> dict:
    d = bot.dane.setdefault("donaty", {})
    for k, v in DOMYSLNE.items():
        if isinstance(v, dict):
            d.setdefault(k, {})
            for kk, vv in v.items():
                d[k].setdefault(kk, vv)
        else:
            d.setdefault(k, list(v) if isinstance(v, list) else v)
    return d


def _naglowki(d: dict, tryb: str | None = None) -> tuple[dict, dict]:
    tryb = tryb or d.get("tryb") or "bearer"
    k = d.get("klucz") or ""
    if tryb == "bearer":
        return {"Authorization": f"Bearer {k}"}, {}
    if tryb == "x-api-key":
        return {"x-api-key": k}, {}
    return {}, {tryb: k}


async def polacz_test(bot) -> dict:
    """Sprawdza klucz – próbuje kolejnych sposobów autoryzacji na /api/goal i zapamiętuje działający."""
    d = ust(bot)
    s = async_get_clientsession(bot.hass)
    for tryb in TRYBY:
        h, q = _naglowki(d, tryb)
        try:
            async with s.get(d["url"].rstrip("/") + "/api/goal", headers=h, params=q, timeout=10) as r:
                if r.status == 200:
                    d["tryb"] = tryb
                    tekst = await r.text()
                    await bot.zapisz()
                    return {"ok": True, "tryb": tryb, "cel": tekst[:500]}
        except aiohttp.ClientError as err:
            return {"ok": False, "blad": f"Brak połączenia z {d['url']}: {err}"}
    return {"ok": False, "blad": "API odrzuca klucz (401) – sprawdź klucz"}


def _liczba(x) -> float | None:
    try:
        return float(str(x).replace(",", ".").replace("zł", "").strip())
    except (TypeError, ValueError):
        return None


def rozbierz(dane: dict) -> dict | None:
    """Wyciąga z dowolnego JSON-a wpłatę: nick, kwota, waluta, wiadomość, discord_id."""
    if not isinstance(dane, dict):
        return None
    plaskie = dict(dane)
    for k in ("data", "donation", "payload", "tip", "message_data"):
        if isinstance(dane.get(k), dict):
            plaskie = {**dane[k], **{kk: vv for kk, vv in dane.items() if not isinstance(vv, dict)}}
            break
    typ = str(plaskie.get("type") or plaskie.get("event") or plaskie.get("typ") or "").lower()
    if typ and not any(x in typ for x in ("don", "tip", "wpl", "wpł", "pay")):
        return None
    kwota = None
    for k in ("amount", "kwota", "value", "price", "sum", "suma"):
        if k in plaskie:
            kwota = _liczba(plaskie[k])
            break
    if kwota is None:
        for k in ("amount_cents", "amountInCents", "grosze", "cents"):
            if k in plaskie and _liczba(plaskie[k]) is not None:
                kwota = _liczba(plaskie[k]) / 100
                break
    if kwota is None:
        return None
    nick = next((str(plaskie[k]) for k in ("nickname", "nick", "name", "username", "donor", "from", "author", "user") if plaskie.get(k)), "Anonim")
    wiad = next((str(plaskie[k]) for k in ("message", "wiadomosc", "text", "comment", "msg") if plaskie.get(k)), "")
    waluta = str(plaskie.get("currency") or plaskie.get("waluta") or "zł").replace("PLN", "zł")
    did = next((str(plaskie[k]) for k in ("discord_id", "discordId", "discord") if plaskie.get(k)), "")
    return {"nick": nick[:60], "kwota": round(kwota, 2), "waluta": waluta[:5], "wiadomosc": wiad[:400], "discord_id": did if did.isdigit() else ""}


def _kwota_txt(w: dict) -> str:
    return f"{w['kwota']:.2f}".rstrip("0").rstrip(".").replace(".", ",") + f" {w['waluta']}"


def _guild(bot) -> nextcord.Guild | None:
    d = ust(bot)
    return bot.client.get_guild(int(d.get("gid") or 0)) or next(iter(bot.client.guilds), None)


def _znajdz(g: nextcord.Guild, w: dict) -> nextcord.Member | None:
    if w.get("discord_id"):
        m = g.get_member(int(w["discord_id"]))
        if m:
            return m
    n = re.sub(r"^@", "", w["nick"]).lower()
    return next((m for m in g.members if not m.bot and n in (m.name.lower(), m.display_name.lower(), (m.global_name or "").lower())), None)


async def obsluz(bot, w: dict, test: bool = False) -> None:
    d = ust(bot)
    g = _guild(bot)
    w["t"] = dt_util.now().isoformat(timespec="seconds")
    w["test"] = test
    d["historia"].insert(0, w)
    del d["historia"][200:]
    bot.hass.bus.async_fire("discord_dom_donate", {"nick": w["nick"], "kwota": w["kwota"], "waluta": w["waluta"], "wiadomosc": w["wiadomosc"], "test": test})
    if not test:
        klucz = w["nick"].lower()
        d["suma"][klucz] = {"nick": w["nick"], "kwota": round(d["suma"].get(klucz, {}).get("kwota", 0) + w["kwota"], 2)}
    m = _znajdz(g, w) if g else None
    tekst_kw = _kwota_txt(w)
    podstaw = lambda t: (t.replace("{nick}", m.mention if m else w["nick"]).replace("{kwota}", tekst_kw)
                         .replace("{wiadomosc}", f"\n> {w['wiadomosc']}" if w["wiadomosc"] else ""))
    if g and d["oglos"]["wl"] and d["oglos"].get("kanal"):
        ch = g.get_channel(int(d["oglos"]["kanal"]))
        if isinstance(ch, nextcord.TextChannel):
            e = nextcord.Embed(title="💖 Nowe wsparcie!" + (" (test)" if test else ""), description=podstaw(d["oglos"]["tekst"])[:4000], color=0xFF4D9D)
            if m:
                e.set_thumbnail(url=m.display_avatar.url)
            try:
                await ch.send(embed=e, allowed_mentions=nextcord.AllowedMentions(users=True, everyone=False, roles=False))
            except nextcord.HTTPException as err:
                _LOGGER.warning("Donaty – ogłoszenie: %s", err)
    if g and m and d["ranga"]["wl"] and d["ranga"].get("rola") and not test:
        r = g.get_role(int(d["ranga"]["rola"]))
        if r and r < g.me.top_role:
            try:
                await m.add_roles(r, reason=f"Donate {tekst_kw}")
                do = dt_util.now() + timedelta(days=int(d["ranga"].get("dni") or 30))
                stare = d["nadane"].get(str(m.id))
                if stare and dt_util.parse_datetime(stare) and dt_util.parse_datetime(stare) > dt_util.now():
                    do = dt_util.parse_datetime(stare) + timedelta(days=int(d["ranga"].get("dni") or 30))  # przedłużenie
                d["nadane"][str(m.id)] = do.isoformat(timespec="minutes")
            except nextcord.HTTPException as err:
                _LOGGER.warning("Donaty – ranga: %s", err)
    if m and d["pv"]["wl"]:
        try:
            await m.send(podstaw(d["pv"]["tekst"]).replace(m.mention, m.display_name))
        except nextcord.HTTPException:
            pass
    await bot.zapisz()
    if d["ranking"]["wl"]:
        await odswiez_ranking(bot)


def ranking(d: dict) -> list[dict]:
    return sorted(d["suma"].values(), key=lambda x: -x["kwota"])


async def cel_z_api(bot) -> dict | None:
    d = ust(bot)
    if not d.get("klucz"):
        return None
    h, q = _naglowki(d)
    try:
        async with async_get_clientsession(bot.hass).get(d["url"].rstrip("/") + "/api/goal", headers=h, params=q, timeout=10) as r:
            if r.status != 200:
                return None
            j = await r.json(content_type=None)
    except (aiohttp.ClientError, ValueError, asyncio.TimeoutError):
        return None
    if not isinstance(j, dict):
        return None
    zebrano = next((_liczba(j[k]) for k in ("current", "collected", "zebrano", "amount", "raised", "value") if k in j), None)
    cel = next((_liczba(j[k]) for k in ("target", "goal", "cel", "max", "total") if k in j), None)
    nazwa = next((str(j[k]) for k in ("title", "name", "nazwa", "description") if j.get(k)), None)
    return {"zebrano": zebrano, "cel": cel, "nazwa": nazwa}


def embed_rankingu(bot, api_cel: dict | None) -> nextcord.Embed:
    d = ust(bot)
    rk = ranking(d)
    suma = round(sum(x["kwota"] for x in rk), 2)
    zebrano = (api_cel or {}).get("zebrano") if (api_cel or {}).get("zebrano") is not None else suma
    cel = (api_cel or {}).get("cel") or float(d["ranking"].get("cel_kwota") or 0)
    nazwa = (api_cel or {}).get("nazwa") or d["ranking"].get("cel_nazwa") or "Cel"
    e = nextcord.Embed(title="💖 Wspierający serwer", color=0xFF4D9D)
    if cel:
        proc = max(0, min(100, round(100 * zebrano / cel)))
        pasek = "█" * (proc // 5) + "░" * (20 - proc // 5)
        e.add_field(name=f"🎯 {nazwa}", value=f"`{pasek}` **{proc}%**\n{zebrano:.2f} / {cel:.2f} zł".replace(".", ","), inline=False)
    medale = ["🥇", "🥈", "🥉"]
    e.add_field(name="🏆 Ranking", value="\n".join(f"{medale[i] if i < 3 else f'{i + 1}.'} **{x['nick']}** – {x['kwota']:.2f} zł".replace(".", ",")
                                                for i, x in enumerate(rk[:10])) or "Jeszcze nikt – bądź pierwszy! 💖", inline=False)
    e.set_footer(text="Dziękujemy za każde wsparcie 🙏")
    e.timestamp = dt_util.utcnow()
    return e


async def odswiez_ranking(bot) -> None:
    d = ust(bot)
    g = _guild(bot)
    if not g or not d["ranking"].get("kanal"):
        return
    ch = g.get_channel(int(d["ranking"]["kanal"]))
    if not isinstance(ch, nextcord.TextChannel):
        return
    e = embed_rankingu(bot, await cel_z_api(bot))
    try:
        if d["ranking"].get("msg"):
            try:
                await (await ch.fetch_message(int(d["ranking"]["msg"]))).edit(embed=e)
                return
            except nextcord.NotFound:
                pass
        d["ranking"]["msg"] = (await ch.send(embed=e)).id
        await bot.zapisz()
    except nextcord.HTTPException as err:
        _LOGGER.warning("Donaty – ranking: %s", err)


async def wygas_rangi(bot) -> None:
    d = ust(bot)
    g = _guild(bot)
    if not g or not d["ranga"].get("rola"):
        return
    r = g.get_role(int(d["ranga"]["rola"]))
    for uid, do in list(d["nadane"].items()):
        if dt_util.parse_datetime(do) and dt_util.parse_datetime(do) <= dt_util.now():
            m = g.get_member(int(uid))
            if m and r and r in m.roles:
                try:
                    await m.remove_roles(r, reason="Koniec rangi Supporter")
                except nextcord.HTTPException:
                    continue
            d["nadane"].pop(uid, None)
    await bot.zapisz()


async def petla(bot) -> None:
    """Słucha /events (Server-Sent Events) i obsługuje każdą wpłatę. Łączy się ponownie po zerwaniu."""
    przerwa = 5
    while True:
        d = ust(bot)
        if not d.get("klucz") or not d.get("tryb"):
            d["stan"] = "czekam na klucz API"
            await asyncio.sleep(30)
            continue
        h, q = _naglowki(d)
        try:
            async with async_get_clientsession(bot.hass).get(d["url"].rstrip("/") + "/events", headers={**h, "Accept": "text/event-stream"},
                                                            params=q, timeout=aiohttp.ClientTimeout(total=None, sock_read=600)) as r:
                if r.status != 200:
                    d["stan"] = f"API odpowiedziało {r.status}"
                    await asyncio.sleep(60)
                    continue
                d["stan"] = "połączono ✅"
                przerwa = 5
                bufor = []
                async for linia in r.content:
                    t = linia.decode("utf-8", "replace").rstrip("\r\n")
                    if t.startswith("data:"):
                        bufor.append(t[5:].strip())
                    elif t == "" and bufor:
                        surowe = "\n".join(bufor)
                        bufor = []
                        d["surowe"].insert(0, {"t": dt_util.now().isoformat(timespec="seconds"), "dane": surowe[:800]})
                        del d["surowe"][10:]
                        try:
                            w = rozbierz(json.loads(surowe))
                        except ValueError:
                            w = None
                        if w:
                            try:
                                await obsluz(bot, w)
                            except Exception:  # noqa: BLE001
                                _LOGGER.exception("Donaty – obsługa wpłaty")
                        else:
                            bot.store.async_delay_save(lambda: bot.dane, 10)
        except asyncio.CancelledError:
            raise
        except Exception as err:  # noqa: BLE001
            d["stan"] = f"rozłączono ({type(err).__name__}) – ponawiam"
            _LOGGER.debug("Donaty – SSE: %s", err)
        await asyncio.sleep(przerwa)
        przerwa = min(przerwa * 2, 300)


def rejestruj(c: nextcord.Client, bot) -> None:
    @c.slash_command(name="donate", description="Wesprzyj serwer 💖 – link do wpłat i cel", contexts=[nextcord.InteractionContextType.guild])
    async def donate_cmd(inter: nextcord.Interaction):
        d = ust(bot)
        await inter.response.defer()
        e = embed_rankingu(bot, await cel_z_api(bot))
        e.title = "💖 Wesprzyj serwer"
        e.description = ("Każda wpłata pomaga utrzymać serwer, bota i stronę. Wspierający dostają rangę **💖 Supporter** "
                         "(wpisz przy wpłacie swój nick z Discorda) 🙏")
        v = nextcord.ui.View()
        if (d.get("link_wplat") or "").startswith("https://"):
            v.add_item(nextcord.ui.Button(label="Wpłać donate", url=d["link_wplat"], emoji="💸"))
        await inter.followup.send(embed=e, view=v)

    @c.slash_command(name="wspierajacy", description="Ranking wspierających serwer 🏆", contexts=[nextcord.InteractionContextType.guild])
    async def wsp_cmd(inter: nextcord.Interaction):
        await inter.response.defer()
        await inter.followup.send(embed=embed_rankingu(bot, await cel_z_api(bot)))
