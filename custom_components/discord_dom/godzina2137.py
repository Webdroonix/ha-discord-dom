"""Godzina 21:37 – codziennie o 21:37 link na kanał powiadomień, a jeśli ktoś siedzi na głosowym, Grażyna to zagra."""
from __future__ import annotations

import logging

import nextcord

_LOGGER = logging.getLogger(__name__)

LINK = "https://www.youtube.com/watch?v=WQsaVznexqw"
TYTUL = "🕯️ Godzina 21:37"


async def wybij(bot) -> None:
    from . import muzyka as MZ

    if not bot.client.is_ready():
        return
    for g in bot.client.guilds:
        # kanał głosowy z największą liczbą ludzi (bez botów)
        glosowe = [(len([m for m in ch.members if not m.bot]), ch) for ch in g.voice_channels]
        glosowe = [x for x in glosowe if x[0] > 0]
        if not glosowe:
            continue
        ch = max(glosowe, key=lambda x: x[0])[1]
        o = MZ.odtwarzacz(bot, g)
        u = MZ.Utwor(LINK, "Godzina 21:37", "Grażyna", None, LINK)
        try:
            await o.polacz(o.vc.channel if o.vc and o.vc.is_connected() else ch)
        except Exception:  # noqa: BLE001
            _LOGGER.warning("21:37 – nie mogę wejść na %s", ch, exc_info=True)
            continue
        o.kolejka.insert(0, u)
        if o.vc.is_playing() or o.vc.is_paused():
            if o.teraz:
                o.kolejka.insert(1, o.teraz)  # przerwany utwór wraca zaraz po 21:37
            o.pomin = True
            o.vc.stop()
        elif not o.teraz:
            await o.graj_nastepny()
    if bot.kanal:
        try:
            await bot.wyslij(f"{TYTUL}\n{LINK}")  # zwykły tekst → podgląd YouTube
        except Exception:  # noqa: BLE001
            _LOGGER.warning("21:37 – nie udało się wysłać linku", exc_info=True)
