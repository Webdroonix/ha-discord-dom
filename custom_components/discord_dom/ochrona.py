"""Ochrona serwera: antyspam, antyraid i świeże konta.

- Antyspam: ≥6 wiadomości w 6 s, ta sama treść ≥3× w 30 s (też na różnych kanałach) albo ≥6 oznaczeń w jednej wiadomości
  → usuwa te wiadomości i wycisza na 10 min (administracja zwolniona).
- Antyraid: ≥N dołączeń w 60 s → tryb raid na 15 min: każda nowa osoba dostaje 1 h wyciszenia, właściciele dostają PV.
- Świeże konta: konto Discord młodsze niż X dni → tylko wpis w logach / wyciszenie 1 h / wyrzucenie (z PV z wyjaśnieniem).
Wszystko trafia do logów (typ „ochrona”).
"""
from __future__ import annotations

from collections import defaultdict, deque
from datetime import timedelta
import logging
import time

import nextcord

from homeassistant.util import dt as dt_util

from . import logi as LG

_LOGGER = logging.getLogger(__name__)
DOMYSLNE = {"spam": True, "raid": True, "raid_ile": 8, "mlode_dni": 0, "mlode_kara": "log"}
WIAD: dict[tuple[int, int], deque] = defaultdict(lambda: deque(maxlen=30))  # (gid, uid) -> (czas, treść, msg)
WEJSCIA: dict[int, deque] = defaultdict(lambda: deque(maxlen=100))
RAID_DO: dict[int, float] = {}


def ust(bot, gid: int) -> dict:
    return {**DOMYSLNE, **(bot.serwer(gid).get("ochrona") or {})}


def _zwolniony(bot, m) -> bool:
    p = getattr(m, "guild_permissions", None)
    return m.bot or bot.wolno(m.id) or bool(p and (p.administrator or p.manage_guild or p.manage_messages))


async def _do_wlascicieli(bot, tekst: str) -> None:
    for uid in getattr(bot, "wlasciciele", set()):
        u = bot.client.get_user(uid)
        if u:
            try:
                await u.send(tekst)
            except nextcord.HTTPException:
                pass


async def _wycisz(m: nextcord.Member, minuty: int, powod: str) -> bool:
    try:
        await m.edit(timeout=dt_util.utcnow() + timedelta(minutes=minuty), reason=powod)
        return True
    except nextcord.HTTPException:
        return False


def tryb_raid(gid: int) -> int:
    """Ile sekund jeszcze trwa tryb raid (0 = nie)."""
    return max(0, int(RAID_DO.get(gid, 0) - time.time()))


def rejestruj(c: nextcord.Client, bot) -> None:
    async def _wiadomosc(msg: nextcord.Message) -> None:
        g = msg.guild
        if not g or msg.author.bot or not isinstance(msg.author, nextcord.Member) or _zwolniony(bot, msg.author):
            return
        if not ust(bot, g.id)["spam"]:
            return
        teraz = time.time()
        hist = WIAD[(g.id, msg.author.id)]
        hist.append((teraz, (msg.content or "").strip().lower(), msg))
        szybko = [h for h in hist if teraz - h[0] < 6]
        tresc = (msg.content or "").strip().lower()
        powtorki = [h for h in hist if teraz - h[0] < 30 and tresc and h[1] == tresc] if len(tresc) > 3 else []
        oznaczenia = len(set(msg.raw_mentions)) + len(msg.raw_role_mentions) + (5 if msg.mention_everyone else 0)
        powod = None
        if len(szybko) >= 6:
            powod, do_usuniecia = f"flood – {len(szybko)} wiadomości w 6 s", szybko
        elif len(powtorki) >= 3:
            powod, do_usuniecia = f"ta sama wiadomość {len(powtorki)}× w 30 s", powtorki
        elif oznaczenia >= 6:
            powod, do_usuniecia = f"masowe oznaczanie ({oznaczenia})", [(teraz, tresc, msg)]
        if not powod:
            return
        hist.clear()
        for _, _, w in do_usuniecia:
            try:
                await w.delete()
            except nextcord.HTTPException:
                pass
        ok = await _wycisz(msg.author, 10, f"Antyspam: {powod}")
        try:
            await msg.channel.send(embed=nextcord.Embed(color=0xE74C3C, description=f"🛡️ {msg.author.mention} – spokojnie! Wiadomości usunięte"
                                   + (", wyciszenie na **10 min**." if ok else ".") + f"\n> {powod}"), delete_after=15)
        except nextcord.HTTPException:
            pass
        await LG.zapisz(bot, g, "ochrona", msg.author, f"antyspam: {powod}" + (" → wyciszenie 10 min" if ok else ""), msg.channel.name,
                        przed=(msg.content or "")[:500])

    async def _wejscie(m: nextcord.Member) -> None:
        g = m.guild
        if m.bot:
            return
        u = ust(bot, g.id)
        teraz = time.time()
        if u["raid"]:
            w = WEJSCIA[g.id]
            w.append(teraz)
            ile = sum(1 for t in w if teraz - t < 60)
            if ile >= int(u["raid_ile"]) and not tryb_raid(g.id):
                RAID_DO[g.id] = teraz + 900
                await LG.zapisz(bot, g, "ochrona", "Grażyna_Bot", f"🚨 TRYB RAID – {ile} dołączeń w minutę. Nowe osoby dostają 1 h wyciszenia (15 min).")
                await _do_wlascicieli(bot, f"🚨 **Możliwy raid na {g.name}!** {ile} osób dołączyło w ciągu minuty.\n"
                                           "Przez 15 min nowe osoby dostają automatycznie 1 h wyciszenia. Zajrzyj na serwer / do panelu (Ludzie).")
            if tryb_raid(g.id):
                if await _wycisz(m, 60, "Antyraid"):
                    await LG.zapisz(bot, g, "ochrona", m, "antyraid: wyciszenie 1 h (tryb raid)")
                return
        dni = int(u["mlode_dni"] or 0)
        if dni <= 0:
            return
        wiek = dt_util.utcnow() - m.created_at
        if wiek >= timedelta(days=dni):
            return
        opis = f"świeże konto ({wiek.days} d, limit {dni} d)"
        kara = u["mlode_kara"]
        if kara == "kick":
            try:
                await m.send(f"👋 Cześć! Serwer **{g.name}** przyjmuje konta Discord starsze niż **{dni} dni** (ochrona przed botami i spamem). "
                             "Wróć, gdy konto będzie starsze – zapraszamy! 💜")
            except nextcord.HTTPException:
                pass
            try:
                await m.kick(reason=f"Ochrona: {opis}")
                opis += " → wyrzucony"
            except nextcord.HTTPException:
                opis += " → nie mogę wyrzucić"
        elif kara == "timeout":
            opis += " → wyciszenie 1 h" if await _wycisz(m, 60, f"Ochrona: {opis}") else " → nie mogę wyciszyć"
        await LG.zapisz(bot, g, "ochrona", m, opis)

    c.add_listener(_wiadomosc, "on_message")
    c.add_listener(_wejscie, "on_member_join")
