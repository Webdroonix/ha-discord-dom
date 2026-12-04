"""Godzina 21:37 – codziennie o 21:37 link na wybrany kanał, a jeśli ktoś siedzi na głosowym, Grażyna to zagra.

Ustawienia per serwer (panel → Ustawienia bota): bot.serwer(gid)["g2137"] = {wl, link, kanal, glos}.
"""
from __future__ import annotations

import logging

import nextcord

_LOGGER = logging.getLogger(__name__)

LINK = "https://www.youtube.com/watch?v=WQsaVznexqw"
TYTUL = "🕯️ Godzina 21:37"


def ust(bot, gid: int) -> dict:
    u = bot.serwer(gid).setdefault("g2137", {})
    u.setdefault("wl", True)
    u.setdefault("link", LINK)
    u.setdefault("kanal", None)
    u.setdefault("glos", True)
    return u


def _kanal_tekst(bot, g: nextcord.Guild, u: dict):
    for kid in (u.get("kanal"), bot.kanal):
        ch = g.get_channel(int(kid)) if kid else None
        if isinstance(ch, nextcord.TextChannel):
            return ch
    return None


async def _zagraj(bot, g: nextcord.Guild, link: str, tekst) -> str | None:
    from . import muzyka as MZ

    glosowe = [(len([m for m in ch.members if not m.bot]), ch) for ch in g.voice_channels]
    glosowe = [x for x in glosowe if x[0] > 0]
    if not glosowe:
        return None
    ch = max(glosowe, key=lambda x: x[0])[1]
    o = MZ.odtwarzacz(bot, g)
    await o.polacz(o.vc.channel if o.vc and o.vc.is_connected() else ch)
    if tekst and not o.kanal_tekst:
        o.kanal_tekst = tekst
    o.kolejka.insert(0, MZ.Utwor(link, "Godzina 21:37", "Grażyna", None, link))
    if o.vc.is_playing() or o.vc.is_paused():
        if o.teraz:
            o.kolejka.insert(1, o.teraz)  # przerwany utwór wraca zaraz po 21:37
        o.pomin = True
        o.vc.stop()
    elif not o.teraz:
        await o.graj_nastepny()
    return o.vc.channel.name if o.vc and o.vc.channel else ch.name


async def wybij_serwer(bot, g: nextcord.Guild, wymus: bool = False) -> dict:
    u = ust(bot, g.id)
    if not u["wl"] and not wymus:
        return {"pominiete": True}
    link = u.get("link") or LINK
    tekst = _kanal_tekst(bot, g, u)
    wynik: dict = {"kanal": tekst.name if tekst else None, "glos": None}
    if tekst:
        await tekst.send(f"{TYTUL}\n{link}")  # zwykły tekst → podgląd YouTube
    if u["glos"]:
        try:
            wynik["glos"] = await _zagraj(bot, g, link, tekst)
        except Exception:  # noqa: BLE001
            _LOGGER.warning("21:37 – nie mogę zagrać na %s", g.name, exc_info=True)
    return wynik


async def wybij(bot) -> None:
    if not bot.client.is_ready():
        return
    for g in bot.client.guilds:
        try:
            await wybij_serwer(bot, g)
        except Exception:  # noqa: BLE001
            _LOGGER.warning("21:37 – serwer %s", g.name, exc_info=True)
