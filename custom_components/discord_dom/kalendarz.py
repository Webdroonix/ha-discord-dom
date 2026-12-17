"""📅 Kalendarz w panelu: wszystko, co dzieje się na serwerze, na jednej siatce miesiąca.

Źródła: urodziny (urodziny.py), zaplanowane wiadomości z powtórzeniami i przypomnienia ludzi (przypomnienia.py),
konkursy (konkursy.py), wydarzenia Discorda (Guild.scheduled_events), polskie święta (liczone, także Wielkanoc)
i aktywność dnia (poziomy.py → serwer["aktywnosc"]). Z panelu można dodać wydarzenie Discorda albo je usunąć;
wiadomości planuje się istniejącą akcją plan_dodaj.
"""
from __future__ import annotations

from datetime import date, datetime, timedelta
import logging

import nextcord

from homeassistant.util import dt as dt_util

_LOGGER = logging.getLogger(__name__)


def wielkanoc(r: int) -> date:
    """Algorytm Meeusa/Jonesa/Butchera."""
    a, b, c = r % 19, r // 100, r % 100
    d, e = b // 4, b % 4
    f = (b + 8) // 25
    g = (b - f + 1) // 3
    h = (19 * a + b - d - g + 15) % 30
    i, k = c // 4, c % 4
    l_ = (32 + 2 * e + 2 * i - h - k) % 7
    m = (a + 11 * h + 22 * l_) // 451
    mies = (h + l_ - 7 * m + 114) // 31
    dz = (h + l_ - 7 * m + 114) % 31 + 1
    return date(r, mies, dz)


def swieta(r: int) -> list[tuple[date, str, str, bool]]:
    """(dzień, ikona, nazwa, dzień wolny)."""
    w = wielkanoc(r)
    stale = [((1, 1), "🎆", "Nowy Rok", True), ((1, 6), "👑", "Trzech Króli", True), ((1, 21), "👵", "Dzień Babci", False),
             ((1, 22), "👴", "Dzień Dziadka", False), ((2, 14), "💘", "Walentynki", False), ((3, 8), "🌷", "Dzień Kobiet", False),
             ((5, 1), "🛠️", "Święto Pracy", True), ((5, 3), "🇵🇱", "Święto Konstytucji 3 Maja", True), ((5, 26), "💐", "Dzień Matki", False),
             ((6, 1), "🧸", "Dzień Dziecka", False), ((6, 23), "👔", "Dzień Ojca", False), ((8, 15), "⛪", "Wniebowzięcie NMP", True),
             ((10, 31), "🎃", "Halloween", False), ((11, 1), "🕯️", "Wszystkich Świętych", True), ((11, 11), "🇵🇱", "Święto Niepodległości", True),
             ((11, 29), "🕯️", "Andrzejki", False), ((12, 6), "🎅", "Mikołajki", False), ((12, 24), "⭐", "Wigilia", True),
             ((12, 25), "🎄", "Boże Narodzenie", True), ((12, 26), "🎁", "Drugi dzień świąt", True), ((12, 31), "🥂", "Sylwester", False)]
    out = [(date(r, m, d), ik, n, wolne) for (m, d), ik, n, wolne in stale]
    out += [(w - timedelta(days=52), "🍩", "Tłusty czwartek", False), (w, "🐣", "Wielkanoc", True),
            (w + timedelta(days=1), "💦", "Lany poniedziałek", True), (w + timedelta(days=49), "🕊️", "Zielone Świątki", True),
            (w + timedelta(days=60), "⛪", "Boże Ciało", True)]
    return out


def _miesiac(d: dict) -> tuple[date, date]:
    dzis = dt_util.now().date()
    r = int(d.get("rok") or dzis.year)
    m = int(d.get("mies") or dzis.month)
    if not (2000 <= r <= 2100 and 1 <= m <= 12):
        raise ValueError("Zły miesiąc")
    od = date(r, m, 1)
    do = date(r + (m == 12), m % 12 + 1, 1)
    # siatka zaczyna się w poniedziałek i ma pełne tygodnie – łapiemy też dni z sąsiednich miesięcy
    return od - timedelta(days=od.weekday()), do + timedelta(days=(7 - do.weekday()) % 7)


def _lok(t: datetime) -> datetime:
    return dt_util.as_local(t if t.tzinfo else t.replace(tzinfo=dt_util.DEFAULT_TIME_ZONE))


async def zdarzenia(bot, g: nextcord.Guild, od: date, do: date) -> list[dict]:
    from . import przypomnienia as PR
    from . import urodziny as UR

    out: list[dict] = []

    def dodaj(dzien: date, typ: str, ikona: str, tytul: str, godz: str = "", opis: str = "", **x) -> None:
        if od <= dzien < do:
            out.append({"d": dzien.isoformat(), "typ": typ, "ikona": ikona, "tytul": tytul, "godz": godz, "opis": opis, **x})

    # święta
    for r in range(od.year, do.year + 1):
        for dzien, ik, n, wolne in swieta(r):
            dodaj(dzien, "swieto", ik, n, wolne=wolne)

    # urodziny
    u = UR.ust(bot, g.id)
    for uid, data in (u.get("lista") or {}).items():
        try:
            cz = [int(x) for x in str(data).split("-")]
            mm, dd = cz[-2], cz[-1]
            rok_ur = cz[0] if len(cz) == 3 else None
        except (ValueError, IndexError):
            continue
        m = g.get_member(int(uid))
        nazwa = m.display_name if m else f"osoba {uid[-4:]}"
        for r in range(od.year, do.year + 1):
            try:
                dzien = date(r, mm, dd)
            except ValueError:  # 29 lutego w zwykłym roku → 28
                dzien = date(r, mm, 28)
            wiek = f" · kończy {r - rok_ur} lat" if rok_ur else ""
            dodaj(dzien, "urodziny", "🎂", nazwa, u.get("godzina", "") if u.get("wl") else "", f"Urodziny{wiek}",
                  awatar=m.display_avatar.url if m else None, uid=str(uid))

    # zaplanowane wiadomości (z powtórzeniami)
    kanal = {str(ch.id): ch.name for ch in g.text_channels}
    for wid, w in PR.plan(bot, g.id).items():
        if not w.get("kiedy"):
            continue
        try:
            t = _lok(dt_util.parse_datetime(w["kiedy"]))
        except (TypeError, ValueError):
            continue
        n = 0
        while t and t.date() < do and n < 62:
            if w.get("wl", True) or n == 0:
                dodaj(t.date(), "plan", "⏰", w.get("tytul") or w.get("tresc", "")[:80], t.strftime("%H:%M"),
                      f"#{kanal.get(str(w.get('kanal')), '?')}" + ("" if w.get("wl", True) else " · wstrzymana"), id=wid,
                      wl=bool(w.get("wl", True)), powt=w.get("powtarzaj", "brak"))
            if w.get("powtarzaj", "brak") == "brak" or not w.get("wl", True):
                break
            t = PR._nastepny(t, w["powtarzaj"])  # noqa: SLF001
            n += 1

    # przypomnienia ludzi
    for p in PR._lista(bot):  # noqa: SLF001
        if p.get("gid") != str(g.id):
            continue
        try:
            t = _lok(dt_util.parse_datetime(p["kiedy"]))
        except (TypeError, ValueError, KeyError):
            continue
        m = g.get_member(int(p.get("uid") or 0))
        dodaj(t.date(), "przyp", "🔔", (m.display_name if m else "ktoś") + ": " + str(p.get("tresc", ""))[:60], t.strftime("%H:%M"),
              "📩 na PV" if p.get("pv") else "💬 na kanale")

    # konkursy
    for mid, k in (bot.serwer(g.id).get("konkursy") or {}).items():
        try:
            t = _lok(dt_util.parse_datetime(k["koniec"]))
        except (TypeError, ValueError, KeyError):
            continue
        dodaj(t.date(), "konkurs", "🎉", k.get("nagroda", "Konkurs"), t.strftime("%H:%M"),
              ("zakończony" if k.get("zakonczony") else f"losowanie · {len(k.get('uczestnicy') or [])} osób"), id=str(mid))

    # wydarzenia Discorda
    for ev in list(getattr(g, "scheduled_events", []) or []):
        t = _lok(ev.start_time)
        miejsce = ev.channel.name if getattr(ev, "channel", None) else (getattr(ev, "location", None) or "")
        dodaj(t.date(), "wydarzenie", "📣", ev.name, t.strftime("%H:%M"),
              (f"📍 {miejsce} · " if miejsce else "") + f"👥 {ev.user_count or 0} zainteresowanych", id=str(ev.id),
              link=f"https://discord.com/events/{g.id}/{ev.id}", tekst=(ev.description or "")[:300])

    out.sort(key=lambda e: (e["d"], e["godz"] or "00:00"))
    return out


async def panel(bot, g: nextcord.Guild, akcja: str, d: dict):
    if akcja == "kalendarz":
        od, do = _miesiac(d)
        akt = bot.serwer(g.id).get("aktywnosc") or {}
        dni = {}
        x = od
        while x < do:
            w = (akt.get(x.isoformat()) or {}).get("w", 0)
            if w:
                dni[x.isoformat()] = w
            x += timedelta(days=1)
        return {"od": od.isoformat(), "do": do.isoformat(), "dzis": dt_util.now().date().isoformat(),
                "zdarzenia": await zdarzenia(bot, g, od, do), "aktywnosc": dni}
    if akcja == "kalendarz_wyd":
        nazwa = str(d.get("nazwa") or "").strip()[:100]
        if len(nazwa) < 1:
            raise ValueError("Podaj nazwę wydarzenia")
        try:
            start = dt_util.as_local(datetime.fromisoformat(str(d.get("start"))).replace(tzinfo=dt_util.DEFAULT_TIME_ZONE))
        except ValueError as err:
            raise ValueError("Podaj datę i godzinę startu") from err
        if start < dt_util.now():
            raise ValueError("Start musi być w przyszłości")
        try:
            koniec = dt_util.as_local(datetime.fromisoformat(str(d.get("koniec"))).replace(tzinfo=dt_util.DEFAULT_TIME_ZONE)) if d.get("koniec") else start + timedelta(hours=2)
        except ValueError:
            koniec = start + timedelta(hours=2)
        if koniec <= start:
            koniec = start + timedelta(hours=1)
        opis = str(d.get("opis") or "").strip()[:1000]
        kan = g.get_channel(int(d.get("kanal") or 0)) if str(d.get("kanal") or "").isdigit() else None
        if isinstance(kan, (nextcord.VoiceChannel, nextcord.StageChannel)):
            ev = await g.create_scheduled_event(
                name=nazwa, channel=kan, start_time=start, end_time=koniec, description=opis or nextcord.utils.MISSING,
                entity_type=nextcord.ScheduledEventEntityType.stage_instance if isinstance(kan, nextcord.StageChannel) else nextcord.ScheduledEventEntityType.voice,
                reason="Panel Grażyny – kalendarz")
        else:
            miejsce = str(d.get("miejsce") or "").strip()[:100] or g.name
            ev = await g.create_scheduled_event(name=nazwa, entity_type=nextcord.ScheduledEventEntityType.external, start_time=start,
                                                end_time=koniec, metadata=nextcord.EntityMetadata(location=miejsce),
                                                description=opis or nextcord.utils.MISSING, reason="Panel Grażyny – kalendarz")
        return {"id": str(ev.id), "link": f"https://discord.com/events/{g.id}/{ev.id}"}
    if akcja == "kalendarz_wyd_usun":
        ev = g.get_scheduled_event(int(d.get("id") or 0))
        if ev is None:
            raise ValueError("Nie ma takiego wydarzenia (może już minęło)")
        await ev.delete()
        return True
    raise ValueError("Nieznana akcja kalendarza")
