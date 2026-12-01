"""Świąteczne przebranie całego serwera: istniejące kategorie, kanały i rangi dostają świąteczne nazwy.

Oryginalne nazwy są zapamiętane w dane["serwery"][gid]["przebranie"] = {"k": {id: nazwa}, "r": {id: nazwa}},
więc /przebranie wylacz (albo /usun_swieta) przywraca wszystko co do znaku.
"""
from __future__ import annotations

import asyncio
import logging
import re

import nextcord

_LOGGER = logging.getLogger(__name__)
SEP = "┃"

# (słowa w nazwie, świąteczne emoji, nowa nazwa albo None = zostaw nazwę)
SLOWNIK: list[tuple[tuple[str, ...], str, str | None]] = [
    (("ogólny", "ogolny", "general", "główny", "glowny", "chat", "czat", "rozmow", "pogadu"), "☕", None),
    (("ogłosz", "oglosz", "announce", "news", "nowości", "nowosci", "info"), "🔔", None),
    (("zasad", "regul", "rules", "regulamin"), "📜", None),
    (("witaj", "powitan", "welcome", "przywit", "start"), "🎅", None),
    (("muzyk", "music", "piosen", "radio", "kolęd", "koled"), "🎶", None),
    (("gry", "gra", "game", "gaming", "minecraft", "fortnite", "roblox"), "🎮", None),
    (("mem", "śmiesz", "smiesz", "humor", "żart", "zart", "funny"), "😂", None),
    (("zdjęc", "zdjec", "foto", "photo", "media", "obraz", "art", "rysun"), "📸", None),
    (("bot", "komend", "command", "spam"), "🤖", None),
    (("pomoc", "help", "support", "pytan"), "🧦", None),
    (("propoz", "sugest", "pomysł", "pomysl", "idea"), "💡", None),
    (("admin", "mod", "zarząd", "zarzad", "staff", "ekipa"), "⭐", None),
    (("log",), "📒", None),
    (("szkoł", "szkol", "lekcj", "nauk", "school"), "📚", None),
    (("jedzen", "food", "kuchn", "przepis"), "🍪", None),
    (("film", "serial", "movie", "netflix", "kino"), "🎬", None),
    (("głos", "glos", "voice", "lobby", "pogad", "kanał", "kanal", "pokój", "pokoj", "room"), "🔊", None),
    (("afk",), "😴", None),
]
LOSOWE = ["🎄", "❄️", "🎁", "⛄", "🦌", "🍪", "🕯️", "🔔", "🧣", "🌟", "🎀", "🧤"]
KAT_EMOJI = ["🎄", "❄️", "🎁", "⛄", "🌟", "🦌"]
RANGI_EMOJI = ["🎅", "🧝", "⭐", "🦌", "☃️", "🎁", "❄️", "🍪", "🔔", "🎀"]
# na początku nazwy: emoji, symbole i separatory typu ┃ | ・ - _ •
_PREFIX = re.compile(r"^[^\w]+", re.UNICODE)


def _rdzen(nazwa: str) -> str:
    r = _PREFIX.sub("", nazwa).strip()
    return r or nazwa


def _emoji(nazwa: str, i: int) -> str:
    n = nazwa.lower()
    for slowa, e, _ in SLOWNIK:
        if any(s in n for s in slowa):
            return e
    return LOSOWE[i % len(LOSOWE)]


def _nowa_nazwa(ch, i: int) -> str:
    rdzen = _rdzen(ch.name)
    if isinstance(ch, nextcord.CategoryChannel):
        e = KAT_EMOJI[i % len(KAT_EMOJI)]
        return f"{e} {rdzen.upper()} {e}"[:100]
    if isinstance(ch, nextcord.TextChannel) or isinstance(ch, nextcord.ForumChannel):
        return f"{_emoji(rdzen, i)}{SEP}{rdzen}"[:100]
    return f"{_emoji(rdzen, i)} {rdzen}"[:100]


async def wlacz(bot, g: nextcord.Guild, rangi: bool = True) -> list[str]:
    from .serwer import KATEGORIA

    dane = bot.serwer(g.id)
    zap = dane.setdefault("przebranie", {"k": {}, "r": {}})
    zap.setdefault("k", {})
    zap.setdefault("r", {})
    pomin = {int(dane.get("kategoria") or 0), int(dane.get("licznik") or 0)}
    log, bledy = [], 0
    kanaly = sorted(g.channels, key=lambda c: (not isinstance(c, nextcord.CategoryChannel), c.position))
    for i, ch in enumerate(kanaly):
        if ch.id in pomin or str(ch.id) in zap["k"] or getattr(ch, "category_id", None) in pomin or ch.name == KATEGORIA:
            continue
        if isinstance(ch, nextcord.Thread):
            continue
        nowa = _nowa_nazwa(ch, i)
        if nowa == ch.name:
            continue
        try:
            stara = ch.name
            await ch.edit(name=nowa, reason="Świąteczne przebranie serwera")
            zap["k"][str(ch.id)] = stara
            log.append(f"✏️ {stara} → {nowa}")
            await bot.zapisz()
            await asyncio.sleep(0.4)
        except nextcord.HTTPException as err:
            bledy += 1
            _LOGGER.debug("Nie zmieniono nazwy %s: %s", ch.name, err)
    if rangi:
        from .serwer import ROLE

        swiateczne = {n for n, _ in ROLE}
        for i, r in enumerate(sorted(g.roles, key=lambda r: -r.position)):
            if r.is_default() or r.managed or r >= g.me.top_role or r.name in swiateczne or str(r.id) in zap["r"]:
                continue
            nowa = f"{RANGI_EMOJI[i % len(RANGI_EMOJI)]} {_rdzen(r.name)}"[:100]
            try:
                stara = r.name
                await r.edit(name=nowa, reason="Świąteczne przebranie serwera")
                zap["r"][str(r.id)] = stara
                log.append(f"🏷️ {stara} → {nowa}")
                await bot.zapisz()
                await asyncio.sleep(0.4)
            except nextcord.HTTPException:
                bledy += 1
    if bledy:
        log.append(f"⚠️ {bledy} rzeczy nie dało się zmienić (brak uprawnień – kanał prywatny albo ranga wyżej niż moja)")
    return log


async def wylacz(bot, g: nextcord.Guild) -> list[str]:
    dane = bot.serwer(g.id)
    zap = dane.get("przebranie") or {}
    log = []
    for cid, stara in list((zap.get("k") or {}).items()):
        ch = g.get_channel(int(cid))
        try:
            if ch:
                await ch.edit(name=stara, reason="Koniec świąt – przywrócona nazwa")
                log.append(f"↩️ {stara}")
                await asyncio.sleep(0.4)
            zap["k"].pop(cid, None)
        except nextcord.HTTPException:
            log.append(f"⚠️ nie udało się przywrócić: {stara}")
    for rid, stara in list((zap.get("r") or {}).items()):
        r = g.get_role(int(rid))
        try:
            if r:
                await r.edit(name=stara, reason="Koniec świąt – przywrócona nazwa")
                log.append(f"↩️ {stara}")
                await asyncio.sleep(0.4)
            zap["r"].pop(rid, None)
        except nextcord.HTTPException:
            log.append(f"⚠️ nie udało się przywrócić: {stara}")
    if not zap.get("k") and not zap.get("r"):
        dane.pop("przebranie", None)
    await bot.zapisz()
    return log


def rejestruj(c: nextcord.Client, bot) -> None:
    from .serwer import _moze

    @c.slash_command(name="przebranie", description="Zmień nazwy WSZYSTKICH kanałów i rang na świąteczne – albo przywróć (domownicy/admin)",
                     contexts=[nextcord.InteractionContextType.guild])
    async def przebranie_cmd(
        inter: nextcord.Interaction,
        tryb: str = nextcord.SlashOption(description="Co zrobić?", choices={"🎄 Włącz świąteczne nazwy": "wlacz", "↩️ Przywróć stare nazwy": "wylacz"}),
        rangi: bool = nextcord.SlashOption(description="Rangi też? (domyślnie tak)", required=False, default=True),
    ):
        if not _moze(bot, inter):
            return await inter.response.send_message("🔒 Tylko domownicy albo administrator serwera.", ephemeral=True)
        await inter.response.defer(ephemeral=True)
        log = await (wlacz(bot, inter.guild, rangi) if tryb == "wlacz" else wylacz(bot, inter.guild))
        naglowek = "🎄 Serwer przebrany na święta!" if tryb == "wlacz" else "↩️ Przywrócone stare nazwy."
        if not log:
            naglowek += " (nie było nic do zmiany)"
        stopka = "\nStare nazwy zapamiętane – `/przebranie` → „Przywróć” albo `/usun_swieta` po świętach." if tryb == "wlacz" else ""
        tekst = naglowek + "\n" + "\n".join(log)
        if len(tekst) > 1800:
            tekst = tekst[:1800] + f"\n… i więcej ({len(log)} zmian)"
        await inter.followup.send(tekst + stopka, ephemeral=True)
