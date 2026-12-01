"""Licznik do świątecznych wydarzeń: /odliczanie i kanał-licznik, który sam zmienia nazwę."""
from __future__ import annotations

import base64
from datetime import datetime, timedelta
import json
import logging
import random

import nextcord

from homeassistant.util import dt as dt_util

from .const import STRONA

_LOGGER = logging.getLogger(__name__)
ZLOTY = 0xF4B400
KANAL_PREFIX = "⏳"
START = "🎄 Start świąt"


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
    # Start świąt: 1 grudnia 00:00 – kalendarz adwentowy, świąteczna strona, śnieg w HA
    for rok in (teraz.year, teraz.year + 1):
        start = datetime(rok, 12, 1, 0, 0, tzinfo=teraz.tzinfo)
        if start + timedelta(hours=1) > teraz:
            out.append((start, start + timedelta(hours=1), START,
                        "Otwiera się kalendarz adwentowy, strona Niezbędnik zmienia się w świąteczną, pada śnieg na dashboardach i rusza quiz dnia 🎄"))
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
    gl = (next((x for x in evs if x["nazwa"] == START and x["start"] > teraz and (x["start"] - teraz).days < 40), None)
          or next((x for x in evs if "Wigilia" in x["nazwa"] and x["start"] > teraz), None) or evs[0])
    ts = int(gl["start"].timestamp())
    if gl["start"] <= teraz:
        opis = f"## {gl['nazwa']} – trwa teraz! 🎉\n{gl['opis']}"
    else:
        s = int((gl["start"] - teraz).total_seconds())
        opis = (f"## {gl['nazwa']}\n**{_ile(s)}** · start <t:{ts}:R>\n📅 <t:{ts}:F>\n\n{gl['opis']}")
        od = gl["start"].replace(month=12, day=1, hour=0) if gl["start"].month == 12 else gl["start"] - timedelta(days=24)
        if teraz >= od and gl["nazwa"] != START:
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
    gl = next((x for x in evs if x["nazwa"] == START and (x["start"] - teraz).days < 40), None) or next((x for x in evs if "Wigilia" in x["nazwa"]), None)
    if gl is None or (gl["start"] - teraz).days > 40:
        gl = evs[0]
    nazwa = gl["nazwa"].split(" ", 1)[-1]
    dni = (gl["start"].date() - teraz.date()).days
    sek = int((gl["start"] - teraz).total_seconds())
    if sek < 86400:
        ile = f"za {max(1, -(-sek // 3600))} h"
    elif dni >= 2:
        ile = f"za {dni} dni"
    else:
        ile = "– jutro!"
    return f"{KANAL_PREFIX} {nazwa} {ile}"[:100]


async def oglos_start(bot) -> None:
    """1 grudnia o 00:00 – ogłoszenie na kanałach bota (raz w roku)."""
    teraz = dt_util.now()
    if not (teraz.month == 12 and teraz.day == 1 and teraz.hour == 0) or bot.dane.get("start_swiat") == teraz.year:
        return
    bot.dane["start_swiat"] = teraz.year
    await bot.zapisz()
    e = nextcord.Embed(title="🎄 Startujemy! Święta oficjalnie otwarte", color=0xC0392B, description=(
        "Właśnie wybiła północ 1 grudnia:\n"
        "📅 otwiera się **kalendarz adwentowy** – pierwsze okienko o 8:00 i komendą `/adwent`\n"
        f"🌐 strona **[Niezbędnik]({STRONA})** jest już świąteczna – śnieg, okienka i licznik do Wigilii\n"
        "🧠 codziennie **quiz dnia**, a do tego `/sniezka`, `/bombka`, `/mikolajki`\n\n"
        "⏳ Teraz odliczamy do Wigilii – `/odliczanie`"))
    for kid in bot._kanaly():
        try:
            await bot.wyslij_embed(e, kid)
        except Exception:  # noqa: BLE001
            _LOGGER.debug("Ogłoszenie startu na %s", kid, exc_info=True)


async def aktualizuj_kanaly(bot) -> None:
    """Co godzinę: zmień nazwy kanałów-liczników (tylko gdy tekst się zmienił)."""
    if not bot.client.is_ready():
        return
    try:
        await oglos_start(bot)
    except Exception:  # noqa: BLE001
        _LOGGER.debug("Ogłoszenie startu", exc_info=True)
    nowa = nazwa_kanalu()
    teraz = dt_util.now()
    evs = [x for x in _wydarzenia(None, teraz) if x["start"] > teraz]
    cel = (next((x for x in evs if x["nazwa"] == START and (x["start"] - teraz).days < 40), None)
           or next((x for x in evs if "Wigilia" in x["nazwa"]), None) or (evs[0] if evs else None))
    poczatek = teraz.month == 12 and teraz.day == 1 and teraz.hour == 0  # tuż po starcie świąt – świeży licznik do Wigilii
    wpis = teraz.minute < 5 and (poczatek or (bool(cel) and _czas_na_wpis(teraz, cel["start"])))
    for gid, dane in list(bot.dane["serwery"].items()):
        g = bot.client.get_guild(int(gid))
        if g is None:
            continue
        ch = g.get_channel(int(dane.get("licznik") or 0))
        if ch is None:
            # serwer świąteczny (/zbuduj_swieta) bez licznika → utwórz sam, chyba że ktoś go wyłączył
            if dane.get("kategoria") and not dane.get("licznik_wyl"):
                dane.pop("licznik", None)
                try:
                    await utworz_kanal(bot, g)
                    _LOGGER.info("Utworzono kanał-licznik na serwerze %s", g.name)
                except nextcord.HTTPException:
                    _LOGGER.debug("Nie mogę utworzyć licznika na %s", gid, exc_info=True)
            continue
        if dane.get("licznik_v") != 2:
            # starszy kanał-licznik: nadaj uprawnienia jak w kategorii, bez pisania
            try:
                await ch.edit(overwrites=_uprawnienia(g, ch.category), reason="Licznik: tylko do czytania")
                dane["licznik_v"] = 2
                await bot.zapisz()
            except nextcord.HTTPException:
                _LOGGER.debug("Uprawnienia licznika na %s", gid, exc_info=True)
        if ch.name != nowa:
            try:
                await ch.edit(name=nowa, reason="Licznik do świąt")
            except nextcord.HTTPException:
                _LOGGER.debug("Nie mogę zmienić nazwy licznika na %s", gid, exc_info=True)
        if wpis or not dane.get("licznik_msg"):
            try:
                await wpis_odliczania(bot, g, ch, dane)
            except nextcord.HTTPException:
                _LOGGER.debug("Wpis odliczania na %s", gid, exc_info=True)


def _uprawnienia(g: nextcord.Guild, kat) -> dict:
    """Jak w kategorii świątecznej (kto widzi, ten widzi), ale nikt poza botem nie pisze ani nie wchodzi."""
    ow = dict(kat.overwrites) if kat else {}
    for cel, p in list(ow.items()):
        p = nextcord.PermissionOverwrite(**dict(p))
        p.update(send_messages=False, connect=False, speak=False, create_public_threads=False, create_private_threads=False,
                 send_messages_in_threads=False, attach_files=False)
        ow[cel] = p
    p = ow.get(g.default_role) or nextcord.PermissionOverwrite()
    p.update(send_messages=False, connect=False, speak=False, attach_files=False, add_reactions=True, read_message_history=True)
    ow[g.default_role] = p
    ow[g.me] = nextcord.PermissionOverwrite(view_channel=True, send_messages=True, embed_links=True, manage_channels=True,
                                            manage_messages=True, connect=True, read_message_history=True)
    return ow


def _czas_na_wpis(teraz: datetime, start: datetime) -> bool:
    """Wywoływane co godzinę (o :00): codziennie o 18:00, a w ostatniej dobie 12, 6, 3, 2 i 1 h przed startem."""
    zostalo = (start - teraz).total_seconds() / 3600
    if zostalo <= 0:
        return False
    if zostalo <= 24.1 and round(zostalo) in (12, 6, 3, 2, 1):
        return True
    return teraz.hour == 18


async def wpis_odliczania(bot, g: nextcord.Guild, ch, dane: dict) -> None:
    """Nowy wpis z odliczaniem w czacie kanału-licznika; poprzedni wpis bota jest usuwany, żeby był porządek."""
    stary = dane.get("licznik_msg")
    if stary:
        try:
            await (await ch.fetch_message(int(stary))).delete()
        except nextcord.HTTPException:
            pass
    msg = await ch.send(embed=embed_odliczania(g))
    dane["licznik_msg"] = msg.id
    await bot.zapisz()


async def utworz_kanal(bot, g: nextcord.Guild) -> nextcord.VoiceChannel:
    """Zablokowany kanał głosowy na górze kategorii świątecznej – sama nazwa jest licznikiem."""
    from .serwer import KATEGORIA

    dane = bot.serwer(g.id)
    ch = g.get_channel(int(dane["licznik"])) if dane.get("licznik") else None
    if ch is None:
        kat = g.get_channel(dane.get("kategoria") or 0) or nextcord.utils.get(g.categories, name=KATEGORIA)
        ch = await g.create_voice_channel(nazwa_kanalu(), category=kat, position=0, reason="Licznik do świąt",
                                          overwrites=_uprawnienia(g, kat))
        dane["licznik"] = ch.id
        dane["licznik_v"] = 2
        await bot.zapisz()
        try:
            await wpis_odliczania(bot, g, ch, dane)
        except nextcord.HTTPException:
            pass
    return ch


ZYCZENIA = [
    "Wesołych Świąt! Spokoju, ciepła i dużo czasu z najbliższymi.",
    "Zdrowych, spokojnych Świąt i Nowego Roku, w którym wszystko działa za pierwszym razem.",
    "Niech w Twoim domu będzie ciepło, przy stole gwarno, a w sercu lekko. Wesołych Świąt!",
    "Pachnącej choinki, smacznego karpia i prezentów, które naprawdę cieszą. Wesołych Świąt!",
]
MOTYWY = {"gwiazdka": (0, "⭐", 0x1E3A8A), "choinka": (1, "🎄", 0x15803D), "mikolaj": (2, "🎅", 0xDC2626)}


def link_kartki(dla: str, od: str, tekst: str, m: int) -> str:
    """Ten sam format co kreator na stronie: #kartka=<base64url(JSON)>."""
    raw = json.dumps({"d": dla[:40], "o": od[:40], "t": tekst[:300], "m": m}, ensure_ascii=False).encode()
    return STRONA + "#kartka=" + base64.urlsafe_b64encode(raw).decode().rstrip("=")


def rejestruj(c: nextcord.Client, bot) -> None:
    from .serwer import _moze

    @c.slash_command(name="odliczanie", description="Ile zostało do Wigilii i innych świątecznych wydarzeń (na żywo)")
    async def odliczanie_cmd(inter: nextcord.Interaction):
        await inter.response.send_message(embed=embed_odliczania(inter.guild))

    @c.slash_command(name="kartka", description="Wyślij komuś świąteczną kartkę z życzeniami 🎄", contexts=[nextcord.InteractionContextType.guild])
    async def kartka_cmd(
        inter: nextcord.Interaction,
        osoba: nextcord.Member = nextcord.SlashOption(description="Dla kogo kartka?"),
        zyczenia: str = nextcord.SlashOption(description="Twoje życzenia (puste = losowe)", required=False, default="", max_length=300),
        wyglad: str = nextcord.SlashOption(description="Wygląd kartki", required=False, default="choinka",
                                          choices={"⭐ Gwiazdka": "gwiazdka", "🎄 Choinka": "choinka", "🎅 Mikołaj": "mikolaj"}),
        prywatnie: bool = nextcord.SlashOption(description="Wysłać prywatnie (tylko ta osoba ją zobaczy)?", required=False, default=False),
    ):
        m, emoji, kolor = MOTYWY.get(wyglad, MOTYWY["choinka"])
        tekst = (zyczenia or random.choice(ZYCZENIA)).strip()
        od = inter.user.display_name
        e = nextcord.Embed(title=f"{emoji} Kartka świąteczna dla {osoba.display_name}", description=f"*{tekst}*\n\n— **{od}**", color=kolor)
        e.add_field(name="✨ Otwórz kartkę z animacją", value=f"[Kliknij tutaj]({link_kartki(osoba.display_name, od, tekst, m)}) – śnieg, prezenty i Twoje życzenia", inline=False)
        e.set_footer(text="Zrób własną: /kartka · ❄️ Wesołych Świąt!")
        if prywatnie:
            try:
                await osoba.send(content=f"🎁 Masz kartkę świąteczną od **{od}** z serwera **{inter.guild.name}**!", embed=e)
                return await inter.response.send_message(f"✅ Kartka wysłana prywatnie do {osoba.mention} 🎄", ephemeral=True)
            except (nextcord.Forbidden, nextcord.HTTPException):
                return await inter.response.send_message(
                    f"⚠️ {osoba.mention} ma wyłączone wiadomości prywatne – wyślij bez opcji „prywatnie”.", ephemeral=True)
        await inter.response.send_message(content=f"🎁 {osoba.mention}, masz kartkę od {inter.user.mention}!", embed=e,
                                          allowed_mentions=nextcord.AllowedMentions(users=True, everyone=False, roles=False))

    @c.slash_command(name="licznik", description="Kanał-licznik „⏳ Wigilia za X dni” na górze serwera (domownicy/admin)",
                     contexts=[nextcord.InteractionContextType.guild])
    async def licznik_cmd(inter: nextcord.Interaction,
                          wlacz: bool = nextcord.SlashOption(description="Włączyć (tak) czy usunąć (nie) kanał-licznik?", required=False, default=True)):
        if not _moze(bot, inter):
            return await inter.response.send_message("🔒 Tylko domownicy albo administrator serwera.", ephemeral=True)
        dane = bot.serwer(inter.guild.id)
        dane["licznik_wyl"] = not wlacz
        if not wlacz:
            ch = inter.guild.get_channel(int(dane.pop("licznik", 0) or 0))
            await bot.zapisz()
            if ch:
                try:
                    await ch.delete(reason="Licznik wyłączony")
                except nextcord.HTTPException:
                    pass
            return await inter.response.send_message("🗑️ Kanał-licznik usunięty.", ephemeral=True)
        await bot.zapisz()
        try:
            ch = await utworz_kanal(bot, inter.guild)
        except nextcord.Forbidden:
            return await inter.response.send_message("⚠️ Brak uprawnienia do zarządzania kanałami – dodaj mnie ponownie:\n" + (bot.zaproszenie or ""), ephemeral=True)
        await inter.response.send_message(f"✅ Licznik działa: {ch.mention} – nazwa zmienia się sama (co dzień, a w ostatniej dobie co godzinę).", ephemeral=True)
