"""Sugestie i self-role.

Sugestie: wiadomość na kanale sugestii → bot zamienia ją w kartę „💡 Sugestia #N” z głosowaniem 👍/👎 (przyciski, 1 głos na osobę),
wątkiem do dyskusji i przyciskami dla administracji (✅ przyjmij / ❌ odrzuć). Autor dostaje PV o decyzji.

Self-role: wiadomość z przyciskami – klik dodaje/zdejmuje rangę (tylko rangi wybrane w panelu, poniżej rangi bota).
"""
from __future__ import annotations

import logging

import nextcord

from homeassistant.util import dt as dt_util

_LOGGER = logging.getLogger(__name__)
STAN = {"nowa": ("🕒 Czeka na decyzję", 0xF1C40F), "tak": ("✅ Przyjęta", 0x2ECC71), "nie": ("❌ Odrzucona", 0xE74C3C)}


def _kanal_sugestii(bot, g: nextcord.Guild) -> nextcord.TextChannel | None:
    dn = bot.serwer(g.id)
    if "sugestie_kanal" not in dn:  # pierwszy raz: znajdź kanał „sugestie”
        ch = next((c for c in g.text_channels if "sugesti" in c.name.lower() or "suggest" in c.name.lower()), None)
        dn["sugestie_kanal"] = ch.id if ch else None
    ch = g.get_channel(int(dn.get("sugestie_kanal") or 0))
    return ch if isinstance(ch, nextcord.TextChannel) else None


def _pasek(za: int, przeciw: int) -> str:
    raz = za + przeciw
    p = round(100 * za / raz) if raz else 50
    return f"`{'🟩' * (p // 10)}{'🟥' * (10 - p // 10)}` **{p}%** za"


def _embed(s: dict, autor: nextcord.abc.User | None) -> nextcord.Embed:
    st, kol = STAN[s.get("stan", "nowa")]
    e = nextcord.Embed(title=f"💡 Sugestia #{s['nr']}", description=s["tresc"][:3500], color=kol)
    if autor:
        e.set_author(name=autor.display_name, icon_url=autor.display_avatar.url)
    else:
        e.set_author(name=s.get("autor_nazwa", "?"))
    za, przeciw = len(s.get("za", [])), len(s.get("przeciw", []))
    e.add_field(name="Głosy", value=f"👍 **{za}** · 👎 **{przeciw}**\n{_pasek(za, przeciw)}", inline=True)
    e.add_field(name="Status", value=st + (f"\n> {s['powod']}" if s.get("powod") else ""), inline=True)
    e.set_footer(text="Zagłosuj przyciskiem · dyskusja w wątku poniżej 👇")
    e.timestamp = dt_util.parse_datetime(s["t"]) if s.get("t") else None
    return e


def _view(s: dict, mid: int) -> nextcord.ui.View:
    v = nextcord.ui.View(timeout=None, auto_defer=False)
    otwarta = s.get("stan", "nowa") == "nowa"
    v.add_item(nextcord.ui.Button(emoji="👍", label=str(len(s.get("za", []))), style=nextcord.ButtonStyle.success, custom_id=f"sg:za:{mid}", disabled=not otwarta))
    v.add_item(nextcord.ui.Button(emoji="👎", label=str(len(s.get("przeciw", []))), style=nextcord.ButtonStyle.danger, custom_id=f"sg:przeciw:{mid}", disabled=not otwarta))
    if otwarta:
        v.add_item(nextcord.ui.Button(emoji="✅", label="Przyjmij", style=nextcord.ButtonStyle.secondary, custom_id=f"sg:tak:{mid}"))
        v.add_item(nextcord.ui.Button(emoji="❌", label="Odrzuć", style=nextcord.ButtonStyle.secondary, custom_id=f"sg:nie:{mid}"))
    return v


def _admin(bot, m) -> bool:
    p = getattr(m, "guild_permissions", None)
    return bot.wolno(m.id) or bool(p and (p.administrator or p.manage_guild or p.manage_messages))


def _view_role(bot, g: nextcord.Guild) -> nextcord.ui.View:
    v = nextcord.ui.View(timeout=None, auto_defer=False)
    for r in (bot.serwer(g.id).get("self_role") or {}).get("role", [])[:25]:
        rola = g.get_role(int(r["id"]))
        if rola:
            v.add_item(nextcord.ui.Button(label=(r.get("nazwa") or rola.name)[:80], emoji=r.get("emoji") or None,
                                          style=nextcord.ButtonStyle.secondary, custom_id=f"sr:{rola.id}"))
    return v


async def wyslij_role(bot, g: nextcord.Guild, kanal_id: int, role: list[dict], tytul: str, opis: str) -> None:
    ch = g.get_channel(int(kanal_id))
    if not isinstance(ch, nextcord.TextChannel):
        raise ValueError("Wybierz kanał tekstowy")
    sr = bot.serwer(g.id).setdefault("self_role", {})
    sr.update(role=role, kanal=ch.id, tytul=tytul, opis=opis)
    linie = []
    for r in role:
        rola = g.get_role(int(r["id"]))
        if rola:
            linie.append(f"{r.get('emoji') or '•'} {rola.mention}" + (f" – {r['opis']}" if r.get("opis") else ""))
    e = nextcord.Embed(title=tytul or "🎭 Wybierz swoje rangi", color=0x9B59B6,
                       description=(opis or "Kliknij przycisk, żeby **dodać** rangę. Kliknij jeszcze raz, żeby ją **zdjąć**.") + "\n\n" + "\n".join(linie))
    if g.icon:
        e.set_thumbnail(url=g.icon.url)
    v = _view_role(bot, g)
    stara = None
    if sr.get("wiadomosc"):
        try:
            stara = await ch.fetch_message(int(sr["wiadomosc"]))
        except nextcord.HTTPException:
            stara = None
    if stara:
        await stara.edit(embed=e, view=v)
    else:
        stara = await ch.send(embed=e, view=v)
    sr["wiadomosc"] = stara.id
    await bot.zapisz()


def rejestruj(c: nextcord.Client, bot) -> None:
    async def _msg(msg: nextcord.Message) -> None:
        if msg.author.bot or not msg.guild or msg.type != nextcord.MessageType.default:
            return
        ch = _kanal_sugestii(bot, msg.guild)
        if not ch or msg.channel.id != ch.id or not msg.content.strip():
            return
        if _admin(bot, msg.author) and msg.content.startswith("!"):
            return  # admin może napisać zwykłą wiadomość zaczynając od „!”
        dn = bot.serwer(msg.guild.id)
        dn["sugestie_nr"] = dn.get("sugestie_nr", 0) + 1
        s = {"nr": dn["sugestie_nr"], "tresc": msg.content, "autor": msg.author.id, "autor_nazwa": msg.author.display_name,
             "t": dt_util.now().isoformat(timespec="seconds"), "za": [], "przeciw": [], "stan": "nowa"}
        try:
            await msg.delete()
        except nextcord.HTTPException:
            pass
        nowa = await ch.send(embed=_embed(s, msg.author), view=nextcord.ui.View())
        await nowa.edit(view=_view(s, nowa.id))
        dn.setdefault("sugestie", {})[str(nowa.id)] = s
        if len(dn["sugestie"]) > 300:
            for k in list(dn["sugestie"])[:-300]:
                dn["sugestie"].pop(k, None)
        try:
            await nowa.create_thread(name=f"💬 Sugestia #{s['nr']} – dyskusja", auto_archive_duration=10080)
        except nextcord.HTTPException:
            pass
        await bot.zapisz()

    async def _klik(inter: nextcord.Interaction) -> None:
        if inter.type != nextcord.InteractionType.component or not inter.guild:
            return
        cid = (inter.data or {}).get("custom_id", "")
        g, u = inter.guild, inter.user
        if cid.startswith("sr:"):
            rola = g.get_role(int(cid[3:]))
            dozwolone = {str(r["id"]) for r in (bot.serwer(g.id).get("self_role") or {}).get("role", [])}
            if not rola or str(rola.id) not in dozwolone:
                return await inter.response.send_message("Ta ranga nie jest już dostępna.", ephemeral=True)
            try:
                if rola in u.roles:
                    await u.remove_roles(rola, reason="Self-role")
                    await inter.response.send_message(f"➖ Zdjęto rangę {rola.mention}", ephemeral=True)
                else:
                    await u.add_roles(rola, reason="Self-role")
                    await inter.response.send_message(f"➕ Masz rangę {rola.mention} 🎉", ephemeral=True)
            except nextcord.Forbidden:
                await inter.response.send_message("⚠️ Nie mogę nadać tej rangi – moja rola musi być wyżej. Daj znać administracji.", ephemeral=True)
            return
        if not cid.startswith("sg:"):
            return
        _, co, mid = cid.split(":", 2)
        s = (bot.serwer(g.id).get("sugestie") or {}).get(mid)
        if not s:
            return await inter.response.send_message("Nie znalazłem tej sugestii.", ephemeral=True)
        if co in ("za", "przeciw"):
            if s.get("stan", "nowa") != "nowa":
                return await inter.response.send_message("Głosowanie zakończone.", ephemeral=True)
            inne = "przeciw" if co == "za" else "za"
            if u.id in s[co]:
                s[co].remove(u.id)
                info = "Cofnięto głos."
            else:
                s[co].append(u.id)
                if u.id in s[inne]:
                    s[inne].remove(u.id)
                info = "Zagłosowano 👍" if co == "za" else "Zagłosowano 👎"
            autor = g.get_member(s["autor"])
            await inter.response.edit_message(embed=_embed(s, autor), view=_view(s, int(mid)))
            await inter.followup.send(info, ephemeral=True)
            bot.store.async_delay_save(lambda: bot.dane, 10)
            return
        if not _admin(bot, u):
            return await inter.response.send_message("🔒 Decyzję podejmuje administracja.", ephemeral=True)
        modal = nextcord.ui.Modal("Decyzja" + (" – przyjęcie" if co == "tak" else " – odrzucenie"), auto_defer=False)
        pole = nextcord.ui.TextInput(label="Komentarz (opcjonalnie)", required=False, max_length=300, style=nextcord.TextInputStyle.paragraph)
        modal.add_item(pole)

        async def _zatwierdz(i2: nextcord.Interaction) -> None:
            s["stan"] = co
            s["powod"] = (pole.value or "").strip() + f" – {u.display_name}"
            autor = g.get_member(s["autor"])
            await i2.response.edit_message(embed=_embed(s, autor), view=_view(s, int(mid)))
            await bot.zapisz()
            if autor:
                try:
                    await autor.send(f"💡 Twoja sugestia #{s['nr']} na **{g.name}** została "
                                     f"{'**przyjęta** ✅' if co == 'tak' else '**odrzucona** ❌'}." + (f"\n> {pole.value}" if pole.value else ""))
                except nextcord.HTTPException:
                    pass

        modal.callback = _zatwierdz
        await inter.response.send_modal(modal)

    c.add_listener(_msg, "on_message")
    c.add_listener(_klik, "on_interaction")
