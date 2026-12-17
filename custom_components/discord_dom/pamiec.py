"""Pamięć i osobowość Grażyny.

- Charakter (dopisywany do promptu helpopa): ciepła, z humorem, trochę zadziorna – jak dobra ciocia z serwera.
- Pamięć o ludziach: po rozmowie AI wyciąga trwałe, niewrażliwe fakty („lubi Minecrafta”, „ma na imię Ola”) – max 12 na osobę,
  dane["pamiec"][uid] = {"fakty": [...], "ost": ts}. /pamiec pokaz | zapomnij – każdy widzi i kasuje swoje.
- Imię: ktoś napisze na czacie „Grażyna …” (bez @) – odpowiada jak na wzmiankę (raz na 45 s na kanał).
- Zagadywanie: gdy na wybranym kanale jest cicho (domyślnie 3 h, 10:00–22:00), Grażyna sama rzuca temat do rozmowy
  (max raz na 6 h). /zagaduj kanal|wylacz – administracja.
"""
from __future__ import annotations

import json
import logging
import re
import time

import nextcord

from homeassistant.util import dt as dt_util

from . import ai

_LOGGER = logging.getLogger(__name__)
SERWER = [nextcord.InteractionContextType.guild]
MAX_FAKTOW = 12
CO_ILE = 3  # wyciąganie faktów co 3. wiadomość osoby (żeby nie męczyć AI)
_licznik: dict[int, int] = {}
_imie_kanal: dict[int, float] = {}
IMIE = re.compile(r"\bgra[żz]yn(?:a|o|ko|ka|ki|ce|ą|y|ie|ka)?\b", re.I)

CHARAKTER = (
    "Twój charakter: jesteś Grażyna – ciepła, bystra, z poczuciem humoru i lekko zadziorna, jak ulubiona ciocia serwera. "
    "Mówisz naturalnie i po ludzku (nie jak robot ani urzędnik), czasem zażartujesz, czasem podpuścisz, ale zawsze życzliwie. "
    "Lubisz święta, gry, technologię i dobrą kawę ☕. Nie udajesz człowieka, gdy ktoś pyta wprost – jesteś botem i jesteś z tego dumna. "
    "Jeśli coś wiesz o rozmówcy (poniżej), korzystaj z tego naturalnie – np. nawiąż do jego zainteresowań – ale nie wymieniaj wszystkiego naraz."
)


def fakty(bot, uid: int) -> list[str]:
    return list(((bot.dane.get("pamiec") or {}).get(str(uid)) or {}).get("fakty", []))


def do_promptu(bot, uid: int, nazwa: str) -> str:
    f = fakty(bot, uid)
    o = f"\nRozmawiasz z: {nazwa}."
    if f:
        o += " Co pamiętasz o tej osobie: " + "; ".join(f) + "."
    return CHARAKTER + o


async def zapamietaj(bot, uid: int, pytanie: str, odp: str) -> None:
    """Co kilka wiadomości: AI wyciąga nowe trwałe fakty o osobie (bez danych wrażliwych)."""
    _licznik[uid] = _licznik.get(uid, 0) + 1
    if _licznik[uid] % CO_ILE and not re.search(r"\b(mam na imi|nazywam si|lubi|kocham|gram w|mam \d+ lat|moje hobby|interesuj|urodzi)", pytanie.lower()):
        return
    stare = fakty(bot, uid)
    system = ("Wyciągasz z rozmowy TRWAŁE, NIEWRAŻLIWE fakty o użytkowniku Discorda: imię/ksywka, zainteresowania, gry, ulubione rzeczy, "
              "czym się zajmuje (ogólnie), zwierzaki. NIGDY: adresy, numery, hasła, zdrowie, polityka, religia, orientacja, dane rodziny, szkoła z nazwy. "
              "Odpowiedz WYŁĄCZNIE tablicą JSON krótkich faktów po polsku w 3. osobie (max 3), np. [\"ma na imię Ola\", \"gra w Minecrafta\"]. "
              f"Pomiń to, co już wiadomo: {json.dumps(stare, ensure_ascii=False)}. Jeśli nic nowego – [].")
    try:
        txt = await ai.czat(bot.hass, [], f"Użytkownik napisał: {pytanie[:800]}\nGrażyna odpowiedziała: {odp[:500]}", system, 200)
    except ai.BladAI:
        return
    m = re.search(r"\[.*\]", txt, re.S)
    if not m:
        return
    try:
        nowe = [str(x).strip()[:120] for x in json.loads(m.group(0)) if str(x).strip()]
    except (ValueError, TypeError):
        return
    if not nowe:
        return
    p = bot.dane.setdefault("pamiec", {}).setdefault(str(uid), {"fakty": []})
    for f in nowe:
        if f.lower() not in {x.lower() for x in p["fakty"]}:
            p["fakty"].append(f)
    del p["fakty"][:-MAX_FAKTOW]
    p["ost"] = int(time.time())
    bot.store.async_delay_save(lambda: bot.dane, 30)


def ust(bot, gid: int) -> dict:
    z = bot.serwer(gid).setdefault("zagaduj", {})
    z.setdefault("wl", False)
    z.setdefault("cisza", 180)
    z.setdefault("od", 10)
    z.setdefault("do", 22)
    return z


async def _zagadaj(bot, g: nextcord.Guild) -> None:
    z = ust(bot, g.id)
    if not z["wl"] or not z.get("kanal"):
        return
    teraz = dt_util.now()
    if not (z["od"] <= teraz.hour < z["do"]) or time.time() - z.get("ost", 0) < 6 * 3600:
        return
    ch = g.get_channel(int(z["kanal"]))
    if not isinstance(ch, nextcord.TextChannel) or not ch.permissions_for(g.me).send_messages:
        return
    ostatnia = None
    async for m in ch.history(limit=1):
        ostatnia = m
    if ostatnia and (dt_util.utcnow() - ostatnia.created_at).total_seconds() < z["cisza"] * 60:
        return
    if ostatnia and ostatnia.author.id == g.me.id:
        return  # nikt nie odpisał na poprzednie zagadnięcie – nie spamuj
    rodzaj = ["pytanie do wszystkich (np. o gry, jedzenie, plany, wspomnienia)", "ciekawostkę ze świata technologii albo nauki z pytaniem na końcu",
              "zabawne „co byś wolał(a)…?” z dwiema opcjami", "mini-zagadkę z odpowiedzią w spoilerze ||tak||"][int(time.time() // 3600) % 4]
    if 1 <= teraz.day <= 24 and teraz.month == 12 or (teraz.month == 1 and teraz.day <= 6):
        rodzaj += " – w świątecznym klimacie"
    system = CHARAKTER + f"\nJesteś na serwerze „{g.name}”. Na czacie od dawna cisza. Napisz JEDNĄ krótką wiadomość (1–3 zdania), żeby rozkręcić rozmowę: {rodzaj}. Bez wzmianek @."
    try:
        txt = await ai.czat(bot.hass, [], f"Dziś {teraz.strftime('%A %d.%m, %H:%M')}. Zagadaj.", system, 220)
    except ai.BladAI:
        return
    z["ost"] = time.time()
    await ch.send(txt[:1900], allowed_mentions=nextcord.AllowedMentions.none())
    await bot.zapisz()


async def petla(bot) -> None:
    import asyncio

    await asyncio.sleep(120)
    while True:
        for g in list(bot.client.guilds):
            try:
                await _zagadaj(bot, g)
            except Exception:  # noqa: BLE001
                _LOGGER.debug("Zagadywanie", exc_info=True)
        await asyncio.sleep(600)


def imie_w_tekscie(bot, msg: nextcord.Message) -> bool:
    """„Grażyna, …” bez @ na serwerze – odpowiedz (z ograniczeniem na kanał)."""
    if not msg.guild or not IMIE.search(msg.content or ""):
        return False
    if time.time() - _imie_kanal.get(msg.channel.id, 0) < 45:
        return False
    _imie_kanal[msg.channel.id] = time.time()
    return True


def rejestruj(c: nextcord.Client, bot) -> None:
    stan = {"start": False}

    async def _gotowy() -> None:
        if not stan["start"]:
            stan["start"] = True
            c.loop.create_task(petla(bot))

    c.add_listener(_gotowy, "on_ready")

    @c.slash_command(name="pamiec", description="Co Grażyna o Tobie pamięta 🧠")
    async def pamiec(inter: nextcord.Interaction):
        pass

    @pamiec.subcommand(name="pokaz", description="Pokaż, co o Tobie pamiętam (widzisz tylko Ty)")
    async def p_pokaz(inter: nextcord.Interaction):
        f = fakty(bot, inter.user.id)
        await inter.response.send_message(
            ("🧠 Pamiętam o Tobie:\n" + "\n".join(f"• {x}" for x in f) + "\n\nSkasujesz to: `/pamiec zapomnij`") if f
            else "🧠 Jeszcze nic o Tobie nie wiem – pogadajmy! (oznacz mnie albo napisz na PV)", ephemeral=True)

    @pamiec.subcommand(name="zapomnij", description="Grażyna zapomina wszystko o Tobie")
    async def p_zapomnij(inter: nextcord.Interaction):
        (bot.dane.get("pamiec") or {}).pop(str(inter.user.id), None)
        from . import helpop as HP

        HP.HIST.pop(inter.user.id, None)
        await bot.zapisz()
        await inter.response.send_message("🧽 Zapomniane. Zaczynamy od nowa 🙂", ephemeral=True)

    @c.slash_command(name="zagaduj", description="Grażyna sama zagaduje, gdy na kanale jest cicho (administracja)", contexts=SERWER,
                     default_member_permissions=nextcord.Permissions(manage_guild=True))
    async def zagaduj(inter: nextcord.Interaction):
        pass

    @zagaduj.subcommand(name="kanal", description="Włącz zagadywanie na tym kanale")
    async def z_kanal(inter: nextcord.Interaction,
                      kanal: nextcord.TextChannel = nextcord.SlashOption(description="Gdzie zagadywać", required=False, default=None),
                      cisza: int = nextcord.SlashOption(description="Po ilu minutach ciszy (domyślnie 180)", required=False, default=180, min_value=30, max_value=1440)):
        from .ekonomia import admin

        if not admin(bot, inter.user):
            return await inter.response.send_message("🔒 Tylko administracja.", ephemeral=True)
        ch = kanal or inter.channel
        z = ust(bot, inter.guild.id)
        z.update({"wl": True, "kanal": str(ch.id), "cisza": cisza})
        await bot.zapisz()
        await inter.response.send_message(f"💬 Będę zagadywać na {ch.mention}, gdy przez {cisza} min nikt nie pisze (między {z['od']}:00 a {z['do']}:00, max co 6 h).", ephemeral=True)

    @zagaduj.subcommand(name="wylacz", description="Wyłącz zagadywanie")
    async def z_wylacz(inter: nextcord.Interaction):
        from .ekonomia import admin

        if not admin(bot, inter.user):
            return await inter.response.send_message("🔒 Tylko administracja.", ephemeral=True)
        ust(bot, inter.guild.id)["wl"] = False
        await bot.zapisz()
        await inter.response.send_message("🤐 Nie będę zagadywać.", ephemeral=True)
