"""Prywatne wiadomości od bota: /dm do jednej osoby i /dm_wszyscy do całego serwera (albo jednej rangi)."""
from __future__ import annotations

import asyncio
import logging

import nextcord

_LOGGER = logging.getLogger(__name__)
KOLOR = 0x5865F2
TYLKO_SERWER = [nextcord.InteractionContextType.guild]


def _embed(g: nextcord.Guild, autor: nextcord.Member, tytul: str, tresc: str) -> nextcord.Embed:
    e = nextcord.Embed(title=tytul or "✉️ Wiadomość", description=tresc[:4000], color=KOLOR)
    e.set_author(name=f"{autor.display_name} · {g.name}", icon_url=autor.display_avatar.url)
    if g.icon:
        e.set_thumbnail(url=g.icon.url)
    e.set_footer(text=f"Wiadomość z serwera {g.name} – wysłana przez bota")
    return e


async def _wyslij(m: nextcord.Member, e: nextcord.Embed) -> bool:
    try:
        await m.send(embed=e)
        return True
    except (nextcord.Forbidden, nextcord.HTTPException):
        return False


def rejestruj(c: nextcord.Client, bot) -> None:
    from .serwer import _moze

    @c.slash_command(name="dm", description="Wyślij komuś z serwera prywatną wiadomość przez bota ✉️", contexts=TYLKO_SERWER)
    async def dm_cmd(
        inter: nextcord.Interaction,
        osoba: nextcord.Member = nextcord.SlashOption(description="Do kogo?"),
        tresc: str = nextcord.SlashOption(description="Treść wiadomości", max_length=2000),
        tytul: str = nextcord.SlashOption(description="Tytuł (opcjonalnie)", required=False, default="", max_length=100),
    ):
        if osoba.bot:
            return await inter.response.send_message("🤖 Botom nie wysyłam wiadomości.", ephemeral=True)
        ok = await _wyslij(osoba, _embed(inter.guild, inter.user, tytul, tresc))
        if ok:
            await inter.response.send_message(f"✅ Wysłane do {osoba.mention} (prywatnie).", ephemeral=True)
        else:
            await inter.response.send_message(
                f"⚠️ Nie mogę napisać do {osoba.mention} – ma wyłączone wiadomości prywatne od osób z serwera.", ephemeral=True)

    @c.slash_command(name="dm_wszyscy", description="Prywatna wiadomość do wszystkich na serwerze (domownicy/admin)", contexts=TYLKO_SERWER)
    async def dm_wszyscy_cmd(
        inter: nextcord.Interaction,
        tresc: str = nextcord.SlashOption(description="Treść wiadomości", max_length=2000),
        tytul: str = nextcord.SlashOption(description="Tytuł (opcjonalnie)", required=False, default="", max_length=100),
        ranga: nextcord.Role = nextcord.SlashOption(description="Tylko do osób z tą rangą (puste = wszyscy)", required=False, default=None),
    ):
        if not _moze(bot, inter):
            return await inter.response.send_message("🔒 Tylko domownicy albo administrator serwera.", ephemeral=True)
        await inter.response.defer(ephemeral=True)
        g = inter.guild
        if bot.czlonkowie:
            try:
                ludzie = [m async for m in g.fetch_members(limit=None) if not m.bot]
            except nextcord.HTTPException:
                ludzie = [m for m in g.members if not m.bot]
        else:
            ludzie = await bot.kandydaci(g)
        if ranga:
            ludzie = [m for m in ludzie if ranga in m.roles]
        ludzie = [m for m in ludzie if m.id != inter.user.id] or ludzie
        if not ludzie:
            return await inter.followup.send("🤷 Nie znalazłem nikogo do wysłania.", ephemeral=True)
        e = _embed(g, inter.user, tytul, tresc)
        ok, nie = 0, []
        for m in ludzie:
            if await _wyslij(m, e):
                ok += 1
            else:
                nie.append(m.display_name)
            await asyncio.sleep(1.2)  # żeby Discord nie uznał bota za spam
        txt = f"✅ Wysłane prywatnie do **{ok}** os." + (f" (ranga {ranga.mention})" if ranga else "")
        if nie:
            txt += f"\n⚠️ Nie doszło do {len(nie)} os. (zablokowane wiadomości prywatne): " + ", ".join(nie)[:1500]
        if not bot.czlonkowie:
            txt += "\nℹ️ Bez intencji „Server Members” widzę tylko osoby, które pisały w ostatnim miesiącu."
        await inter.followup.send(txt, ephemeral=True)
