"""Konkursy (giveaway): wiadomość z nagrodą, przyciskiem „🎉 Dołącz” i odliczaniem.

Po czasie bot losuje zwycięzców (bez powtórzeń, tylko osoby wciąż na serwerze), ogłasza ich i wysyła PV.
Administracja może zakończyć wcześniej albo wylosować ponownie (przycisk 🔁 / panel).
"""
from __future__ import annotations

import asyncio
from datetime import timedelta
import logging
import random
import re

import nextcord

from homeassistant.util import dt as dt_util

_LOGGER = logging.getLogger(__name__)
KOLOR = 0xE91E63


def czas(tekst: str) -> timedelta | None:
    """„30m”, „2h”, „1d 12h”, „90” (minuty) → timedelta."""
    tekst = (tekst or "").strip().lower().replace(" ", "")
    if tekst.isdigit():
        return timedelta(minutes=int(tekst))
    jedn = {"s": 1, "m": 60, "min": 60, "h": 3600, "g": 3600, "d": 86400, "t": 604800, "w": 604800}
    czesci = re.findall(r"(\d+)(min|s|m|h|g|d|t|w)", tekst)
    if not czesci or "".join(a + b for a, b in czesci) != tekst:
        return None
    return timedelta(seconds=sum(int(a) * jedn[b] for a, b in czesci))


def _lista(bot, gid: int) -> dict:
    return bot.serwer(gid).setdefault("konkursy", {})


def _admin(bot, m) -> bool:
    p = getattr(m, "guild_permissions", None)
    return bot.wolno(m.id) or bool(p and (p.administrator or p.manage_guild or p.manage_messages))


def _embed(k: dict) -> nextcord.Embed:
    koniec = dt_util.parse_datetime(k["koniec"])
    ts = int(koniec.timestamp())
    if k.get("zakonczony"):
        wyg = ", ".join(f"<@{u}>" for u in k.get("wygrani", [])) or "nikt nie dołączył 😢"
        e = nextcord.Embed(title=f"🎉 {k['nagroda']}", color=0x95A5A6,
                           description=(k.get("opis") + "\n\n" if k.get("opis") else "") + f"🏆 **Wygrywa:** {wyg}\n👥 Uczestników: **{len(k['uczestnicy'])}**\n⏰ Zakończony <t:{ts}:R>")
        e.set_footer(text="Konkurs zakończony")
    else:
        e = nextcord.Embed(title=f"🎉 {k['nagroda']}", color=KOLOR,
                           description=(k.get("opis") + "\n\n" if k.get("opis") else "")
                           + f"Kliknij **🎉 Dołącz**, żeby wziąć udział!\n\n⏰ Koniec: <t:{ts}:R> (<t:{ts}:f>)\n"
                           f"🏆 Zwycięzców: **{k['ile']}**\n👥 Uczestników: **{len(k['uczestnicy'])}**" + _wymagania(k))
        e.set_footer(text="Kliknij jeszcze raz, żeby się wypisać")
    if k.get("od"):
        e.add_field(name="Organizuje", value=f"<@{k['od']}>")
    e.timestamp = koniec
    return e


def _wymagania(k: dict) -> str:
    w = []
    if k.get("rola"):
        w.append(f"🏷️ ranga <@&{k['rola']}>")
    if k.get("dni"):
        w.append(f"📅 min. **{k['dni']} dni** na serwerze")
    if k.get("bonus"):
        w.append("💎 boosterzy serwera mają **2 losy**")
    return ("\n**Warunki:** " + " · ".join(w)) if w else ""


def _waga(k: dict, m: nextcord.Member | None) -> int:
    return 2 if k.get("bonus") and m and m.premium_since else 1


def _view(k: dict, mid: int) -> nextcord.ui.View:
    v = nextcord.ui.View(timeout=None, auto_defer=False)
    if k.get("zakonczony"):
        v.add_item(nextcord.ui.Button(emoji="🔁", label="Losuj ponownie", style=nextcord.ButtonStyle.secondary, custom_id=f"gw:re:{mid}"))
    else:
        v.add_item(nextcord.ui.Button(emoji="🎉", label=f"Dołącz ({len(k['uczestnicy'])})", style=nextcord.ButtonStyle.success, custom_id=f"gw:in:{mid}"))
    return v


async def utworz(bot, g: nextcord.Guild, kanal_id: int, nagroda: str, dlugosc: timedelta, ile: int, opis: str = "", od: int | None = None,
                 rola: int | None = None, dni: int = 0, bonus: bool = False) -> int:
    ch = g.get_channel(int(kanal_id))
    if not isinstance(ch, nextcord.TextChannel):
        raise ValueError("Wybierz kanał tekstowy")
    if not timedelta(minutes=1) <= dlugosc <= timedelta(days=30):
        raise ValueError("Czas konkursu: od 1 minuty do 30 dni")
    k = {"nagroda": nagroda[:200], "opis": opis[:1500], "ile": max(1, min(int(ile), 20)), "kanal": ch.id, "od": od,
         "koniec": (dt_util.now() + dlugosc).isoformat(timespec="seconds"), "uczestnicy": [], "zakonczony": False,
         "rola": int(rola) if rola else None, "dni": max(0, min(int(dni or 0), 365)), "bonus": bool(bonus)}
    if k["rola"] and not g.get_role(k["rola"]):
        raise ValueError("Nie ma takiej rangi")
    msg = await ch.send(embed=_embed(k), view=nextcord.ui.View())
    await msg.edit(view=_view(k, msg.id))
    lista = _lista(bot, g.id)
    lista[str(msg.id)] = k
    for stary in [m for m, x in lista.items() if x.get("zakonczony")][:-30]:
        lista.pop(stary, None)
    await bot.zapisz()
    return msg.id


async def zakoncz(bot, g: nextcord.Guild, mid: str, ponownie: bool = False) -> list[int]:
    k = _lista(bot, g.id).get(str(mid))
    if not k:
        raise ValueError("Nie ma takiego konkursu")
    pula = [u for u in k["uczestnicy"] if g.get_member(int(u)) and (not ponownie or u not in k.get("wygrani", []))]
    wagi = {u: _waga(k, g.get_member(int(u))) for u in pula}
    wygrani = []
    while pula and len(wygrani) < k["ile"]:
        u = random.choices(pula, weights=[wagi[x] for x in pula])[0]
        wygrani.append(u)
        pula.remove(u)
    k.update(zakonczony=True, wygrani=wygrani)
    if not ponownie:
        k["koniec"] = min(k["koniec"], dt_util.now().isoformat(timespec="seconds"))
    await bot.zapisz()
    ch = g.get_channel(int(k["kanal"]))
    if not isinstance(ch, nextcord.TextChannel):
        return wygrani
    try:
        msg = await ch.fetch_message(int(mid))
        await msg.edit(embed=_embed(k), view=_view(k, int(mid)))
        link = msg.jump_url
    except nextcord.HTTPException:
        link = ""
    if wygrani:
        tekst = ("🔁 Nowe losowanie! " if ponownie else "🎉 ") + f"Gratulacje {', '.join(f'<@{u}>' for u in wygrani)} – wygrywasz **{k['nagroda']}**! 🥳"
    else:
        tekst = f"😢 Konkurs **{k['nagroda']}** zakończony – nikt nie dołączył."
    await ch.send(tekst + (f"\n{link}" if link else ""), allowed_mentions=nextcord.AllowedMentions(users=True))
    for u in wygrani:
        m = g.get_member(int(u))
        try:
            await m.send(embed=nextcord.Embed(title="🏆 Wygrałeś/aś konkurs!", color=KOLOR,
                                              description=f"Nagroda: **{k['nagroda']}** na **{g.name}** 🎉\nOdezwij się do administracji, żeby ją odebrać."
                                              + (f"\n{link}" if link else "")))
        except (nextcord.HTTPException, AttributeError):
            pass
    return wygrani


async def _petla(bot) -> None:
    c = bot.client
    while not c.is_closed():
        teraz = dt_util.now().isoformat(timespec="seconds")
        for g in list(c.guilds):
            for mid, k in list((bot.serwer(g.id).get("konkursy") or {}).items()):
                if not k.get("zakonczony") and k["koniec"] <= teraz:
                    try:
                        await zakoncz(bot, g, mid)
                    except Exception:  # noqa: BLE001
                        _LOGGER.exception("Konkurs %s", mid)
                        k["zakonczony"] = True
        await asyncio.sleep(20)


def rejestruj(c: nextcord.Client, bot) -> None:
    stan = {"start": False}

    async def _gotowy() -> None:
        if not stan["start"]:
            stan["start"] = True
            c.loop.create_task(_petla(bot))

    async def _klik(inter: nextcord.Interaction) -> None:
        if inter.type != nextcord.InteractionType.component or not inter.guild:
            return
        cid = (inter.data or {}).get("custom_id", "")
        if not cid.startswith("gw:"):
            return
        _, co, mid = cid.split(":", 2)
        k = _lista(bot, inter.guild.id).get(mid)
        if not k:
            return await inter.response.send_message("Nie znalazłam tego konkursu.", ephemeral=True)
        if co == "re":
            if not _admin(bot, inter.user):
                return await inter.response.send_message("🔒 Ponowne losowanie robi administracja.", ephemeral=True)
            await inter.response.defer(ephemeral=True)
            w = await zakoncz(bot, inter.guild, mid, ponownie=True)
            return await inter.followup.send("🔁 Wylosowano ponownie." if w else "Brak innych uczestników do wylosowania.", ephemeral=True)
        if k.get("zakonczony"):
            return await inter.response.send_message("Ten konkurs już się zakończył.", ephemeral=True)
        uid, m = inter.user.id, inter.user
        if uid not in k["uczestnicy"]:
            if k.get("rola") and not any(r.id == k["rola"] for r in getattr(m, "roles", [])):
                return await inter.response.send_message(f"🔒 Ten konkurs jest tylko dla rangi <@&{k['rola']}>.", ephemeral=True)
            if k.get("dni") and getattr(m, "joined_at", None) and dt_util.utcnow() - m.joined_at < timedelta(days=k["dni"]):
                return await inter.response.send_message(f"⏳ Trzeba być na serwerze co najmniej **{k['dni']} dni**, żeby dołączyć.", ephemeral=True)
        if uid in k["uczestnicy"]:
            k["uczestnicy"].remove(uid)
            info = "👋 Wypisano Cię z konkursu."
        else:
            k["uczestnicy"].append(uid)
            info = f"🎉 Bierzesz udział w konkursie **{k['nagroda']}**. Powodzenia! 🍀" + (" (💎 masz 2 losy jako booster!)" if _waga(k, m) > 1 else "")
        await inter.response.edit_message(embed=_embed(k), view=_view(k, int(mid)))
        await inter.followup.send(info, ephemeral=True)
        bot.store.async_delay_save(lambda: bot.dane, 10)

    @c.slash_command(name="konkurs", description="Zrób konkurs (giveaway) z losowaniem (administracja)", contexts=[nextcord.InteractionContextType.guild])
    async def konkurs_cmd(
        inter: nextcord.Interaction,
        nagroda: str = nextcord.SlashOption(description="Co można wygrać?", max_length=200),
        czas_trwania: str = nextcord.SlashOption(name="czas", description="Np. 30m, 2h, 1d, 1d12h"),
        zwyciezcy: int = nextcord.SlashOption(description="Ilu zwycięzców (domyślnie 1)", required=False, default=1, min_value=1, max_value=20),
        opis: str = nextcord.SlashOption(description="Dodatkowy opis / zasady", required=False, default="", max_length=1500),
        kanal: nextcord.TextChannel = nextcord.SlashOption(description="Gdzie (puste = tutaj)", required=False, default=None),
        ranga: nextcord.Role = nextcord.SlashOption(description="Tylko dla tej rangi", required=False, default=None),
        dni: int = nextcord.SlashOption(description="Min. dni na serwerze", required=False, default=0, min_value=0, max_value=365),
        bonus_boost: bool = nextcord.SlashOption(description="Boosterzy mają 2 losy", required=False, default=False),
    ):
        if not _admin(bot, inter.user):
            return await inter.response.send_message("🔒 Konkursy robi administracja.", ephemeral=True)
        dl = czas(czas_trwania)
        if not dl:
            return await inter.response.send_message("⏰ Nie rozumiem czasu – wpisz np. `30m`, `2h`, `1d`, `1d12h`.", ephemeral=True)
        try:
            await utworz(bot, inter.guild, (kanal or inter.channel).id, nagroda, dl, zwyciezcy, opis, inter.user.id,
                         ranga.id if ranga else None, dni, bonus_boost)
        except (ValueError, nextcord.HTTPException) as err:
            return await inter.response.send_message(f"⚠️ {err}", ephemeral=True)
        await inter.response.send_message("🎉 Konkurs ruszył!", ephemeral=True)

    c.add_listener(_gotowy, "on_ready")
    c.add_listener(_klik, "on_interaction")
