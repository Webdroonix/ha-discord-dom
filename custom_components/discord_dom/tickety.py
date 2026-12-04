"""Tickety (zgłoszenia do administracji).

Wiadomość z przyciskiem „🎫 Otwórz zgłoszenie” → okienko z tematem → prywatny kanał widoczny tylko dla autora,
rangi wsparcia i administracji. W kanale: 🙋 Przejmij (administracja), 🔒 Zamknij.
Po zamknięciu zapis rozmowy (.txt) trafia na kanał logów („tickety” albo ogólny) i na PV autora, kanał znika po 5 s.
"""
from __future__ import annotations

import asyncio
import io
import logging

import nextcord

from homeassistant.util import dt as dt_util

_LOGGER = logging.getLogger(__name__)
KOLOR = 0x5865F2


def ust(bot, gid: int) -> dict:
    return bot.serwer(gid).setdefault("tickety", {})


def _admin(bot, m) -> bool:
    p = getattr(m, "guild_permissions", None)
    return bot.wolno(m.id) or bool(p and (p.administrator or p.manage_guild or p.manage_channels))


def _wsparcie(bot, g: nextcord.Guild, m) -> bool:
    if _admin(bot, m):
        return True
    rid = ust(bot, g.id).get("rola")
    return bool(rid and any(r.id == int(rid) for r in getattr(m, "roles", [])))


def _view_panel() -> nextcord.ui.View:
    v = nextcord.ui.View(timeout=None, auto_defer=False)
    v.add_item(nextcord.ui.Button(emoji="🎫", label="Otwórz zgłoszenie", style=nextcord.ButtonStyle.primary, custom_id="tk:otworz"))
    return v


def _view_ticket(przejety: bool = False) -> nextcord.ui.View:
    v = nextcord.ui.View(timeout=None, auto_defer=False)
    v.add_item(nextcord.ui.Button(emoji="🙋", label="Przejmij", style=nextcord.ButtonStyle.secondary, custom_id="tk:przejmij", disabled=przejety))
    v.add_item(nextcord.ui.Button(emoji="🔒", label="Zamknij", style=nextcord.ButtonStyle.danger, custom_id="tk:zamknij"))
    return v


async def wyslij_panel(bot, g: nextcord.Guild, kanal_id: int, tytul: str = "", opis: str = "") -> None:
    ch = g.get_channel(int(kanal_id))
    if not isinstance(ch, nextcord.TextChannel):
        raise ValueError("Wybierz kanał tekstowy")
    u = ust(bot, g.id)
    e = nextcord.Embed(
        title=tytul or "🎫 Potrzebujesz pomocy?", color=KOLOR,
        description=(opis or "Masz problem, pytanie albo chcesz coś zgłosić administracji?\n"
                     "Kliknij przycisk poniżej – otworzy się **prywatny kanał** widoczny tylko dla Ciebie i administracji.")
        + "\n\n> 📝 Opisz sprawę od razu – szybciej pomożemy.\n> 🚫 Nie otwieraj zgłoszeń dla żartu.")
    if g.icon:
        e.set_thumbnail(url=g.icon.url)
    e.set_footer(text=f"{g.name} · wsparcie")
    stara = None
    if u.get("wiadomosc") and u.get("kanal") == ch.id:
        try:
            stara = await ch.fetch_message(int(u["wiadomosc"]))
        except nextcord.HTTPException:
            stara = None
    if stara:
        await stara.edit(embed=e, view=_view_panel())
    else:
        stara = await ch.send(embed=e, view=_view_panel())
    u.update(kanal=ch.id, wiadomosc=stara.id, tytul=tytul, opis=opis)
    await bot.zapisz()


async def _otworz(bot, inter: nextcord.Interaction, temat: str) -> None:
    g, m = inter.guild, inter.user
    u = ust(bot, g.id)
    otwarte = u.setdefault("otwarte", {})
    for cid, t in otwarte.items():
        if t.get("autor") == m.id and g.get_channel(int(cid)):
            return await inter.response.send_message(f"Masz już otwarte zgłoszenie: <#{cid}> 🙂", ephemeral=True)
    await inter.response.defer(ephemeral=True)
    u["nr"] = u.get("nr", 0) + 1
    nr = u["nr"]
    nadpisz = {
        g.default_role: nextcord.PermissionOverwrite(view_channel=False),
        m: nextcord.PermissionOverwrite(view_channel=True, send_messages=True, attach_files=True, read_message_history=True),
        g.me: nextcord.PermissionOverwrite(view_channel=True, send_messages=True, manage_channels=True, read_message_history=True, embed_links=True, attach_files=True),
    }
    rola = g.get_role(int(u.get("rola") or 0))
    if rola:
        nadpisz[rola] = nextcord.PermissionOverwrite(view_channel=True, send_messages=True, attach_files=True, read_message_history=True)
    kat = g.get_channel(int(u.get("kategoria") or 0))
    if not isinstance(kat, nextcord.CategoryChannel):
        panel = g.get_channel(int(u.get("kanal") or 0))
        kat = panel.category if panel else None
    nazwa = f"🎫┃{nr:04d}-{m.name}"[:90]
    try:
        ch = await g.create_text_channel(nazwa, category=kat, overwrites=nadpisz, topic=f"Zgłoszenie #{nr:04d} · {m} · {temat[:200]}",
                                         reason=f"Ticket #{nr} od {m}")
    except nextcord.HTTPException as err:
        _LOGGER.warning("Ticket: nie mogę utworzyć kanału: %s", err)
        return await inter.followup.send("⚠️ Nie mogę utworzyć kanału – brakuje mi uprawnienia **Zarządzanie kanałami**. Daj znać administracji.", ephemeral=True)
    otwarte[str(ch.id)] = {"nr": nr, "autor": m.id, "autor_nazwa": m.display_name, "temat": temat, "t": dt_util.now().isoformat(timespec="seconds")}
    e = nextcord.Embed(title=f"🎫 Zgłoszenie #{nr:04d}", color=KOLOR, description=f"**Temat:**\n>>> {temat[:1500]}")
    e.set_author(name=m.display_name, icon_url=m.display_avatar.url)
    e.add_field(name="Co dalej?", value="Administracja zaraz się odezwie 💬\nMożesz dorzucić screeny i szczegóły tutaj.", inline=False)
    e.set_footer(text="🔒 Zamknij, gdy sprawa jest załatwiona")
    e.timestamp = dt_util.utcnow()
    ping = m.mention + (f" {rola.mention}" if rola else "")
    await ch.send(ping, embed=e, view=_view_ticket(), allowed_mentions=nextcord.AllowedMentions(users=True, roles=True))
    await bot.zapisz()
    await inter.followup.send(f"✅ Utworzyłam zgłoszenie: {ch.mention}", ephemeral=True)
    await _log(bot, g, nextcord.Embed(title=f"🎫 Otwarte zgłoszenie #{nr:04d}", color=0x2ECC71,
                                      description=f"{m.mention} · {ch.mention}\n> {temat[:500]}"))


def _kanal_logow(bot, g: nextcord.Guild):
    dn = bot.serwer(g.id)
    kid = (dn.get("log_kanaly") or {}).get("tickety") or dn.get("log_kanal")
    ch = g.get_channel(int(kid or 0))
    return ch if isinstance(ch, nextcord.TextChannel) else None


async def _log(bot, g, e: nextcord.Embed, plik: nextcord.File | None = None) -> None:
    ch = _kanal_logow(bot, g)
    if not ch:
        return
    try:
        await ch.send(embed=e, file=plik) if plik else await ch.send(embed=e)
    except nextcord.HTTPException as err:
        _LOGGER.debug("Ticket log: %s", err)


async def _zapis(ch: nextcord.TextChannel, t: dict) -> str:
    linie = [f"Zgłoszenie #{t['nr']:04d} · {ch.guild.name}", f"Autor: {t.get('autor_nazwa')} ({t.get('autor')})",
             f"Temat: {t.get('temat')}", f"Otwarte: {t.get('t')}", "=" * 60]
    async for w in ch.history(limit=1000, oldest_first=True):
        czas = dt_util.as_local(w.created_at).strftime("%Y-%m-%d %H:%M")
        tresc = w.clean_content or ""
        for em in w.embeds:
            tresc += f" [embed: {em.title or ''} {(em.description or '')[:300]}]"
        for a in w.attachments:
            tresc += f" [plik: {a.url}]"
        linie.append(f"[{czas}] {w.author.display_name}: {tresc.strip()}")
    return "\n".join(linie)


async def zamknij(bot, g: nextcord.Guild, ch: nextcord.TextChannel, kto) -> bool:
    otwarte = ust(bot, g.id).setdefault("otwarte", {})
    t = otwarte.get(str(ch.id))
    if not t:
        return False
    tekst = await _zapis(ch, t)
    nazwa = f"ticket-{t['nr']:04d}.txt"
    e = nextcord.Embed(title=f"🔒 Zamknięte zgłoszenie #{t['nr']:04d}", color=0x95A5A6,
                       description=f"**Autor:** <@{t['autor']}>\n**Zamknął/a:** {kto.mention}\n**Temat:** {t.get('temat', '')[:300]}")
    if t.get("przejal"):
        e.add_field(name="Obsługiwał/a", value=f"<@{t['przejal']}>")
    await _log(bot, g, e, nextcord.File(io.BytesIO(tekst.encode()), filename=nazwa))
    autor = g.get_member(int(t["autor"]))
    if autor:
        try:
            em = nextcord.Embed(title=f"🔒 Twoje zgłoszenie #{t['nr']:04d} na {g.name} zostało zamknięte", color=KOLOR,
                                description="Dzięki za kontakt! 💜 Jeśli coś jeszcze – otwórz nowe zgłoszenie.\nW załączniku zapis rozmowy.")
            await autor.send(embed=em, file=nextcord.File(io.BytesIO(tekst.encode()), filename=nazwa))
        except nextcord.HTTPException:
            pass
    otwarte.pop(str(ch.id), None)
    hist = ust(bot, g.id).setdefault("historia", [])
    hist.insert(0, {**t, "zamknal": getattr(kto, "display_name", str(kto)), "koniec": dt_util.now().isoformat(timespec="seconds")})
    del hist[100:]
    await bot.zapisz()
    await asyncio.sleep(5)
    try:
        await ch.delete(reason=f"Ticket #{t['nr']} zamknięty przez {kto}")
    except nextcord.HTTPException as err:
        _LOGGER.warning("Ticket: nie mogę usunąć kanału: %s", err)
    return True


def rejestruj(c: nextcord.Client, bot) -> None:
    async def _klik(inter: nextcord.Interaction) -> None:
        if inter.type != nextcord.InteractionType.component or not inter.guild:
            return
        cid = (inter.data or {}).get("custom_id", "")
        if not cid.startswith("tk:"):
            return
        g, m = inter.guild, inter.user
        if cid == "tk:otworz":
            modal = nextcord.ui.Modal("🎫 Nowe zgłoszenie", auto_defer=False)
            pole = nextcord.ui.TextInput(label="W czym pomóc?", style=nextcord.TextInputStyle.paragraph, min_length=5, max_length=1000,
                                         placeholder="Opisz krótko sprawę…")
            modal.add_item(pole)

            async def _ok(i2: nextcord.Interaction) -> None:
                await _otworz(bot, i2, pole.value.strip())

            modal.callback = _ok
            return await inter.response.send_modal(modal)
        t = (ust(bot, g.id).get("otwarte") or {}).get(str(inter.channel.id))
        if not t:
            return await inter.response.send_message("To zgłoszenie już nie istnieje.", ephemeral=True)
        if cid == "tk:przejmij":
            if not _wsparcie(bot, g, m):
                return await inter.response.send_message("🔒 Zgłoszenie przejmuje administracja.", ephemeral=True)
            t["przejal"] = m.id
            await inter.response.edit_message(view=_view_ticket(True))
            await inter.channel.send(embed=nextcord.Embed(description=f"🙋 {m.mention} zajmie się tym zgłoszeniem.", color=0x2ECC71))
            return await bot.zapisz()
        if cid == "tk:zamknij":
            if m.id != t["autor"] and not _wsparcie(bot, g, m):
                return await inter.response.send_message("🔒 Nie możesz zamknąć tego zgłoszenia.", ephemeral=True)
            await inter.response.send_message(embed=nextcord.Embed(description=f"🔒 {m.mention} zamyka zgłoszenie – kanał zniknie za 5 s. Zapis rozmowy trafi do logów i na PV autora.", color=0x95A5A6))
            await zamknij(bot, g, inter.channel, m)

    async def _usuniety(ch) -> None:  # ktoś ręcznie skasował kanał ticketu
        if getattr(ch, "guild", None) and str(ch.id) in (ust(bot, ch.guild.id).get("otwarte") or {}):
            ust(bot, ch.guild.id)["otwarte"].pop(str(ch.id), None)
            await bot.zapisz()

    @c.slash_command(name="ticket", description="Otwórz zgłoszenie do administracji", contexts=[nextcord.InteractionContextType.guild])
    async def ticket_cmd(inter: nextcord.Interaction,
                         temat: str = nextcord.SlashOption(description="W czym pomóc?", min_length=5, max_length=1000)):
        await _otworz(bot, inter, temat)

    @c.slash_command(name="zamknij", description="Zamknij to zgłoszenie (ticket)", contexts=[nextcord.InteractionContextType.guild])
    async def zamknij_cmd(inter: nextcord.Interaction):
        t = (ust(bot, inter.guild.id).get("otwarte") or {}).get(str(inter.channel.id))
        if not t:
            return await inter.response.send_message("To nie jest kanał zgłoszenia.", ephemeral=True)
        if inter.user.id != t["autor"] and not _wsparcie(bot, inter.guild, inter.user):
            return await inter.response.send_message("🔒 Nie możesz zamknąć tego zgłoszenia.", ephemeral=True)
        await inter.response.send_message("🔒 Zamykam – kanał zniknie za 5 s.")
        await zamknij(bot, inter.guild, inter.channel, inter.user)

    c.add_listener(_klik, "on_interaction")
    c.add_listener(_usuniety, "on_guild_channel_delete")
