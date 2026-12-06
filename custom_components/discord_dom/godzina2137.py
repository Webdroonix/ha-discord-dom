"""Godzina 21:37 – codziennie o 21:37 link na wybrany kanał, a jeśli ktoś siedzi na głosowym, Grażyna to zagra.

Ustawienia per serwer (panel → Ustawienia bota): bot.serwer(gid)["g2137"] = {wl, link, kanal, glos}.
"""
from __future__ import annotations

import logging
import os
import re
import time

import nextcord

_LOGGER = logging.getLogger(__name__)

LINK = "https://www.youtube.com/watch?v=WQsaVznexqw"
TYTUL = "🕯️ Godzina 21:37"


KATALOG_MP3 = "/config/www/discord_dom"  # serwowane jako /local/discord_dom/…
# ukryte motywy panelu: „gigachad” i „lastchristmas” (sezon świąt) – też jako MP3
EKSTRA = ("https://www.youtube.com/watch?v=EZEfN5z8Mlg", "https://www.youtube.com/watch?v=E8gmARGvPlI")


def yt_id(link: str) -> str | None:
    m = re.search(r"(?:v=|youtu\.be/|shorts/|embed/)([\w-]{11})", link or "")
    return m.group(1) if m else None


def _pobierz_mp3(link: str) -> str | None:
    """yt-dlp + ffmpeg → /config/www/discord_dom/<id>.mp3 (jeśli jeszcze nie ma)."""
    vid = yt_id(link)
    if not vid:
        return None
    cel = os.path.join(KATALOG_MP3, f"{vid}.mp3")
    if os.path.exists(cel):
        return cel
    import yt_dlp

    os.makedirs(KATALOG_MP3, exist_ok=True)
    baza = {"format": "bestaudio/best", "outtmpl": os.path.join(KATALOG_MP3, f"{vid}.%(ext)s"), "noplaylist": True,
            "quiet": True, "no_warnings": True, "overwrites": True,
            "postprocessors": [{"key": "FFmpegExtractAudio", "preferredcodec": "mp3", "preferredquality": "192"}]}
    bledy = []
    # różni klienci YouTube – część dostaje 403 na pobieranie, inni przechodzą
    for klient in (None, ["tv"], ["web_safari"], ["mweb"], ["ios"], ["android_vr"]):
        opcje = dict(baza)
        if klient:
            opcje["extractor_args"] = {"youtube": {"player_client": klient}}
        try:
            with yt_dlp.YoutubeDL(opcje) as y:
                y.download([f"https://www.youtube.com/watch?v={vid}"])
            if os.path.exists(cel):
                _LOGGER.info("21:37 – MP3 %s pobrane (klient %s)", vid, klient or "domyślny")
                return cel
        except Exception as err:  # noqa: BLE001
            bledy.append(f"{klient}: {str(err)[:120]}")
    # YouTube nie dał – ten sam tytuł z SoundCloud
    from .muzyka import _fraza_zastepcza

    fraza = _fraza_zastepcza(f"https://www.youtube.com/watch?v={vid}")
    if fraza:
        fraza = re.sub(r"\s*[\(\[][^\)\]]*(official|video|lyric|audio|hd|4k|teledysk)[^\)\]]*[\)\]]", "", fraza, flags=re.I).strip()
        try:
            with yt_dlp.YoutubeDL({"quiet": True, "no_warnings": True, "extract_flat": True}) as y:
                wyniki = [e for e in (y.extract_info(f"scsearch10:{fraza}", download=False).get("entries") or []) if e and e.get("url")]
            # pełna wersja, nie 30-sekundowy podgląd ani skrót
            dlugosc = [e for e in wyniki if 150 <= (e.get("duration") or 0) <= 480]
            dobre = [e for e in dlugosc if not re.search(r"hour|godzin|remix|edit|version|cover|originally|karaoke|instrumental|slowed|sped|nightcore|\bmix\b|8d",
                                                          e.get("title") or "", re.I)] or dlugosc
            if not dobre:
                raise ValueError("brak wyników")
            with yt_dlp.YoutubeDL(baza) as y:
                y.download([dobre[0]["url"]])
            if os.path.exists(cel):
                _LOGGER.warning("21:37 – YouTube zablokował %s, MP3 z SoundCloud („%s”)", vid, fraza)
                return cel
        except Exception as err:  # noqa: BLE001
            bledy.append(f"soundcloud: {str(err)[:120]}")
    _LOGGER.warning("21:37 – MP3 %s nie pobrane: %s", vid, " | ".join(bledy))
    return cel if os.path.exists(cel) else None


async def pobierz_mp3(hass, link: str) -> str | None:
    try:
        return await hass.async_add_executor_job(_pobierz_mp3, link)
    except Exception:  # noqa: BLE001
        _LOGGER.warning("21:37 – nie udało się pobrać MP3 z %s", link, exc_info=True)
        return None


async def pobierz_wszystkie(bot) -> None:
    linki = {LINK, *EKSTRA} | {(u.get("g2137") or {}).get("link") or LINK for u in bot.dane.get("serwery", {}).values()}
    for link in linki:
        await pobierz_mp3(bot.hass, link)


def mp3_url(link: str) -> str:
    vid = yt_id(link)
    if vid and os.path.exists(os.path.join(KATALOG_MP3, f"{vid}.mp3")):
        return f"/local/discord_dom/{vid}.mp3"
    return ""


def ust(bot, gid: int) -> dict:
    u = bot.serwer(gid).setdefault("g2137", {})
    u.setdefault("wl", True)
    u.setdefault("link", LINK)
    u.setdefault("kanal", None)
    u.setdefault("glos", True)
    u.setdefault("slowo", True)
    return u


def _kanal_tekst(bot, g: nextcord.Guild, u: dict):
    for kid in (u.get("kanal"), bot.kanal):
        ch = g.get_channel(int(kid)) if kid else None
        if isinstance(ch, nextcord.TextChannel):
            return ch
    return None


async def _zagraj(bot, g: nextcord.Guild, link: str, tekst, gdzie=None) -> str | None:
    from . import muzyka as MZ

    if gdzie is not None:
        ch = gdzie
    else:
        glosowe = [(len([m for m in ch.members if not m.bot]), ch) for ch in g.voice_channels]
        glosowe = [x for x in glosowe if x[0] > 0]
        if not glosowe:
            return None
        ch = max(glosowe, key=lambda x: x[0])[1]
    o = MZ.odtwarzacz(bot, g)
    await o.polacz(o.vc.channel if o.vc and o.vc.is_connected() else ch)
    if tekst and not o.kanal_tekst:
        o.kanal_tekst = tekst
    vid = yt_id(link)
    plik = os.path.join(KATALOG_MP3, f"{vid}.mp3") if vid else ""
    # pobrane MP3 – YouTube często blokuje strumień serwerom (403)
    o.kolejka.insert(0, MZ.Utwor(plik if plik and os.path.exists(plik) else link, "Godzina 21:37", "Grażyna", None, link))
    if o.vc.is_playing() or o.vc.is_paused():
        if o.teraz:
            o.kolejka.insert(1, o.teraz)  # przerwany utwór wraca zaraz po 21:37
        o.pomin = True
        o.vc.stop()
    elif not o.teraz:
        await o.graj_nastepny()
    return o.vc.channel.name if o.vc and o.vc.channel else ch.name


async def wybij_serwer(bot, g: nextcord.Guild, wymus: bool = False) -> dict:
    u = ust(bot, g.id)
    if not u["wl"] and not wymus:
        return {"pominiete": True}
    link = u.get("link") or LINK
    tekst = _kanal_tekst(bot, g, u)
    wynik: dict = {"kanal": tekst.name if tekst else None, "glos": None}
    if tekst:
        await tekst.send(f"{TYTUL}\n{link}")  # zwykły tekst → podgląd YouTube
    if u["glos"]:
        try:
            wynik["glos"] = await _zagraj(bot, g, link, tekst)
        except Exception:  # noqa: BLE001
            _LOGGER.warning("21:37 – nie mogę zagrać na %s", g.name, exc_info=True)
    return wynik


async def wybij(bot) -> None:
    if not bot.client.is_ready():
        return
    for g in bot.client.guilds:
        try:
            await wybij_serwer(bot, g)
        except Exception:  # noqa: BLE001
            _LOGGER.warning("21:37 – serwer %s", g.name, exc_info=True)


# ------------------------------------------------------------------ ktoś napisał „2137” / „papieżowa”
WZOR = re.compile(r"(?<!\d)21[:.]?37(?!\d)|papie[żz]ow|papiesk|\bbark[aęi]\b", re.I)
PRZERWA = 120  # s – nie częściej na serwer (anty-spam)
_ostatnio: dict[int, float] = {}


async def na_wiadomosc(bot, msg: nextcord.Message) -> None:
    g = msg.guild
    if g is None or not msg.content or not WZOR.search(msg.content):
        return
    u = ust(bot, g.id)
    if not u["slowo"]:
        return
    teraz = time.monotonic()
    if teraz - _ostatnio.get(g.id, 0) < PRZERWA:
        return
    _ostatnio[g.id] = teraz
    link = u.get("link") or LINK
    try:
        await msg.add_reaction("🕯️")
    except nextcord.HTTPException:
        pass
    st = getattr(msg.author, "voice", None)
    gdzie = st.channel if st and st.channel else None
    zagrane = None
    if u["glos"]:
        try:
            zagrane = await _zagraj(bot, g, link, msg.channel, gdzie)
        except Exception:  # noqa: BLE001
            _LOGGER.warning("2137 – nie mogę zagrać na %s", g.name, exc_info=True)
    if not zagrane:
        await msg.reply(f"{TYTUL}\n{link}", allowed_mentions=nextcord.AllowedMentions.none())
