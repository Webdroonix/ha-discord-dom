"""Ankiety z przyciskami: /ankieta (albo panel) – wyniki na żywo, zmiana głosu, czas trwania, anonimowe lub jawne."""
from __future__ import annotations

from datetime import timedelta
import logging
import secrets

import nextcord

from homeassistant.util import dt as dt_util

_LOGGER = logging.getLogger(__name__)
LITERY = "🇦 🇧 🇨 🇩 🇪 🇫 🇬 🇭 🇮 🇯".split()


def _lista(bot, gid: int) -> dict:
    return bot.serwer(gid).setdefault("ankiety", {})


def embed(a: dict) -> nextcord.Embed:
    glosy = list(a["glosy"].values())
    razem = len(glosy)
    linie = []
    for i, o in enumerate(a["opcje"]):
        n = glosy.count(i)
        proc = round(100 * n / razem) if razem else 0
        pasek = "█" * round(proc / 10) + "░" * (10 - round(proc / 10))
        linie.append(f"{LITERY[i]} **{o}**\n`{pasek}` {proc}% ({n})")
    e = nextcord.Embed(title=f"📊 {a['pytanie']}", description="\n\n".join(linie)[:4000],
                       color=0x95A5A6 if a.get("zamknieta") else 0x5865F2)
    stopka = f"Głosów: {razem} · {'anonimowa' if a.get('anonimowa') else 'jawna'}"
    if a.get("zamknieta"):
        stopka += " · ✅ zakończona"
        if razem:
            maks = max(glosy.count(i) for i in range(len(a["opcje"])))
            wygr = [a["opcje"][i] for i in range(len(a["opcje"])) if glosy.count(i) == maks]
            e.add_field(name="🏆 Wygrywa", value=", ".join(wygr)[:1000])
    elif a.get("koniec"):
        stopka += " · koniec " + dt_util.as_local(dt_util.parse_datetime(a["koniec"])).strftime("%d.%m %H:%M")
    if not a.get("anonimowa") and razem and a.get("nazwy"):
        for i, o in enumerate(a["opcje"]):
            kto = [a["nazwy"].get(u, "?") for u, g in a["glosy"].items() if g == i]
            if kto:
                e.add_field(name=f"{LITERY[i]} {o}"[:256], value=", ".join(kto)[:1000], inline=False)
    e.set_footer(text=stopka + f" · od {a.get('autor', '?')}")
    return e


def widok(aid: str, a: dict) -> nextcord.ui.View | None:
    if a.get("zamknieta"):
        return None
    v = nextcord.ui.View(timeout=None, auto_defer=False)
    for i, o in enumerate(a["opcje"]):
        v.add_item(nextcord.ui.Button(label=o[:80], emoji=LITERY[i], style=nextcord.ButtonStyle.secondary, custom_id=f"ank:{aid}:{i}", row=i // 5))
    return v


async def nowa(bot, g: nextcord.Guild, kanal: nextcord.TextChannel, pytanie: str, opcje: list[str], godziny: float, anonimowa: bool, autor: str) -> str:
    opcje = [o.strip()[:80] for o in opcje if o.strip()][:10]
    if len(opcje) < 2:
        raise ValueError("Podaj co najmniej 2 odpowiedzi (oddziel średnikiem ;)")
    aid = secrets.token_hex(3)
    a = {"pytanie": pytanie.strip()[:240], "opcje": opcje, "glosy": {}, "nazwy": {}, "anonimowa": anonimowa, "autor": autor,
         "kanal": kanal.id, "t": dt_util.now().isoformat(timespec="seconds"),
         "koniec": (dt_util.now() + timedelta(hours=godziny)).isoformat(timespec="minutes") if godziny else None}
    msg = await kanal.send(embed=embed(a), view=widok(aid, a))
    a["msg"] = msg.id
    _lista(bot, g.id)[aid] = a
    await bot.zapisz()
    return aid


async def zamknij(bot, g: nextcord.Guild, aid: str) -> None:
    a = _lista(bot, g.id).get(aid)
    if not a or a.get("zamknieta"):
        return
    a["zamknieta"] = True
    ch = g.get_channel(int(a["kanal"]))
    if ch:
        try:
            m = await ch.fetch_message(int(a["msg"]))
            await m.edit(embed=embed(a), view=None)
        except nextcord.HTTPException:
            pass
    await bot.zapisz()


async def sprawdz(bot) -> None:
    teraz = dt_util.now()
    for g in bot.client.guilds:
        for aid, a in list((bot.dane["serwery"].get(str(g.id)) or {}).get("ankiety", {}).items()):
            if not a.get("zamknieta") and a.get("koniec") and dt_util.parse_datetime(a["koniec"]) <= teraz:
                await zamknij(bot, g, aid)


def rejestruj(c: nextcord.Client, bot) -> None:
    from .serwer import _moze

    async def _klik(inter: nextcord.Interaction) -> None:
        if inter.type != nextcord.InteractionType.component or not inter.guild:
            return
        cid = (inter.data or {}).get("custom_id", "")
        if not cid.startswith("ank:"):
            return
        _, aid, nr = cid.split(":")
        a = _lista(bot, inter.guild.id).get(aid)
        if not a or a.get("zamknieta"):
            return await inter.response.send_message("Ta ankieta jest już zakończona.", ephemeral=True)
        uid = str(inter.user.id)
        nr = int(nr)
        if a["glosy"].get(uid) == nr:
            a["glosy"].pop(uid)
            txt = "↩️ Cofnięto Twój głos."
        else:
            a["glosy"][uid] = nr
            a.setdefault("nazwy", {})[uid] = inter.user.display_name
            txt = f"✅ Zagłosowano: **{a['opcje'][nr]}** (kliknij jeszcze raz, żeby cofnąć)"
        await inter.response.edit_message(embed=embed(a), view=widok(aid, a))
        await inter.followup.send(txt, ephemeral=True)
        bot.store.async_delay_save(lambda: bot.dane, 10)

    c.add_listener(_klik, "on_interaction")

    @c.slash_command(name="ankieta", description="Utwórz ankietę z przyciskami 📊", contexts=[nextcord.InteractionContextType.guild])
    async def ankieta_cmd(inter: nextcord.Interaction,
                          pytanie: str = nextcord.SlashOption(description="Pytanie", max_length=240),
                          odpowiedzi: str = nextcord.SlashOption(description="Odpowiedzi oddzielone średnikiem, np. Tak; Nie; Nie wiem"),
                          godziny: float = nextcord.SlashOption(description="Ile godzin trwa (puste = do ręcznego zakończenia)", required=False, default=0),
                          anonimowa: bool = nextcord.SlashOption(description="Ukryć, kto jak głosował?", required=False, default=True)):
        if not _moze(bot, inter):
            return await inter.response.send_message("🔒 Ankiety tworzą domownicy albo administratorzy.", ephemeral=True)
        try:
            await nowa(bot, inter.guild, inter.channel, pytanie, odpowiedzi.split(";"), godziny or 0, anonimowa, inter.user.display_name)
        except ValueError as err:
            return await inter.response.send_message(f"😕 {err}", ephemeral=True)
        await inter.response.send_message("📊 Ankieta gotowa!", ephemeral=True)
