"""Kanały głosowe na żądanie („➕ Stwórz kanał”: wchodzisz → bot robi Twój kanał i Cię przenosi, pusty znika),
komenda /kanal dla właściciela takiego kanału, kanał-licznik „👥 Osoby: N” oraz statystyki wejść i wyjść.
"""
from __future__ import annotations

import asyncio
import logging
import time

import nextcord

_LOGGER = logging.getLogger(__name__)
OSTATNIO: dict[tuple[int, int], float] = {}


def ust(bot, gid: int) -> dict:
    u = bot.serwer(gid).setdefault("kanaly_tmp", {})
    u.setdefault("wl", False)
    u.setdefault("kanal", None)  # kanał-wejście „➕ Stwórz kanał”
    u.setdefault("nazwa", "🔊 {nick}")
    u.setdefault("limit", 0)
    u.setdefault("aktywne", {})  # {id kanału: id właściciela}
    return u


def licz(bot, gid: int) -> dict:
    u = bot.serwer(gid).setdefault("licznik_osob", {})
    u.setdefault("kanal", None)
    u.setdefault("wzor", "👥 Osoby: {ile}")
    u.setdefault("ostatnio", "")
    return u


def _ile(g: nextcord.Guild) -> int:
    ludzie = [m for m in g.members if not m.bot]
    return len(ludzie) if ludzie else (g.member_count or 0)


async def odswiez_licznik(bot, g: nextcord.Guild, wymus: bool = False) -> None:
    u = licz(bot, g.id)
    ch = g.get_channel(int(u.get("kanal") or 0))
    if not ch:
        return
    nazwa = (u.get("wzor") or "👥 Osoby: {ile}").replace("{ile}", str(_ile(g)))[:100]
    if nazwa != ch.name or wymus:
        try:
            await ch.edit(name=nazwa, reason="Licznik osób")
        except nextcord.HTTPException as err:
            _LOGGER.warning("Licznik osób: %s", err)


async def _nowy(bot, m: nextcord.Member, wejscie: nextcord.VoiceChannel) -> None:
    g = m.guild
    u = ust(bot, g.id)
    k = (g.id, m.id)
    if time.time() - OSTATNIO.get(k, 0) < 10:  # ktoś skacze w kółko – nie twórz 20 kanałów
        return
    OSTATNIO[k] = time.time()
    # ma już swój pusty/aktywny kanał? przenieś tam
    for cid, wl in u["aktywne"].items():
        if wl == m.id and (ch := g.get_channel(int(cid))):
            try:
                await m.move_to(ch)
            except nextcord.HTTPException:
                pass
            return
    nadpisania = dict(wejscie.category.overwrites) if wejscie.category else {}
    nadpisania[m] = nextcord.PermissionOverwrite(connect=True, speak=True, manage_channels=True, move_members=True, mute_members=True)
    nadpisania[g.me] = nextcord.PermissionOverwrite(view_channel=True, connect=True, manage_channels=True, move_members=True)
    nazwa = (u.get("nazwa") or "🔊 {nick}").replace("{nick}", m.display_name)[:100]
    try:
        ch = await g.create_voice_channel(nazwa, category=wejscie.category, overwrites=nadpisania, user_limit=int(u.get("limit") or 0),
                                          bitrate=int(min(wejscie.bitrate, g.bitrate_limit)), reason=f"Kanał na żądanie dla {m}")
        u["aktywne"][str(ch.id)] = m.id
        bot.store.async_delay_save(lambda: bot.dane, 5)
        await m.move_to(ch)
    except nextcord.Forbidden:
        _LOGGER.warning("Kanały na żądanie: bot potrzebuje uprawnień „Zarządzanie kanałami” i „Przenoszenie członków”")
    except nextcord.HTTPException as err:
        _LOGGER.warning("Kanały na żądanie: %s", err)


async def _sprzataj(bot, g: nextcord.Guild) -> None:
    u = ust(bot, g.id)
    for cid in list(u["aktywne"]):
        ch = g.get_channel(int(cid))
        if ch is None:
            u["aktywne"].pop(cid, None)
        elif not ch.members:
            try:
                await ch.delete(reason="Pusty kanał na żądanie")
            except nextcord.NotFound:
                pass
            except nextcord.HTTPException as err:
                _LOGGER.warning("Usuwanie kanału %s: %s", ch, err)
                continue
            u["aktywne"].pop(cid, None)
    bot.store.async_delay_save(lambda: bot.dane, 5)


async def _petla(bot) -> None:
    c = bot.client
    while not c.is_closed():
        for g in list(c.guilds):
            try:
                await odswiez_licznik(bot, g)
                await _sprzataj(bot, g)
            except Exception:  # noqa: BLE001
                _LOGGER.exception("Kanały (%s)", g)
        await asyncio.sleep(600)  # Discord pozwala zmienić nazwę kanału 2× na 10 minut


async def panel(bot, g: nextcord.Guild, akcja: str, d: dict):
    u, lz = ust(bot, g.id), licz(bot, g.id)
    if akcja == "kanaly":
        ja = g.me.guild_permissions
        return {"wl": u["wl"], "kanal": str(u.get("kanal") or ""), "nazwa": u.get("nazwa") or "🔊 {nick}", "limit": u.get("limit") or 0,
                "aktywne": [{"id": cid, "nazwa": getattr(g.get_channel(int(cid)), "name", "?"), "ludzie": len(getattr(g.get_channel(int(cid)), "members", [])),
                             "wlasciciel": getattr(g.get_member(int(w)), "display_name", str(w))} for cid, w in u["aktywne"].items()],
                "licznik": {"kanal": str(lz.get("kanal") or ""), "wzor": lz.get("wzor"), "ile": _ile(g)},
                "uprawnienia": {"kanaly": ja.manage_channels, "przenoszenie": ja.move_members}}
    if akcja == "kanaly_ust":
        nazwa = str(d.get("nazwa") or "🔊 {nick}").strip()[:90]
        u.update({"wl": bool(d.get("wl")), "kanal": int(d.get("kanal") or 0) or None, "nazwa": nazwa or "🔊 {nick}",
                  "limit": max(0, min(99, int(d.get("limit") or 0)))})
        lz["kanal"] = int(d.get("licznik_kanal") or 0) or None
        lz["wzor"] = (str(d.get("licznik_wzor") or "").strip()[:90] or "👥 Osoby: {ile}")
        if "{ile}" not in lz["wzor"]:
            raise ValueError("Wzór licznika musi mieć {ile}")
        await bot.zapisz()
        await odswiez_licznik(bot, g)
        return True
    if akcja == "kanaly_utworz":  # gotowy kanał-wejście w nowej albo wybranej kategorii
        kat = g.get_channel(int(d.get("kategoria") or 0))
        if not isinstance(kat, nextcord.CategoryChannel):
            kat = await g.create_category("🔊 Kanały prywatne", reason="Kanały na żądanie")
        ch = await g.create_voice_channel("➕ Stwórz kanał", category=kat, reason="Kanały na żądanie")
        u.update({"wl": True, "kanal": ch.id})
        await bot.zapisz()
        return {"kanal": str(ch.id)}
    if akcja == "licznik_utworz":
        nadp = {g.default_role: nextcord.PermissionOverwrite(connect=False, view_channel=True),
                g.me: nextcord.PermissionOverwrite(connect=True, manage_channels=True, view_channel=True)}
        ch = await g.create_voice_channel((lz.get("wzor") or "👥 Osoby: {ile}").replace("{ile}", str(_ile(g))), overwrites=nadp, position=0,
                                          reason="Licznik osób")
        lz["kanal"] = ch.id
        await bot.zapisz()
        return {"kanal": str(ch.id)}
    if akcja == "kanaly_sprzataj":
        await _sprzataj(bot, g)
        return True
    raise ValueError("Nieznana akcja")


def rejestruj(c: nextcord.Client, bot) -> None:
    stan = {"start": False}

    async def _gotowy() -> None:
        if not stan["start"]:
            stan["start"] = True
            c.loop.create_task(_petla(bot))

    async def _glos(m: nextcord.Member, przed: nextcord.VoiceState, po: nextcord.VoiceState) -> None:
        if m.bot:
            return
        u = ust(bot, m.guild.id)
        try:
            if u["wl"] and po.channel and po.channel.id == u.get("kanal") and (not przed.channel or przed.channel.id != po.channel.id):
                await _nowy(bot, m, po.channel)
            if przed.channel and str(przed.channel.id) in u["aktywne"] and not przed.channel.members:
                await przed.channel.delete(reason="Pusty kanał na żądanie")
                u["aktywne"].pop(str(przed.channel.id), None)
                bot.store.async_delay_save(lambda: bot.dane, 5)
        except nextcord.NotFound:
            u["aktywne"].pop(str(getattr(przed.channel, "id", "")), None)
        except nextcord.HTTPException as err:
            _LOGGER.warning("Kanały na żądanie: %s", err)

    async def _wejscie(m: nextcord.Member) -> None:
        from .poziomy import dzien_stat

        if not m.bot:
            dzien_stat(bot, m.guild.id, "j")

    async def _wyjscie(m: nextcord.Member) -> None:
        from .poziomy import dzien_stat

        if not m.bot:
            dzien_stat(bot, m.guild.id, "o")

    def _moj(inter: nextcord.Interaction) -> nextcord.VoiceChannel | None:
        v = getattr(inter.user, "voice", None)
        ch = v.channel if v else None
        if ch and ust(bot, inter.guild.id)["aktywne"].get(str(ch.id)) == inter.user.id:
            return ch
        return None

    @c.slash_command(name="kanal", description="Zarządzaj swoim kanałem głosowym (z „➕ Stwórz kanał”)", contexts=[nextcord.InteractionContextType.guild])
    async def kanal(inter: nextcord.Interaction):
        pass

    async def _zmien(inter: nextcord.Interaction, info: str, **zmiany) -> None:
        ch = _moj(inter)
        if not ch:
            return await inter.response.send_message("🔊 Musisz siedzieć na **swoim** kanale zrobionym przez „➕ Stwórz kanał”.", ephemeral=True)
        try:
            if "zamknij" in zmiany:
                await ch.set_permissions(inter.guild.default_role, connect=not zmiany.pop("zamknij"))
            if zmiany:
                await ch.edit(**zmiany)
        except nextcord.HTTPException as err:
            return await inter.response.send_message(f"⚠️ Nie wyszło: {err}", ephemeral=True)
        await inter.response.send_message(info, ephemeral=True)

    @kanal.subcommand(name="nazwa", description="Zmień nazwę swojego kanału")
    async def k_nazwa(inter: nextcord.Interaction, nazwa: str = nextcord.SlashOption(description="Nowa nazwa", max_length=90)):
        await _zmien(inter, f"✏️ Nowa nazwa: **{nazwa}**", name=nazwa)

    @kanal.subcommand(name="limit", description="Ile osób może wejść (0 = bez limitu)")
    async def k_limit(inter: nextcord.Interaction, ile: int = nextcord.SlashOption(description="0–99", min_value=0, max_value=99)):
        await _zmien(inter, f"👥 Limit: **{ile or 'bez limitu'}**", user_limit=ile)

    @kanal.subcommand(name="zamknij", description="Nikt nowy nie wejdzie (obecni zostają)")
    async def k_zamknij(inter: nextcord.Interaction):
        await _zmien(inter, "🔒 Kanał zamknięty.", zamknij=True)

    @kanal.subcommand(name="otworz", description="Każdy może znowu wejść")
    async def k_otworz(inter: nextcord.Interaction):
        await _zmien(inter, "🔓 Kanał otwarty.", zamknij=False)

    @kanal.subcommand(name="oddaj", description="Oddaj swój kanał komuś, kto na nim siedzi")
    async def k_oddaj(inter: nextcord.Interaction, kto: nextcord.Member = nextcord.SlashOption(name="osoba", description="Nowy właściciel")):
        ch = _moj(inter)
        if not ch or kto not in ch.members or kto.bot:
            return await inter.response.send_message("🔊 Ta osoba musi siedzieć na Twoim kanale.", ephemeral=True)
        ust(bot, inter.guild.id)["aktywne"][str(ch.id)] = kto.id
        try:
            await ch.set_permissions(kto, connect=True, speak=True, manage_channels=True, move_members=True, mute_members=True)
            await ch.set_permissions(inter.user, overwrite=None)
        except nextcord.HTTPException:
            pass
        await bot.zapisz()
        await inter.response.send_message(f"👑 Kanał należy teraz do **{kto.display_name}**.", ephemeral=True)

    c.add_listener(_gotowy, "on_ready")
    c.add_listener(_glos, "on_voice_state_update")
    c.add_listener(_wejscie, "on_member_join")
    c.add_listener(_wyjscie, "on_member_remove")
