"""Logi serwera: dołączenia/wyjścia, bany, usunięte i edytowane wiadomości, rangi, nicki, wyciszenia, kanały głosowe, kanały.

Ostatnie 1000 zdarzeń na serwer w bot.dane["serwery"][gid]["logi"]; opcjonalnie kopia na kanał-dziennik (log_kanal, log_wszystko).
Usunięte wiadomości: treść znana tylko dla wiadomości z pamięci bota (wysłanych po jego starcie).
"""
from __future__ import annotations

import logging

import nextcord

from homeassistant.util import dt as dt_util

_LOGGER = logging.getLogger(__name__)
MAX = 1000
RODZAJE = {
    "wejscie": ("👋", "dołączył(a)", 0x2E9E57), "wyjscie": ("🚪", "wyszedł/wyszła", 0x8E8E8E),
    "ban": ("🔨", "ban", 0xC0392B), "unban": ("🕊️", "odbanowany", 0x27AE60),
    "usunieta": ("🗑️", "usunięta wiadomość", 0xE67E22), "edytowana": ("✏️", "edytowana wiadomość", 0xF1C40F),
    "rangi": ("🏷️", "zmiana rang", 0x5865F2), "nick": ("📝", "zmiana nicku", 0x5865F2),
    "wyciszenie": ("🔇", "wyciszenie", 0xC0392B), "glos": ("🔊", "kanał głosowy", 0x3498DB),
    "kanal": ("📁", "kanał", 0x95A5A6), "zaproszenie": ("📨", "zaproszenie", 0x9B59B6), "ochrona": ("🛡️", "ochrona", 0xE74C3C), "regulamin": ("📜", "regulamin", 0xE67E22),
}
ZAPR: dict[int, dict[str, dict]] = {}  # gid -> kod -> {uses, od, od_id, kanal, max}


async def _odswiez_zaproszenia(g: nextcord.Guild) -> dict[str, dict]:
    stan: dict[str, dict] = {}
    try:
        for i in await g.invites():
            stan[i.code] = {"uses": i.uses or 0, "od": i.inviter.display_name if i.inviter else "?",
                            "od_id": str(i.inviter.id) if i.inviter else "", "kanal": getattr(i.channel, "name", ""), "max": i.max_uses or 0}
    except nextcord.HTTPException as err:
        _LOGGER.debug("Zaproszenia %s: %s", g.name, err)
        return ZAPR.get(g.id, {})
    try:
        v = await g.vanity_invite()
        if v:
            stan["vanity:" + v.code] = {"uses": v.uses or 0, "od": "własny adres serwera", "od_id": "", "kanal": "", "max": 0}
    except nextcord.HTTPException:
        pass
    return stan


async def ktory_link(g: nextcord.Guild) -> dict | None:
    """Porównuje liczniki użyć sprzed i po dołączeniu – zwraca użyte zaproszenie."""
    stare = ZAPR.get(g.id, {})
    nowe = await _odswiez_zaproszenia(g)
    ZAPR[g.id] = nowe
    for kod, n in nowe.items():
        if n["uses"] > stare.get(kod, {}).get("uses", 0):
            return {"kod": kod, **n}
    # jednorazowe zaproszenie znika po użyciu
    znikniete = [(k, v) for k, v in stare.items() if k not in nowe and (v["max"] == 0 or v["uses"] + 1 >= v["max"])]
    if len(znikniete) == 1:
        return {"kod": znikniete[0][0], **znikniete[0][1]}
    return None


def _ok(bot, g) -> bool:
    return g is not None and str(g.id) in bot.dane["serwery"] and not bot.serwer(g.id).get("logi_wyl")


async def zapisz(bot, g: nextcord.Guild, rodzaj: str, kto, opis: str, kanal: str = "", przed: str = "", po: str = "") -> None:
    if not _ok(bot, g):
        return
    dane = bot.serwer(g.id)
    wpis = {"t": dt_util.now().isoformat(timespec="seconds"), "r": rodzaj,
            "kto": getattr(kto, "display_name", None) or str(kto or "?"), "kto_id": str(getattr(kto, "id", "") or ""),
            "opis": opis[:300], "kanal": kanal[:100]}
    if przed:
        wpis["przed"] = przed[:1000]
    if po:
        wpis["po"] = po[:1000]
    dane.setdefault("logi", []).insert(0, wpis)
    del dane["logi"][MAX:]
    bot.store.async_delay_save(lambda: bot.dane, 15)  # dużo zdarzeń (np. kanały głosowe) – zapis zbiorczy co 15 s
    cel = (dane.get("log_kanaly") or {}).get(rodzaj) or (dane.get("log_kanal") if dane.get("log_wszystko") else None)
    if cel:
        lk = g.get_channel(int(cel))
        if isinstance(lk, nextcord.TextChannel):
            ik, nazwa, kolor = RODZAJE.get(rodzaj, ("•", rodzaj, 0x777777))
            e = nextcord.Embed(color=kolor, description=f"{ik} **{wpis['kto']}** – {opis}" + (f" · #{kanal}" if kanal else ""))
            if przed:
                e.add_field(name="Przed" if po else "Treść", value=przed[:1000] or "—", inline=False)
            if po:
                e.add_field(name="Po", value=po[:1000], inline=False)
            e.timestamp = dt_util.utcnow()
            try:
                await lk.send(embed=e, allowed_mentions=nextcord.AllowedMentions.none())
            except nextcord.HTTPException:
                pass


def rejestruj(c: nextcord.Client, bot) -> None:
    async def wejscie(m: nextcord.Member):
        wiek = (dt_util.utcnow() - m.created_at).days
        z = await ktory_link(m.guild)
        if z:
            skad = f" z linku discord.gg/{z['kod'].replace('vanity:', '')} od {z['od']}" + (f" (#{z['kanal']})" if z["kanal"] else "")
            if z.get("od_id"):
                rk = bot.serwer(m.guild.id).setdefault("zaproszenia_ranking", {})
                r = rk.setdefault(z["od_id"], {"nazwa": z["od"], "ile": 0})
                r["nazwa"], r["ile"] = z["od"], r["ile"] + 1
        else:
            skad = " (nie wiem z którego linku – bot nie widzi zaproszeń albo link był z innej strony)"
        await zapisz(bot, m.guild, "wejscie", m, f"dołączył(a){skad} · konto ma {wiek} dni" + (" ⚠️ nowe konto" if wiek < 7 else ""))
        if z and _ok(bot, m.guild) and bot.serwer(m.guild.id).get("logi"):
            ost = bot.serwer(m.guild.id)["logi"][0]
            ost.update({"zapr_kod": z["kod"].replace("vanity:", ""), "zapr_od": z["od"], "zapr_od_id": z.get("od_id", "")})

    async def wyjscie(m: nextcord.Member):
        await zapisz(bot, m.guild, "wyjscie", m, "opuścił(a) serwer (albo został(a) wyrzucony/a)")

    async def ban(g: nextcord.Guild, u):
        await zapisz(bot, g, "ban", u, "dostał(a) bana")

    async def unban(g: nextcord.Guild, u):
        await zapisz(bot, g, "unban", u, "odbanowany/a")

    async def usunieta(msg: nextcord.Message):
        if msg.author.bot or not msg.guild:
            return
        zal = f" + {len(msg.attachments)} załącznik(ów)" if msg.attachments else ""
        await zapisz(bot, msg.guild, "usunieta", msg.author, "usunięta wiadomość" + zal, getattr(msg.channel, "name", ""), msg.content or "(bez tekstu)")

    async def edytowana(przed: nextcord.Message, po: nextcord.Message):
        if po.author.bot or not po.guild or przed.content == po.content:
            return
        await zapisz(bot, po.guild, "edytowana", po.author, "edytowana wiadomość", getattr(po.channel, "name", ""), przed.content or "—", po.content or "—")

    async def czlonek(przed: nextcord.Member, po: nextcord.Member):
        g = po.guild
        dodane = [r.name for r in po.roles if r not in przed.roles]
        zabrane = [r.name for r in przed.roles if r not in po.roles]
        if dodane or zabrane:
            await zapisz(bot, g, "rangi", po, " ".join([f"+{x}" for x in dodane] + [f"−{x}" for x in zabrane]))
        if przed.nick != po.nick:
            await zapisz(bot, g, "nick", po, f"nick: {przed.nick or przed.name} → {po.nick or po.name}")
        t1, t2 = getattr(przed, "communication_disabled_until", None), getattr(po, "communication_disabled_until", None)
        if t1 != t2:
            await zapisz(bot, g, "wyciszenie", po, f"wyciszony/a do {dt_util.as_local(t2).strftime('%d.%m %H:%M')}" if t2 else "wyciszenie zdjęte")

    async def glos(m: nextcord.Member, przed: nextcord.VoiceState, po: nextcord.VoiceState):
        if m.bot or przed.channel == po.channel:
            return
        if po.channel and not przed.channel:
            await zapisz(bot, m.guild, "glos", m, "wszedł/weszła na kanał głosowy", po.channel.name)
        elif przed.channel and not po.channel:
            await zapisz(bot, m.guild, "glos", m, "wyszedł/wyszła z kanału głosowego", przed.channel.name)
        else:
            await zapisz(bot, m.guild, "glos", m, f"przeszedł/przeszła: {przed.channel.name} → {po.channel.name}", po.channel.name)

    async def kanal_nowy(ch):
        await zapisz(bot, ch.guild, "kanal", "—", f"utworzono kanał {ch.name}", ch.name)

    async def kanal_usuniety(ch):
        await zapisz(bot, ch.guild, "kanal", "—", f"usunięto kanał {ch.name}", ch.name)

    async def dm(msg: nextcord.Message):
        if msg.guild is not None or msg.author.bot or not isinstance(msg.channel, nextcord.DMChannel):
            return
        wlasc = getattr(bot, "wlasciciele", set())
        wpis = {"t": dt_util.now().isoformat(timespec="seconds"), "kto": msg.author.display_name, "login": str(msg.author),
                "kto_id": str(msg.author.id), "awatar": msg.author.display_avatar.url, "tresc": (msg.content or "")[:2000],
                "zal": [a.url for a in msg.attachments][:5], "wlasciciel": msg.author.id in wlasc}
        skr = bot.dane.setdefault("dm_skrzynka", [])
        skr.insert(0, wpis)
        del skr[300:]
        bot.store.async_delay_save(lambda: bot.dane, 10)
        if msg.author.id in wlasc or bot.dane.get("dm_przekazuj") is False:
            return
        wspolne = [g.name for g in c.guilds if g.get_member(msg.author.id)]
        e = nextcord.Embed(color=0x5865F2, description=(msg.content or "*(bez tekstu)*")[:4000], timestamp=dt_util.utcnow())
        e.set_author(name=f"📬 {msg.author.display_name} (@{msg.author}) napisał(a) do bota", icon_url=msg.author.display_avatar.url)
        e.add_field(name="ID", value=str(msg.author.id))
        e.add_field(name="Wspólne serwery", value=", ".join(wspolne)[:1000] or "—")
        if msg.attachments:
            e.add_field(name="Załączniki", value="\n".join(a.url for a in msg.attachments)[:1000], inline=False)
        e.set_footer(text="Odpowiesz w panelu → 📬 Skrzynka")
        for uid in wlasc:
            try:
                u = c.get_user(uid) or await c.fetch_user(uid)
                await u.send(embed=e)
            except nextcord.HTTPException:
                pass

    async def start():
        for g in c.guilds:
            ZAPR[g.id] = await _odswiez_zaproszenia(g)

    async def zapr_nowe(i: nextcord.Invite):
        if i.guild and isinstance(i.guild, nextcord.Guild):
            ZAPR.setdefault(i.guild.id, {})[i.code] = {"uses": i.uses or 0, "od": i.inviter.display_name if i.inviter else "?",
                                                       "od_id": str(i.inviter.id) if i.inviter else "", "kanal": getattr(i.channel, "name", ""),
                                                       "max": i.max_uses or 0}
            await zapisz(bot, i.guild, "zaproszenie", i.inviter or "?", f"utworzył(a) zaproszenie discord.gg/{i.code}"
                         + (f" (max {i.max_uses} użyć)" if i.max_uses else "") + (f", wygasa za {i.max_age // 3600} h" if i.max_age else ""),
                         getattr(i.channel, "name", ""))

    async def zapr_usuniete(i: nextcord.Invite):
        if i.guild and isinstance(i.guild, nextcord.Guild):
            ZAPR.get(i.guild.id, {}).pop(i.code, None)

    for f, n in ((dm, "on_message"), (start, "on_ready"), (zapr_nowe, "on_invite_create"), (zapr_usuniete, "on_invite_delete"), (wejscie, "on_member_join"), (wyjscie, "on_member_remove"), (ban, "on_member_ban"), (unban, "on_member_unban"),
                 (usunieta, "on_message_delete"), (edytowana, "on_message_edit"), (czlonek, "on_member_update"),
                 (glos, "on_voice_state_update"), (kanal_nowy, "on_guild_channel_create"), (kanal_usuniety, "on_guild_channel_delete")):
        c.add_listener(f, n)
