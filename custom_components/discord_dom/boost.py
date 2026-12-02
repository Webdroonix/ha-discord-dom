"""Boosty serwera: podziękowanie na wybranym kanale (karta-obrazek z awatarem) + opcjonalnie PV.

Wykrywanie: systemowa wiadomość Discorda o boostcie (każdy boost, także kolejny) albo – gdy wiadomości systemowe są
wyłączone – zmiana „premium_since” u osoby. Ten sam boost nie jest ogłaszany dwa razy.
"""
from __future__ import annotations

import io
import logging
import time

import nextcord

_LOGGER = logging.getLogger(__name__)
OSTATNIE: dict[tuple[int, int], float] = {}
TYPY = {nextcord.MessageType.premium_guild_subscription: 0, nextcord.MessageType.premium_guild_tier_1: 1,
        nextcord.MessageType.premium_guild_tier_2: 2, nextcord.MessageType.premium_guild_tier_3: 3}
DOMYSLNY = "💎 {osoba} właśnie zboostował(a) **{serwer}**! Ogromne dzięki – jesteś legendą! 🚀"
DOMYSLNY_PV = "💎 Dziękuję za boosta na **{serwer}**, {nick}! Dzięki Tobie serwer ma lepszą jakość, emotki i bajery. 💜"


def _odm(n: int) -> str:
    if n == 1:
        return "boost"
    return "boosty" if n % 10 in (2, 3, 4) and n % 100 not in (12, 13, 14) else "boostów"


def ust(bot, gid: int) -> dict:
    u = bot.serwer(gid).setdefault("boost", {})
    u.setdefault("wl", True)
    u.setdefault("kanal", None)
    u.setdefault("tekst", "")
    u.setdefault("pv", True)
    return u


async def oglos(bot, m: nextcord.Member, poziom: int = 0, test: bool = False) -> bool:
    g = m.guild
    u = ust(bot, g.id)
    if not u["wl"] and not test:
        return False
    klucz = (g.id, m.id)
    if not test and time.time() - OSTATNIE.get(klucz, 0) < 90:
        return False
    OSTATNIE[klucz] = time.time()
    ch = g.get_channel(int(u.get("kanal") or 0)) or g.system_channel
    ile = g.premium_subscription_count or 0
    tier = g.premium_tier
    if isinstance(ch, nextcord.TextChannel) and ch.permissions_for(g.me).send_messages:
        from . import karta as KR

        tekst = (u.get("tekst") or DOMYSLNY).replace("{osoba}", m.mention).replace("{serwer}", g.name).replace("{nick}", m.display_name)
        opis = tekst[:1800] + f"\n\n🚀 Boostów: **{ile}** · poziom serwera: **{tier}**"
        if poziom:
            opis += f"\n🎉 **Serwer wskoczył na poziom {poziom}!**"
        e = nextcord.Embed(title="💎 Nowy boost!" + (" (test)" if test else ""), description=opis, color=0xF47FFF)
        e.set_footer(text=f"{g.name} · dziękujemy 💜", icon_url=g.icon.url if g.icon else None)
        plik = None
        try:
            av = await m.display_avatar.with_size(256).with_format("png").read()
        except (nextcord.HTTPException, ValueError):
            av = None
        try:
            png = await bot.hass.async_add_executor_job(
                lambda: KR.rysuj(av, m.display_name, g.name, ile, False, naglowek="DZIĘKUJEMY ZA BOOSTA 💎".replace(" 💎", ""),
                                 pigulka=f"{ile} {_odm(ile)} · poziom {tier}", boost=True))
            plik = nextcord.File(io.BytesIO(png), filename="boost.png")
            e.set_image(url="attachment://boost.png")
        except Exception:  # noqa: BLE001
            _LOGGER.exception("Karta boosta")
        await ch.send(content=m.mention, embed=e, **({"file": plik} if plik else {}),
                      allowed_mentions=nextcord.AllowedMentions(users=True, everyone=False, roles=False))
    bot.hass.bus.async_fire("discord_dom_boost", {"nick": m.display_name, "ile": ile, "poziom": tier, "test": test})
    if u.get("pv") and not test:
        try:
            await m.send(DOMYSLNY_PV.replace("{serwer}", g.name).replace("{nick}", m.display_name))
        except nextcord.HTTPException:
            pass
    return True


def rejestruj(c: nextcord.Client, bot) -> None:
    async def _msg(msg: nextcord.Message) -> None:
        if msg.guild and msg.type in TYPY and isinstance(msg.author, nextcord.Member):
            try:
                await oglos(bot, msg.author, TYPY[msg.type])
            except nextcord.HTTPException as err:
                _LOGGER.warning("Boost: %s", err)

    async def _upd(przed: nextcord.Member, po: nextcord.Member) -> None:
        if po.premium_since and (not przed.premium_since or po.premium_since != przed.premium_since):
            try:
                await oglos(bot, po)
            except nextcord.HTTPException as err:
                _LOGGER.warning("Boost: %s", err)

    c.add_listener(_msg, "on_message")
    c.add_listener(_upd, "on_member_update")
