"""Poziomy i XP: punkty za pisanie i rozmowy na głosowych, awanse, rangi za poziom, ranking i statystyki aktywności.

XP za wiadomość: 15–25 (raz na minutę na osobę, boosterzy ×1,5). Za rozmowę na głosowym: 8 XP na minutę,
jeśli na kanale są co najmniej 2 osoby, a ta osoba nie jest ogłuszona ani na kanale AFK.
Próg z poziomu n na n+1: 5n² + 50n + 100 XP.
"""
from __future__ import annotations

import asyncio
import logging
import random
import time

import nextcord

from homeassistant.util import dt as dt_util

_LOGGER = logging.getLogger(__name__)
KOLOR = 0x8B5CF6
DOMYSLNY = "🎉 {osoba} wskakuje na **poziom {poziom}**! Tak trzymać! 🚀"
COOLDOWN = 60
XP_GLOS = 8
OSTATNIE: dict[tuple[int, int], float] = {}


def ust(bot, gid: int) -> dict:
    u = bot.serwer(gid).setdefault("poziomy", {})
    u.setdefault("wl", True)
    u.setdefault("kanal", None)  # puste = kanał, na którym ktoś awansował
    u.setdefault("tekst", "")
    u.setdefault("glos", True)
    u.setdefault("bez", [])  # kanały bez XP (np. boty, spam)
    u.setdefault("nagrody", {})  # {"5": id rangi}
    u.setdefault("boost", True)
    u.setdefault("ludzie", {})  # {uid: {"xp", "wiad", "glos"}}
    return u


# ------------------------------------------------------------------ statystyki dzienne (pulpit panelu)
def dzien_stat(bot, gid: int, klucz: str, ile: int = 1) -> None:
    """klucz: w = wiadomości, g = minuty na głosowych, j = dołączyli, o = wyszli."""
    a = bot.serwer(gid).setdefault("aktywnosc", {})
    d = dt_util.now().date().isoformat()
    a.setdefault(d, {})
    a[d][klucz] = a[d].get(klucz, 0) + ile
    if len(a) > 45:
        for k in sorted(a)[:-45]:
            a.pop(k, None)


def aktywnosc(bot, gid: int, dni: int = 14) -> list[dict]:
    from datetime import timedelta

    a = bot.serwer(gid).get("aktywnosc") or {}
    dzis = dt_util.now().date()
    out = []
    for i in range(dni - 1, -1, -1):
        d = (dzis - timedelta(days=i)).isoformat()
        x = a.get(d) or {}
        out.append({"d": d, "w": x.get("w", 0), "g": x.get("g", 0), "j": x.get("j", 0), "o": x.get("o", 0)})
    return out


# ------------------------------------------------------------------ poziomy
def prog(p: int) -> int:
    return 5 * p * p + 50 * p + 100


def poziom_z_xp(xp: int) -> tuple[int, int, int]:
    """→ (poziom, XP zdobyte w tym poziomie, XP potrzebne do następnego)."""
    p = 0
    while xp >= prog(p):
        xp -= prog(p)
        p += 1
    return p, xp, prog(p)


def pasek(teraz: int, ile: int, dl: int = 14) -> str:
    n = max(0, min(dl, round(dl * teraz / max(ile, 1))))
    return "▰" * n + "▱" * (dl - n)


def osoba(bot, gid: int, uid: int | str) -> dict:
    o = ust(bot, gid)["ludzie"].setdefault(str(uid), {})
    o.setdefault("xp", 0)
    o.setdefault("wiad", 0)
    o.setdefault("glos", 0)
    return o


def miejsce(bot, gid: int, uid: int | str) -> int:
    lud = ust(bot, gid)["ludzie"]
    xp = (lud.get(str(uid)) or {}).get("xp", 0)
    return 1 + sum(1 for o in lud.values() if o.get("xp", 0) > xp)


async def dodaj_xp(bot, m: nextcord.Member, ile: int, kanal=None) -> None:
    o = osoba(bot, m.guild.id, m.id)
    przed = poziom_z_xp(o["xp"])[0]
    o["xp"] = max(0, o["xp"] + ile)
    po = poziom_z_xp(o["xp"])[0]
    if po > przed:
        try:
            await _awans(bot, m, po, kanal)
        except nextcord.HTTPException as err:
            _LOGGER.warning("Awans %s: %s", m, err)
    bot.store.async_delay_save(lambda: bot.dane, 30)


async def nadaj_rangi(bot, m: nextcord.Member, poziom: int) -> list[nextcord.Role]:
    g = m.guild
    dodane = []
    for p, rid in sorted(ust(bot, g.id)["nagrody"].items(), key=lambda x: int(x[0])):
        if int(p) > poziom:
            continue
        r = g.get_role(int(rid or 0))
        if r and r not in m.roles and not r.managed and r < g.me.top_role:
            try:
                await m.add_roles(r, reason=f"Poziom {poziom}")
                dodane.append(r)
            except nextcord.HTTPException as err:
                _LOGGER.warning("Ranga za poziom: %s", err)
    return dodane


async def _awans(bot, m: nextcord.Member, poziom: int, kanal) -> None:
    g = m.guild
    u = ust(bot, g.id)
    dodane = await nadaj_rangi(bot, m, poziom)
    ch = g.get_channel(int(u.get("kanal") or 0)) or kanal or g.system_channel
    if isinstance(ch, (nextcord.TextChannel, nextcord.Thread, nextcord.VoiceChannel)) and ch.permissions_for(g.me).send_messages:
        tekst = (u.get("tekst") or DOMYSLNY).replace("{osoba}", m.mention).replace("{poziom}", str(poziom)) \
            .replace("{nick}", m.display_name).replace("{serwer}", g.name)
        if dodane:
            tekst += "\n🏷️ Nowa ranga: " + ", ".join(r.mention for r in dodane)
        e = nextcord.Embed(description=tekst[:1900], color=KOLOR)
        e.set_thumbnail(url=m.display_avatar.url)
        await ch.send(embed=e, allowed_mentions=nextcord.AllowedMentions.none())
    bot.hass.bus.async_fire("discord_dom_poziom", {"nick": m.display_name, "poziom": poziom, "serwer": g.name})


def embed_poziom(bot, m: nextcord.Member) -> nextcord.Embed:
    o = osoba(bot, m.guild.id, m.id)
    p, teraz, ile = poziom_z_xp(o["xp"])
    e = nextcord.Embed(title=f"📈 {m.display_name} – poziom {p}", color=KOLOR,
                       description=f"{pasek(teraz, ile)}  **{teraz} / {ile} XP**\nDo poziomu {p + 1} brakuje **{ile - teraz} XP**.")
    e.add_field(name="🏆 Miejsce", value=f"#{miejsce(bot, m.guild.id, m.id)}")
    e.add_field(name="✨ XP razem", value=str(o["xp"]))
    e.add_field(name="💬 Wiadomości", value=str(o["wiad"]))
    e.add_field(name="🔊 Na głosowych", value=f"{o['glos'] // 60} h {o['glos'] % 60} min")
    e.set_thumbnail(url=m.display_avatar.url)
    return e


def ranking(bot, g: nextcord.Guild, ile: int = 10) -> list[dict]:
    lud = ust(bot, g.id)["ludzie"]
    out = []
    for uid, o in sorted(lud.items(), key=lambda x: -x[1].get("xp", 0)):
        m = g.get_member(int(uid))
        if not m or m.bot or not o.get("xp"):
            continue
        p, teraz, nast = poziom_z_xp(o["xp"])
        out.append({"id": uid, "nazwa": m.display_name, "awatar": m.display_avatar.url, "xp": o["xp"], "poziom": p,
                    "teraz": teraz, "nast": nast, "wiad": o.get("wiad", 0), "glos": o.get("glos", 0)})
        if len(out) >= ile:
            break
    return out


async def _petla_glos(bot) -> None:
    c = bot.client
    while not c.is_closed():
        await asyncio.sleep(60)
        for g in list(c.guilds):
            try:
                u = ust(bot, g.id)
                for vc in g.voice_channels:
                    if g.afk_channel and vc.id == g.afk_channel.id:
                        continue
                    ludzie = [m for m in vc.members if not m.bot]
                    if len(ludzie) < 2:
                        continue
                    for m in ludzie:
                        v = m.voice
                        if v and (v.self_deaf or v.deaf or v.afk):
                            continue
                        dzien_stat(bot, g.id, "g")
                        if u["wl"] and u["glos"]:
                            osoba(bot, g.id, m.id)["glos"] += 1
                            await dodaj_xp(bot, m, XP_GLOS)
            except Exception:  # noqa: BLE001
                _LOGGER.exception("XP za głosowe (%s)", g)


# ------------------------------------------------------------------ panel
async def panel(bot, g: nextcord.Guild, akcja: str, d: dict):
    u = ust(bot, g.id)
    if akcja == "poziomy":
        return {"wl": u["wl"], "kanal": str(u.get("kanal") or ""), "tekst": u.get("tekst") or "", "domyslny": DOMYSLNY,
                "glos": u["glos"], "boost": u["boost"], "bez": [str(x) for x in u["bez"]],
                "nagrody": [{"poziom": int(p), "rola": str(r)} for p, r in sorted(u["nagrody"].items(), key=lambda x: int(x[0]))],
                "ranking": ranking(bot, g, 100), "osob": sum(1 for o in u["ludzie"].values() if o.get("xp")),
                "progi": [prog(p) for p in range(0, 31)]}
    if akcja == "poziomy_ust":
        u["wl"] = bool(d.get("wl"))
        u["glos"] = bool(d.get("glos"))
        u["boost"] = bool(d.get("boost"))
        u["kanal"] = int(d.get("kanal") or 0) or None
        u["tekst"] = str(d.get("tekst") or "")[:500]
        u["bez"] = [int(x) for x in (d.get("bez") or []) if str(x).isdigit()][:50]
        nag = {}
        for n in (d.get("nagrody") or [])[:30]:
            p, r = int(n.get("poziom") or 0), int(n.get("rola") or 0)
            if 1 <= p <= 500 and r:
                rola = g.get_role(r)
                if not rola:
                    raise ValueError("Nie ma takiej rangi")
                if rola >= g.me.top_role or rola.managed:
                    raise ValueError(f"Ranga {rola.name} jest wyżej niż ranga bota – przesuń bota wyżej w ustawieniach serwera")
                nag[str(p)] = r
        u["nagrody"] = nag
        await bot.zapisz()
        return True
    if akcja == "poziomy_xp":
        m = g.get_member(int(d.get("u") or 0))
        if not m:
            raise ValueError("Nie ma tej osoby na serwerze")
        o = osoba(bot, g.id, m.id)
        if d.get("ustaw") is not None and str(d.get("ustaw")) != "":
            o["xp"] = max(0, int(d["ustaw"]))
            await nadaj_rangi(bot, m, poziom_z_xp(o["xp"])[0])
        else:
            await dodaj_xp(bot, m, int(d.get("ile") or 0))
        await bot.zapisz()
        return {"xp": o["xp"], "poziom": poziom_z_xp(o["xp"])[0]}
    if akcja == "poziomy_rangi":  # nadaj zaległe rangi za poziom wszystkim
        ile = 0
        for uid, o in list(u["ludzie"].items()):
            m = g.get_member(int(uid))
            if m and not m.bot:
                ile += len(await nadaj_rangi(bot, m, poziom_z_xp(o.get("xp", 0))[0]))
        return {"nadane": ile}
    if akcja == "poziomy_reset":
        if d.get("u"):
            u["ludzie"].pop(str(d["u"]), None)
        else:
            u["ludzie"] = {}
        await bot.zapisz()
        return True
    raise ValueError("Nieznana akcja")


# ------------------------------------------------------------------ rejestracja
def rejestruj(c: nextcord.Client, bot) -> None:
    stan = {"start": False}

    async def _gotowy() -> None:
        if not stan["start"]:
            stan["start"] = True
            c.loop.create_task(_petla_glos(bot))

    async def _msg(msg: nextcord.Message) -> None:
        if not msg.guild or msg.author.bot or not isinstance(msg.author, nextcord.Member):
            return
        if msg.type not in (nextcord.MessageType.default, nextcord.MessageType.reply):
            return
        dzien_stat(bot, msg.guild.id, "w")
        u = ust(bot, msg.guild.id)
        if not u["wl"]:
            return
        kanaly = {msg.channel.id, getattr(msg.channel, "parent_id", None), getattr(msg.channel, "category_id", None)}
        if any(k in kanaly for k in u["bez"]):
            return
        osoba(bot, msg.guild.id, msg.author.id)["wiad"] += 1
        k = (msg.guild.id, msg.author.id)
        if time.time() - OSTATNIE.get(k, 0) < COOLDOWN:
            bot.store.async_delay_save(lambda: bot.dane, 30)
            return
        OSTATNIE[k] = time.time()
        ile = random.randint(15, 25)
        if u["boost"] and msg.author.premium_since:
            ile = int(ile * 1.5)
        await dodaj_xp(bot, msg.author, ile, msg.channel)

    @c.slash_command(name="poziom", description="Twój poziom i XP na serwerze (albo czyjś)", contexts=[nextcord.InteractionContextType.guild])
    async def poziom_cmd(inter: nextcord.Interaction,
                         kto: nextcord.Member = nextcord.SlashOption(name="osoba", description="Czyj poziom pokazać", required=False, default=None)):
        m = kto or inter.user
        if not ust(bot, inter.guild.id)["wl"]:
            return await inter.response.send_message("📈 Poziomy są na tym serwerze wyłączone.", ephemeral=True)
        if m.bot:
            return await inter.response.send_message("🤖 Boty nie zbierają XP.", ephemeral=True)
        await inter.response.send_message(embed=embed_poziom(bot, m))

    @c.slash_command(name="top", description="Ranking poziomów na serwerze", contexts=[nextcord.InteractionContextType.guild])
    async def top_cmd(inter: nextcord.Interaction):
        lista = ranking(bot, inter.guild, 10)
        if not lista:
            return await inter.response.send_message("📈 Nikt jeszcze nie ma XP – piszcie i gadajcie na głosowych!", ephemeral=True)
        medale = ["🥇", "🥈", "🥉"]
        opis = "\n".join(f"{medale[i] if i < 3 else f'`{i + 1}.`'} **{x['nazwa']}** – poziom **{x['poziom']}** · {x['xp']} XP"
                         for i, x in enumerate(lista))
        twoje = osoba(bot, inter.guild.id, inter.user.id)
        e = nextcord.Embed(title=f"🏆 Ranking poziomów – {inter.guild.name}", description=opis, color=KOLOR)
        e.set_footer(text=f"Ty: poziom {poziom_z_xp(twoje['xp'])[0]} · miejsce #{miejsce(bot, inter.guild.id, inter.user.id)}")
        await inter.response.send_message(embed=e)

    c.add_listener(_gotowy, "on_ready")
    c.add_listener(_msg, "on_message")
