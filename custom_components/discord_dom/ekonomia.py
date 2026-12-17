"""Ekonomia: monety 🪙 za aktywność, /daily z serią, /saldo, /przelew, /bogacze i sklep z rangami (też kolory nicku).

Monety: 1–3 za wiadomość (raz na minutę na osobę), wygrane w grach (gry.py), /daily 100 + 10 za każdy dzień serii (max 7).
Sklep: administracja dodaje przedmioty (ranga + cena) przez /sklep_admin; /sklep_admin kolory tworzy 8 rang-kolorów nicku
(kupienie koloru zdejmuje poprzedni kolor z tej samej palety).
"""
from __future__ import annotations

from datetime import timedelta
import logging
import random
import time
import uuid

import nextcord

from homeassistant.util import dt as dt_util

_LOGGER = logging.getLogger(__name__)
KOLOR = 0xF1C40F
M = "🪙"
DAILY = 100
DAILY_SERIA = 10
COOLDOWN = 60
OSTATNIE: dict[tuple[int, int], float] = {}
SERWER = [nextcord.InteractionContextType.guild]
KOLORY = [("🎨 Fioletowy", 0x8B5CF6), ("🎨 Błękitny", 0x22D3EE), ("🎨 Różowy", 0xE879F9), ("🎨 Złoty", 0xFBBF24),
          ("🎨 Miętowy", 0x34D399), ("🎨 Czerwony", 0xFF5C7A), ("🎨 Niebieski", 0x60A5FA), ("🎨 Śnieżny", 0xF1F5F9)]


def ust(bot, gid: int) -> dict:
    e = bot.serwer(gid).setdefault("eko", {})
    e.setdefault("ludzie", {})
    e.setdefault("sklep", [])
    return e


def konto(bot, gid: int, uid: int | str) -> dict:
    o = ust(bot, gid)["ludzie"].setdefault(str(uid), {})
    o.setdefault("m", 0)
    return o


def saldo(bot, gid: int, uid: int | str) -> int:
    return konto(bot, gid, uid)["m"]


def dodaj(bot, gid: int, uid: int | str, ile: int) -> int:
    o = konto(bot, gid, uid)
    o["m"] = max(0, int(o["m"]) + int(ile))
    bot.store.async_delay_save(lambda: bot.dane, 15)
    return o["m"]


def admin(bot, m) -> bool:
    p = getattr(m, "guild_permissions", None)
    return bot.wolno(m.id) or bool(p and (p.administrator or p.manage_guild))


def _przedmiot(bot, gid: int, nazwa: str) -> dict | None:
    n = nazwa.strip().lower()
    for p in ust(bot, gid)["sklep"]:
        if p["nazwa"].lower() == n or p["id"] == nazwa:
            return p
    return None


async def _autocomplete(bot, inter: nextcord.Interaction, wpis: str):
    w = (wpis or "").lower()
    return [p["nazwa"] for p in ust(bot, inter.guild.id)["sklep"] if w in p["nazwa"].lower()][:25]


def rejestruj(c: nextcord.Client, bot) -> None:
    async def _msg(msg: nextcord.Message) -> None:
        if not msg.guild or msg.author.bot or msg.type not in (nextcord.MessageType.default, nextcord.MessageType.reply):
            return
        k = (msg.guild.id, msg.author.id)
        if time.time() - OSTATNIE.get(k, 0) < COOLDOWN:
            return
        OSTATNIE[k] = time.time()
        dodaj(bot, msg.guild.id, msg.author.id, random.randint(1, 3))

    c.add_listener(_msg, "on_message")

    @c.slash_command(name="daily", description=f"Codzienna nagroda {M} – im dłuższa seria, tym więcej", contexts=SERWER)
    async def daily(inter: nextcord.Interaction):
        o = konto(bot, inter.guild.id, inter.user.id)
        dzis = dt_util.now().date()
        if o.get("daily") == dzis.isoformat():
            jutro = dt_util.start_of_local_day() + timedelta(days=1)
            return await inter.response.send_message(f"⏳ Dzisiejszą nagrodę już masz. Następna <t:{int(jutro.timestamp())}:R>.", ephemeral=True)
        wczoraj = (dzis - timedelta(days=1)).isoformat()
        o["seria"] = (o.get("seria", 0) + 1) if o.get("daily") == wczoraj else 1
        o["daily"] = dzis.isoformat()
        ile = DAILY + DAILY_SERIA * (min(o["seria"], 7) - 1)
        stan = dodaj(bot, inter.guild.id, inter.user.id, ile)
        e = nextcord.Embed(title=f"{M} Codzienna nagroda", color=KOLOR,
                           description=f"**+{ile} {M}** · seria: **{o['seria']}** {'🔥' * min(o['seria'], 7)}\nMasz teraz **{stan} {M}**.")
        e.set_footer(text="Wróć jutro – seria do 7 dni daje więcej")
        await inter.response.send_message(embed=e)

    @c.slash_command(name="saldo", description=f"Ile masz monet {M} (albo ktoś inny)", contexts=SERWER)
    async def saldo_cmd(inter: nextcord.Interaction,
                        kto: nextcord.Member = nextcord.SlashOption(name="osoba", description="Czyje saldo", required=False, default=None)):
        m = kto or inter.user
        o = konto(bot, inter.guild.id, m.id)
        await inter.response.send_message(embed=nextcord.Embed(
            color=KOLOR, description=f"{M} **{m.display_name}** ma **{o['m']} monet**" + (f" · seria /daily: {o.get('seria', 0)} 🔥" if o.get("seria") else "")))

    @c.slash_command(name="przelew", description=f"Przelej komuś monety {M}", contexts=SERWER)
    async def przelew(inter: nextcord.Interaction,
                      kto: nextcord.Member = nextcord.SlashOption(name="osoba", description="Komu"),
                      ile: int = nextcord.SlashOption(name="kwota", description="Ile monet", min_value=1, max_value=1_000_000)):
        if kto.bot or kto.id == inter.user.id:
            return await inter.response.send_message("🙃 Tak się nie da.", ephemeral=True)
        if saldo(bot, inter.guild.id, inter.user.id) < ile:
            return await inter.response.send_message(f"💸 Masz tylko {saldo(bot, inter.guild.id, inter.user.id)} {M}.", ephemeral=True)
        dodaj(bot, inter.guild.id, inter.user.id, -ile)
        dodaj(bot, inter.guild.id, kto.id, ile)
        await inter.response.send_message(f"💸 {inter.user.mention} przelał(a) **{ile} {M}** dla {kto.mention}.",
                                          allowed_mentions=nextcord.AllowedMentions(users=[kto]))

    @c.slash_command(name="bogacze", description=f"Ranking monet {M} na serwerze", contexts=SERWER)
    async def bogacze(inter: nextcord.Interaction):
        lud = ust(bot, inter.guild.id)["ludzie"]
        lista = []
        for uid, o in sorted(lud.items(), key=lambda x: -x[1].get("m", 0)):
            m = inter.guild.get_member(int(uid))
            if m and o.get("m", 0) > 0:
                lista.append((m.display_name, o["m"]))
            if len(lista) == 10:
                break
        if not lista:
            return await inter.response.send_message(f"{M} Nikt jeszcze nie ma monet – pisz, graj i bierz `/daily`!", ephemeral=True)
        med = ["🥇", "🥈", "🥉"]
        opis = "\n".join(f"{med[i] if i < 3 else f'`{i + 1}.`'} **{n}** – {m} {M}" for i, (n, m) in enumerate(lista))
        await inter.response.send_message(embed=nextcord.Embed(title=f"💰 Bogacze – {inter.guild.name}", description=opis, color=KOLOR))

    @c.slash_command(name="sklep", description=f"Sklep serwera – rangi i kolory nicku za monety {M}", contexts=SERWER)
    async def sklep(inter: nextcord.Interaction):
        s = ust(bot, inter.guild.id)["sklep"]
        if not s:
            return await inter.response.send_message("🛒 Sklep jest pusty. Administracja doda przedmioty przez `/sklep_admin`.", ephemeral=True)
        e = nextcord.Embed(title=f"🛒 Sklep – {inter.guild.name}", color=KOLOR,
                           description=f"Kupujesz komendą `/kup`. Masz **{saldo(bot, inter.guild.id, inter.user.id)} {M}**.")
        for p in s[:25]:
            r = inter.guild.get_role(int(p["rola"])) if p.get("rola") else None
            e.add_field(name=f"{p['nazwa']} – {p['cena']} {M}", value=(p.get("opis") or (r.mention if r else "ranga")) + ("" if r else " ⚠️ brak rangi"), inline=True)
        await inter.response.send_message(embed=e)

    @c.slash_command(name="kup", description=f"Kup przedmiot ze sklepu za monety {M}", contexts=SERWER)
    async def kup(inter: nextcord.Interaction,
                  nazwa: str = nextcord.SlashOption(name="przedmiot", description="Co kupujesz", autocomplete=True)):
        p = _przedmiot(bot, inter.guild.id, nazwa)
        if not p:
            return await inter.response.send_message("🔎 Nie ma takiego przedmiotu – zobacz `/sklep`.", ephemeral=True)
        r = inter.guild.get_role(int(p["rola"])) if p.get("rola") else None
        if not r:
            return await inter.response.send_message("⚠️ Ten przedmiot nie ma już rangi – daj znać administracji.", ephemeral=True)
        if r in inter.user.roles:
            return await inter.response.send_message("✅ Już to masz.", ephemeral=True)
        if saldo(bot, inter.guild.id, inter.user.id) < p["cena"]:
            return await inter.response.send_message(f"💸 Brakuje Ci {p['cena'] - saldo(bot, inter.guild.id, inter.user.id)} {M}.", ephemeral=True)
        try:
            zdejmij = []
            if p.get("kolor"):  # tylko jeden kolor nicku naraz
                ids = {int(x["rola"]) for x in ust(bot, inter.guild.id)["sklep"] if x.get("kolor") and x.get("rola")}
                zdejmij = [x for x in inter.user.roles if x.id in ids]
            if zdejmij:
                await inter.user.remove_roles(*zdejmij, reason="Sklep: zmiana koloru")
            await inter.user.add_roles(r, reason=f"Sklep: kupione za {p['cena']} monet")
        except nextcord.Forbidden:
            return await inter.response.send_message("⚠️ Nie mogę nadać tej rangi – moja ranga musi być wyżej. Daj znać administracji.", ephemeral=True)
        dodaj(bot, inter.guild.id, inter.user.id, -p["cena"])
        await inter.response.send_message(f"🛍️ {inter.user.mention} kupił(a) **{p['nazwa']}** {r.mention} za {p['cena']} {M}!",
                                          allowed_mentions=nextcord.AllowedMentions.none())

    @kup.on_autocomplete("nazwa")
    async def kup_ac(inter: nextcord.Interaction, wpis: str):
        await inter.response.send_autocomplete(await _autocomplete(bot, inter, wpis))

    @c.slash_command(name="sklep_admin", description="Sklep serwera – zarządzanie (administracja)", contexts=SERWER,
                     default_member_permissions=nextcord.Permissions(manage_guild=True))
    async def sklep_admin(inter: nextcord.Interaction):
        pass

    @sklep_admin.subcommand(name="dodaj", description="Dodaj rangę do sklepu")
    async def s_dodaj(inter: nextcord.Interaction,
                      nazwa: str = nextcord.SlashOption(description="Nazwa w sklepie", max_length=60),
                      cena: int = nextcord.SlashOption(description=f"Cena w {M}", min_value=1, max_value=10_000_000),
                      rola: nextcord.Role = nextcord.SlashOption(name="ranga", description="Jaką rangę dostaje kupujący"),
                      opis: str = nextcord.SlashOption(description="Krótki opis", required=False, default="", max_length=120)):
        if not admin(bot, inter.user):
            return await inter.response.send_message("🔒 Tylko administracja.", ephemeral=True)
        if rola.managed or rola >= inter.guild.me.top_role or rola.permissions.administrator:
            return await inter.response.send_message("⚠️ Tej rangi nie mogę sprzedawać (jest wyżej niż moja, zarządzana albo z uprawnieniami admina).", ephemeral=True)
        s = ust(bot, inter.guild.id)["sklep"]
        if _przedmiot(bot, inter.guild.id, nazwa):
            return await inter.response.send_message("⚠️ Taka nazwa już jest.", ephemeral=True)
        s.append({"id": uuid.uuid4().hex[:8], "nazwa": nazwa, "cena": cena, "rola": str(rola.id), "opis": opis})
        await bot.zapisz()
        await inter.response.send_message(f"✅ Dodane: **{nazwa}** ({rola.mention}) za {cena} {M}.", ephemeral=True)

    @sklep_admin.subcommand(name="usun", description="Usuń przedmiot ze sklepu")
    async def s_usun(inter: nextcord.Interaction, nazwa: str = nextcord.SlashOption(name="przedmiot", description="Który", autocomplete=True)):
        if not admin(bot, inter.user):
            return await inter.response.send_message("🔒 Tylko administracja.", ephemeral=True)
        p = _przedmiot(bot, inter.guild.id, nazwa)
        if not p:
            return await inter.response.send_message("🔎 Nie ma takiego.", ephemeral=True)
        ust(bot, inter.guild.id)["sklep"].remove(p)
        await bot.zapisz()
        await inter.response.send_message(f"🗑️ Usunięte: **{p['nazwa']}** (ranga zostaje na serwerze).", ephemeral=True)

    @s_usun.on_autocomplete("nazwa")
    async def s_usun_ac(inter: nextcord.Interaction, wpis: str):
        await inter.response.send_autocomplete(await _autocomplete(bot, inter, wpis))

    @sklep_admin.subcommand(name="kolory", description="Stwórz 8 rang-kolorów nicku i dodaj je do sklepu")
    async def s_kolory(inter: nextcord.Interaction,
                       cena: int = nextcord.SlashOption(description=f"Cena jednego koloru w {M}", min_value=1, default=500, required=False)):
        if not admin(bot, inter.user):
            return await inter.response.send_message("🔒 Tylko administracja.", ephemeral=True)
        await inter.response.defer(ephemeral=True)
        g, s = inter.guild, ust(bot, inter.guild.id)["sklep"]
        nowe = 0
        for nazwa, kol in KOLORY:
            r = nextcord.utils.get(g.roles, name=nazwa)
            if r is None:
                try:
                    r = await g.create_role(name=nazwa, colour=nextcord.Colour(kol), permissions=nextcord.Permissions.none(), reason="Sklep: kolory nicku")
                except nextcord.Forbidden:
                    return await inter.followup.send("⚠️ Nie mam uprawnień do tworzenia rang.", ephemeral=True)
                nowe += 1
            if not any(p.get("rola") == str(r.id) for p in s):
                s.append({"id": uuid.uuid4().hex[:8], "nazwa": nazwa.replace("🎨 ", "Kolor: "), "cena": cena, "rola": str(r.id), "opis": "kolor nicku", "kolor": True})
        # kolory tuż pod rangą bota, żeby było je widać na nicku
        try:
            poz = max(1, g.me.top_role.position - 1)
            await g.edit_role_positions({nextcord.utils.get(g.roles, name=n): poz for n, _ in KOLORY if nextcord.utils.get(g.roles, name=n)})
        except (nextcord.HTTPException, TypeError):
            _LOGGER.debug("Sklep: nie przesunąłem kolorów", exc_info=True)
        await bot.zapisz()
        await inter.followup.send(f"🎨 Gotowe – {nowe} nowych rang, kolory są w `/sklep` po {cena} {M}.", ephemeral=True)

    @sklep_admin.subcommand(name="monety", description=f"Daj albo zabierz komuś monety {M}")
    async def s_monety(inter: nextcord.Interaction,
                       kto: nextcord.Member = nextcord.SlashOption(name="osoba", description="Komu"),
                       ile: int = nextcord.SlashOption(name="kwota", description="Ile (na minusie = zabierz)", min_value=-10_000_000, max_value=10_000_000)):
        if not admin(bot, inter.user):
            return await inter.response.send_message("🔒 Tylko administracja.", ephemeral=True)
        stan = dodaj(bot, inter.guild.id, kto.id, ile)
        await inter.response.send_message(f"✅ {kto.mention}: {'+' if ile >= 0 else ''}{ile} {M} → ma {stan} {M}.", ephemeral=True)
