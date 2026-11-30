"""Licznik do świątecznych wydarzeń: /odliczanie i kanał-licznik, który sam zmienia nazwę."""
from __future__ import annotations

from datetime import datetime, timedelta
import logging

import nextcord

from homeassistant.util import dt as dt_util

from .const import STRONA

_LOGGER = logging.getLogger(__name__)
ZLOTY = 0xF4B400
KANAL_PREFIX = "⏳"


def _wydarzenia_wbudowane(teraz: datetime) -> list[tuple[datetime, datetime, str, str]]:
    """(start, koniec, nazwa, opis) – świąteczne wydarzenia z serwer.WYDARZENIA na najbliższy sezon."""
    from .serwer import WYDARZENIA

    out = []
    for nazwa, m, d, h, ile, _glos, _miejsce, opis in WYDARZENIA:
        for rok in (teraz.year - 1, teraz.year, teraz.year + 1):
            start = datetime(rok, m, d, h, 0, tzinfo=teraz.tzinfo)
            koniec = start + timedelta(hours=ile)
            if koniec > teraz:
                out.append((start, koniec, nazwa, opis))
                break
    return sorted(out)


def _wydarzenia(g: nextcord.Guild | None, teraz: datetime) -> list[dict]:
    """Wydarzenia serwera (jeśli są) + wbudowane, bez duplikatów nazw, posortowane."""
    lista, nazwy = [], set()
    if g is not None:
        for ev in g.scheduled_events:
            start = ev.start_time
            koniec = ev.end_time or start + timedelta(hours=2)
            if koniec <= teraz:
                continue
            lista.append({"start": start, "koniec": koniec, "nazwa": ev.name, "opis": ev.description or "",
                          "url": f"https://discord.com/events/{g.id}/{ev.id}", "chetni": ev.user_count})
            nazwy.add(ev.name)
    for start, koniec, nazwa, opis in _wydarzenia_wbudowane(teraz):
        if nazwa not in nazwy:
            lista.append({"start": start, "koniec": koniec, "nazwa": nazwa, "opis": opis, "url": None, "chetni": None})
    return sorted(lista, key=lambda e: e["start"])


def _ile(s: int) -> str:
    d, h, m = s // 86400, s % 86400 // 3600, s % 3600 // 60
    if d:
        return f"{d} {'dzień' if d == 1 else 'dni'} {h} h {m} min"
    if h:
        return f"{h} h {m} min"
    return f"{max(m, 1)} min"


def _pasek(teraz: datetime, cel: datetime, od: datetime) -> str:
    """Pasek postępu od `od` do `cel` (np. od 1 grudnia do Wigilii)."""
    calosc = (cel - od).total_seconds()
    f = 1.0 if calosc <= 0 else min(1.0, max(0.0, (teraz - od).total_seconds() / calosc))
    n = round(f * 14)
    return "🟩" * n + "⬜" * (14 - n) + f" {round(f * 100)}%"


def embed_odliczania(g: nextcord.Guild | None) -> nextcord.Embed:
    teraz = dt_util.now()
    evs = _wydarzenia(g, teraz)
    e = nextcord.Embed(title="⏳ Odliczanie do świąt", color=ZLOTY)
    if not evs:
        e.description = "Brak nadchodzących wydarzeń."
        return e
    gl = next((x for x in evs if "Wigilia" in x["nazwa"] and x["start"] > teraz), None) or evs[0]
    ts = int(gl["start"].timestamp())
    if gl["start"] <= teraz:
        opis = f"## {gl['nazwa']} – trwa teraz! 🎉\n{gl['opis']}"
    else:
        s = int((gl["start"] - teraz).total_seconds())
        opis = (f"## {gl['nazwa']}\n**{_ile(s)}** · start <t:{ts}:R>\n📅 <t:{ts}:F>\n\n{gl['opis']}")
        od = gl["start"].replace(month=12, day=1, hour=0) if gl["start"].month == 12 else gl["start"] - timedelta(days=24)
        if teraz >= od:
            opis += f"\n\n{_pasek(teraz, gl['start'], od)}"
    if gl["url"]:
        opis += f"\n[➡️ Kliknij „Interesuje mnie”]({gl['url']})" + (f" · zapisanych: **{gl['chetni']}**" if gl["chetni"] else "")
    e.description = opis
    reszta = [x for x in evs if x is not gl and x["start"] <= gl["start"] + timedelta(days=45)][:6]
    if reszta:
        e.add_field(name="📆 Kolejne wydarzenia", value="\n".join(
            (f"[{x['nazwa']}]({x['url']})" if x["url"] else x["nazwa"]) +
            (" – **trwa!**" if x["start"] <= teraz else f" – <t:{int(x['start'].timestamp())}:R>") for x in reszta), inline=False)
    e.set_footer(text="Czas liczy się na żywo w Twoim Discordzie · " + STRONA)
    return e


def nazwa_kanalu(teraz: datetime | None = None) -> str:
    """Nazwa kanału-licznika, np. „⏳ Wigilia za 24 dni”. Zmienia się najwyżej raz na godzinę."""
    teraz = teraz or dt_util.now()
    evs = _wydarzenia(None, teraz)
    trwa = next((x for x in evs if x["start"] <= teraz), None)
    if trwa:
        return f"{trwa['nazwa']} – trwa! 🎉"[:100]
    gl = next((x for x in evs if "Wigilia" in x["nazwa"]), None)
    if gl is None or (gl["start"] - teraz).days > 40:
        gl = evs[0]
    nazwa = gl["nazwa"].split(" ", 1)[-1]
    dni = (gl["start"].date() - teraz.date()).days
    if dni >= 2:
        ile = f"za {dni} dni"
    elif dni == 1:
        ile = "– jutro!"
    else:
        ile = f"za {max(1, -(-int((gl['start'] - teraz).total_seconds()) // 3600))} h"
    return f"{KANAL_PREFIX} {nazwa} {ile}"[:100]


async def aktualizuj_kanaly(bot) -> None:
    """Co godzinę: zmień nazwy kanałów-liczników (tylko gdy tekst się zmienił)."""
    if not bot.client.is_ready():
        return
    nowa = nazwa_kanalu()
    for gid, dane in list(bot.dane["serwery"].items()):
        kid = dane.get("licznik")
        if not kid:
            continue
        ch = bot.client.get_channel(int(kid))
        if ch is None:
            continue
        if ch.name != nowa:
            try:
                await ch.edit(name=nowa, reason="Licznik do świąt")
            except nextcord.HTTPException:
                _LOGGER.debug("Nie mogę zmienić nazwy licznika na %s", gid, exc_info=True)


async def utworz_kanal(bot, g: nextcord.Guild) -> nextcord.VoiceChannel:
    """Zablokowany kanał głosowy na górze kategorii świątecznej – sama nazwa jest licznikiem."""
    from .serwer import KATEGORIA

    dane = bot.serwer(g.id)
    ch = g.get_channel(int(dane["licznik"])) if dane.get("licznik") else None
    if ch is None:
        kat = g.get_channel(dane.get("kategoria") or 0) or nextcord.utils.get(g.categories, name=KATEGORIA)
        ch = await g.create_voice_channel(
            nazwa_kanalu(), category=kat, position=0, reason="Licznik do świąt",
            overwrites={g.default_role: nextcord.PermissionOverwrite(connect=False, view_channel=True),
                        g.me: nextcord.PermissionOverwrite(connect=True, manage_channels=True, view_channel=True)},
        )
        dane["licznik"] = ch.id
        await bot.zapisz()
    return ch


def rejestruj(c: nextcord.Client, bot) -> None:
    from .serwer import _moze

    @c.slash_command(name="odliczanie", description="Ile zostało do Wigilii i innych świątecznych wydarzeń (na żywo)")
    async def odliczanie_cmd(inter: nextcord.Interaction):
        await inter.response.send_message(embed=embed_odliczania(inter.guild))

    @c.slash_command(name="licznik", description="Kanał-licznik „⏳ Wigilia za X dni” na górze serwera (domownicy/admin)",
                     contexts=[nextcord.InteractionContextType.guild])
    async def licznik_cmd(inter: nextcord.Interaction,
                          wlacz: bool = nextcord.SlashOption(description="Włączyć (tak) czy usunąć (nie) kanał-licznik?", required=False, default=True)):
        if not _moze(bot, inter):
            return await inter.response.send_message("🔒 Tylko domownicy albo administrator serwera.", ephemeral=True)
        dane = bot.serwer(inter.guild.id)
        if not wlacz:
            ch = inter.guild.get_channel(int(dane.pop("licznik", 0) or 0))
            await bot.zapisz()
            if ch:
                try:
                    await ch.delete(reason="Licznik wyłączony")
                except nextcord.HTTPException:
                    pass
            return await inter.response.send_message("🗑️ Kanał-licznik usunięty.", ephemeral=True)
        try:
            ch = await utworz_kanal(bot, inter.guild)
        except nextcord.Forbidden:
            return await inter.response.send_message("⚠️ Brak uprawnienia do zarządzania kanałami – dodaj mnie ponownie:\n" + (bot.zaproszenie or ""), ephemeral=True)
        await inter.response.send_message(f"✅ Licznik działa: {ch.mention} – nazwa zmienia się sama (co dzień, a w ostatniej dobie co godzinę).", ephemeral=True)
