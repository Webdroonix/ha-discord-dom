"""Muzyka na kanale głosowym: /muzyka graj <link YouTube/Spotify albo nazwa>, kolejka, pauza, pomiń, świąteczne radio.

YouTube: yt-dlp pobiera adres strumienia audio, ffmpeg koduje do Opus.
Spotify: bot nie może odtwarzać Spotify – czyta tytuł i wykonawcę ze strony embed i szuka utworu na YouTube.
"""
from __future__ import annotations

import asyncio
from dataclasses import dataclass
import json
import logging
import random
import os
import re

import aiohttp
import nextcord

_LOGGER = logging.getLogger(__name__)
KOLOR = 0x1DB954
MAX_KOLEJKA = 100
MAX_PLAYLISTA = 50
SWIETA_PLAYLISTA = "https://open.spotify.com/playlist/37i9dQZF1DX0Yxoavh5qJV"  # Christmas Hits
FFMPEG_PRZED = "-reconnect 1 -reconnect_streamed 1 -reconnect_delay_max 5 -nostdin"
SPOTIFY_RE = re.compile(r"open\.spotify\.com/(?:intl-\w+/)?(track|album|playlist)/([A-Za-z0-9]+)")
YT_RE = re.compile(r"(youtube\.com|youtu\.be|music\.youtube\.com)/")
TYLKO_SERWER = [nextcord.InteractionContextType.guild]


@dataclass
class Utwor:
    zapytanie: str          # link YouTube albo "ytsearch1:..."
    tytul: str
    kto: str
    czas: int | None = None
    link: str | None = None


def _czas(s: int | None) -> str:
    if not s:
        return "?"
    m, s = divmod(int(s), 60)
    h, m = divmod(m, 60)
    return f"{h}:{m:02d}:{s:02d}" if h else f"{m}:{s:02d}"


# ------------------------------------------------------------------ źródła
def _yt_info(zapytanie: str, plaska: bool) -> dict:
    import yt_dlp

    opcje = {
        "format": "bestaudio[acodec=opus]/bestaudio/best",
        "quiet": True,
        "no_warnings": True,
        "noplaylist": not plaska,
        "default_search": "ytsearch1",
        "extract_flat": "in_playlist" if plaska else False,
        "playlistend": MAX_PLAYLISTA,
    }
    if zapytanie.startswith("/") and os.path.exists(zapytanie):  # plik lokalny (np. MP3 na 21:37)
        return {"url": zapytanie, "lokalny": True}
    try:
        if plaska or zapytanie.startswith(("scsearch", "https://soundcloud.com")):
            with yt_dlp.YoutubeDL(opcje) as y:
                info = y.extract_info(zapytanie, download=False)
        else:
            # YouTube nie wpuszcza FFmpeg na strumień (403) – yt-dlp pobiera plik (kilka s), gramy z dysku
            _sprzataj_pamiec()
            with yt_dlp.YoutubeDL({**opcje, "outtmpl": os.path.join(PAMIEC, "%(id)s.%(ext)s"), "overwrites": False}) as y:
                info = y.extract_info(zapytanie, download=True)
            if info.get("entries"):
                info = info["entries"][0]
            plik = (info.get("requested_downloads") or [{}])[0].get("filepath")
            if not plik or not os.path.exists(plik):
                raise ValueError("pobieranie z YouTube nie dało pliku")
            info = {**info, "url": plik, "lokalny": True}
    except Exception as err:  # noqa: BLE001 – YouTube blokuje serwery w chmurze („Sign in to confirm you're not a bot”)
        if plaska or zapytanie.startswith(("scsearch", "https://soundcloud.com")):
            raise
        fraza = _fraza_zastepcza(zapytanie)
        if not fraza:
            raise
        _LOGGER.warning("YouTube odmówił (%s) – szukam na SoundCloud: %s", str(err)[:120], fraza)
        with yt_dlp.YoutubeDL({**opcje, "default_search": "scsearch1"}) as y:
            info = y.extract_info(f"scsearch1:{fraza}", download=False)
    if not plaska and info.get("entries"):
        if not info["entries"]:
            raise ValueError("Nic nie znaleziono")
        info = info["entries"][0]
    return info


PAMIEC = "/tmp/discord_dom_muzyka"


def _sprzataj_pamiec(zostaw: int = 5) -> None:
    os.makedirs(PAMIEC, exist_ok=True)
    pliki = sorted((os.path.join(PAMIEC, f) for f in os.listdir(PAMIEC)), key=os.path.getmtime, reverse=True)
    for f in pliki[zostaw:]:
        try:
            os.remove(f)
        except OSError:
            pass


def _sprawdz_strumien(info: dict) -> None:
    """YouTube potrafi dać link, który przy pobieraniu zwraca 403 – sprawdź pierwszy bajt, zanim odda się go FFmpeg."""
    import urllib.error
    import urllib.request

    if "youtube" not in (info.get("extractor") or "") or not info.get("url"):
        return
    req = urllib.request.Request(info["url"], headers={**(info.get("http_headers") or {}), "Range": "bytes=0-1"})
    try:
        with urllib.request.urlopen(req, timeout=10):
            pass
    except urllib.error.HTTPError as err:
        raise ValueError(f"strumień YouTube {err.code}") from err


def _fraza_zastepcza(zapytanie: str) -> str | None:
    """Tytuł do wyszukania gdzie indziej: z „ytsearch1:…” albo z oEmbed YouTube (działa bez logowania)."""
    if zapytanie.startswith("ytsearch"):
        return zapytanie.split(":", 1)[1].replace(" audio", "").strip() or None
    if YT_RE.search(zapytanie):
        import urllib.parse
        import urllib.request

        try:
            url = "https://www.youtube.com/oembed?format=json&url=" + urllib.parse.quote(zapytanie.split("&")[0], safe="")
            with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"}), timeout=10) as r:
                return json.loads(r.read()).get("title")
        except Exception:  # noqa: BLE001
            return None
    return zapytanie


async def _spotify(rodzaj: str, sid: str) -> tuple[str, list[str]]:
    """Zwraca (nazwa, ["wykonawca - tytuł", ...]) ze strony embed Spotify."""
    url = f"https://open.spotify.com/embed/{rodzaj}/{sid}"
    async with aiohttp.ClientSession(headers={"User-Agent": "Mozilla/5.0"}) as s, s.get(url, timeout=aiohttp.ClientTimeout(total=15)) as r:
        html = await r.text()
    m = re.search(r'<script id="__NEXT_DATA__" type="application/json">(.*?)</script>', html, re.S)
    if not m:
        raise ValueError("Nie mogę odczytać linku Spotify")
    e = json.loads(m.group(1))["props"]["pageProps"]["state"]["data"]["entity"]
    nazwa = e.get("name") or e.get("title") or "Spotify"
    if rodzaj == "track":
        art = ", ".join(a.get("name", "") for a in e.get("artists", []))
        return nazwa, [f"{art} - {nazwa}".strip(" -")]
    return nazwa, [f"{t.get('subtitle', '')} - {t.get('title', '')}".strip(" -") for t in (e.get("trackList") or [])][:MAX_PLAYLISTA]


async def rozwiaz(hass, tekst: str, kto: str) -> tuple[str, list[Utwor]]:
    """Link/nazwa → (opis, lista utworów do kolejki)."""
    tekst = tekst.strip().strip("<>")
    sp = SPOTIFY_RE.search(tekst)
    if sp:
        nazwa, utwory = await _spotify(sp.group(1), sp.group(2))
        return f"🟢 Spotify: **{nazwa}**", [Utwor(f"ytsearch1:{u} audio", u, kto) for u in utwory if u]
    if YT_RE.search(tekst) and ("list=" in tekst and "watch?v=" not in tekst or "/playlist" in tekst):
        info = await hass.async_add_executor_job(_yt_info, tekst, True)
        lista = [
            Utwor(e.get("url") or f"https://www.youtube.com/watch?v={e['id']}", e.get("title") or "?", kto, e.get("duration"),
                  f"https://www.youtube.com/watch?v={e['id']}")
            for e in (info.get("entries") or []) if e and e.get("id")
        ]
        return f"📃 Playlista: **{info.get('title', 'YouTube')}**", lista
    info = await hass.async_add_executor_job(_yt_info, tekst if YT_RE.search(tekst) else f"ytsearch1:{tekst}", False)
    link = info.get("webpage_url") or tekst
    return "", [Utwor(link, info.get("title") or tekst, kto, info.get("duration"), link)]


# ------------------------------------------------------------------ odtwarzacz na serwer
class Odtwarzacz:
    def __init__(self, bot, g: nextcord.Guild) -> None:
        self.bot = bot
        self.g = g
        self.kolejka: list[Utwor] = []
        self.teraz: Utwor | None = None
        self.petla = False
        self.pomin = False
        self.kanal_tekst: nextcord.abc.Messageable | None = None
        self._zadanie_wyjscia: asyncio.Task | None = None

    @property
    def vc(self) -> nextcord.VoiceClient | None:
        return self.g.voice_client  # type: ignore[return-value]

    async def polacz(self, kanal: nextcord.VoiceChannel) -> None:
        if self.vc and self.vc.is_connected():
            if self.vc.channel.id != kanal.id:
                await self.vc.move_to(kanal)
            return
        await kanal.connect(timeout=20, reconnect=True)
        try:
            await self.g.change_voice_state(channel=kanal, self_deaf=True)
        except nextcord.HTTPException:
            pass

    async def graj_nastepny(self) -> None:
        if not self.vc or not self.vc.is_connected():
            return
        if self.petla and self.teraz and not self.pomin and not getattr(self.teraz, "mowa", False):
            self.kolejka.insert(0, self.teraz)
        self.pomin = False
        if not self.kolejka:
            self.teraz = None
            self._zaplanuj_wyjscie(300)
            return
        u = self.kolejka.pop(0)
        self.teraz = u
        try:
            info = await self.bot.hass.async_add_executor_job(_yt_info, u.zapytanie, False)
            u.tytul = info.get("title") or u.tytul
            u.czas = info.get("duration") or u.czas
            u.link = info.get("webpage_url") or u.link
            if info.get("lokalny"):
                # dźwięk z YouTube jest już w Opus (tym, co wysyła Discord) – kopiujemy bez przekodowania, prawie zero CPU
                kopia = info.get("acodec") == "opus"
                zrodlo = nextcord.FFmpegOpusAudio(info["url"], codec="opus" if kopia else None,
                                                  options="-vn" if kopia else "-vn -b:a 128k")
            else:
                naglowki = "".join(f"{k}: {v}\r\n" for k, v in (info.get("http_headers") or {}).items())
                przed = FFMPEG_PRZED + (f' -headers "{naglowki}"' if naglowki and '"' not in naglowki else "")
                zrodlo = nextcord.FFmpegOpusAudio(info["url"], before_options=przed, options="-vn -b:a 128k")
        except Exception as err:  # noqa: BLE001
            _LOGGER.warning("Nie udało się odtworzyć %s: %s", u.tytul, err)
            if self.kanal_tekst:
                await self.kanal_tekst.send(f"⚠️ Pomijam **{u.tytul}** – nie udało się pobrać.")
            self.teraz = None
            return await self.graj_nastepny()
        petla = self.bot.client.loop

        def po(err: Exception | None) -> None:
            if err:
                _LOGGER.warning("Błąd odtwarzania: %s", err)
            asyncio.run_coroutine_threadsafe(self.graj_nastepny(), petla)

        self._anuluj_wyjscie()
        self.vc.play(zrodlo, after=po)
        if self.kanal_tekst and not getattr(u, "mowa", False):
            try:
                await self.kanal_tekst.send(embed=self.embed_teraz(), view=Przyciski())
            except nextcord.HTTPException:
                pass

    def embed_teraz(self) -> nextcord.Embed:
        u = self.teraz
        e = nextcord.Embed(title="🎶 Teraz gra", color=KOLOR,
                           description=f"**[{u.tytul}]({u.link})**" if u and u.link else (u.tytul if u else "Nic nie gra"))
        if u:
            e.add_field(name="⏱️ Czas", value=_czas(u.czas))
            e.add_field(name="🙋 Dodał(a)", value=u.kto)
            e.add_field(name="📜 W kolejce", value=str(len(self.kolejka)))
        if self.petla:
            e.set_footer(text="🔁 Powtarzanie włączone")
        return e

    def _zaplanuj_wyjscie(self, sek: int) -> None:
        self._anuluj_wyjscie()

        async def wyjdz():
            await asyncio.sleep(sek)
            ludzie = [m for m in self.vc.channel.members if not m.bot] if self.vc and self.vc.channel else []
            if self.vc and (not self.vc.is_playing() or not ludzie):
                await self.stop()
                if self.kanal_tekst:
                    await self.kanal_tekst.send("👋 Wychodzę z kanału głosowego. `/muzyka graj`, żeby mnie zawołać.")

        self._zadanie_wyjscia = self.bot.client.loop.create_task(wyjdz())

    def _anuluj_wyjscie(self) -> None:
        if self._zadanie_wyjscia and not self._zadanie_wyjscia.done():
            self._zadanie_wyjscia.cancel()
        self._zadanie_wyjscia = None

    async def stop(self) -> None:
        self.kolejka.clear()
        self.petla = False
        self.teraz = None
        self._anuluj_wyjscie()
        if self.vc:
            self.vc.stop()
            await self.vc.disconnect(force=True)


ODTWARZACZE: dict[int, Odtwarzacz] = {}


def odtwarzacz(bot, g: nextcord.Guild) -> Odtwarzacz:
    o = ODTWARZACZE.get(g.id)
    if o is None or o.bot is not bot:
        o = ODTWARZACZE[g.id] = Odtwarzacz(bot, g)
    return o


def _na_kanale(inter: nextcord.Interaction) -> nextcord.VoiceChannel | None:
    st = getattr(inter.user, "voice", None)
    return st.channel if st and st.channel else None


class Przyciski(nextcord.ui.View):
    """Przyciski pod „Teraz gra” – obsługiwane przez listener (działają też po restarcie)."""

    def __init__(self) -> None:
        super().__init__(timeout=None, auto_defer=False)
        for cid, emoji, styl in (("mz_pauza", "⏯️", nextcord.ButtonStyle.secondary), ("mz_pomin", "⏭️", nextcord.ButtonStyle.primary),
                                 ("mz_petla", "🔁", nextcord.ButtonStyle.secondary), ("mz_stop", "⏹️", nextcord.ButtonStyle.danger)):
            b = nextcord.ui.Button(emoji=emoji, style=styl, custom_id=cid)
            b.callback = self._nic
            self.add_item(b)

    async def _nic(self, inter: nextcord.Interaction) -> None:  # obsługa w _przycisk
        return


# ------------------------------------------------------------------ komendy
def rejestruj(c: nextcord.Client, bot) -> None:
    async def akcja(inter: nextcord.Interaction, co: str) -> None:
        g = inter.guild
        o = odtwarzacz(bot, g)
        if not o.vc or not o.vc.is_connected():
            return await inter.response.send_message("🔇 Nic teraz nie gram.", ephemeral=True)
        ch = _na_kanale(inter)
        if not ch or ch.id != o.vc.channel.id:
            return await inter.response.send_message(f"🎧 Wejdź na {o.vc.channel.mention}, żeby sterować muzyką.", ephemeral=True)
        if co == "pauza":
            if o.vc.is_paused():
                o.vc.resume()
                txt = "▶️ Wznowione"
            else:
                o.vc.pause()
                txt = "⏸️ Pauza"
        elif co == "pomin":
            txt = f"⏭️ Pominięte: **{o.teraz.tytul if o.teraz else '?'}**"
            o.pomin = True
            o.vc.stop()  # after → następny
        elif co == "petla":
            o.petla = not o.petla
            txt = "🔁 Powtarzanie włączone" if o.petla else "➡️ Powtarzanie wyłączone"
        else:
            await o.stop()
            txt = "⏹️ Zatrzymane – wychodzę z kanału."
        await inter.response.send_message(f"{txt} ({inter.user.mention})", allowed_mentions=nextcord.AllowedMentions.none())

    async def _przycisk(inter: nextcord.Interaction) -> None:
        if inter.type != nextcord.InteractionType.component or not inter.guild:
            return
        cid = (inter.data or {}).get("custom_id", "")
        if cid.startswith("mz_"):
            try:
                await akcja(inter, cid[3:])
            except nextcord.HTTPException:
                pass

    c.add_listener(_przycisk, "on_interaction")

    @c.slash_command(name="muzyka", description="Muzyka na kanale głosowym 🎶", contexts=TYLKO_SERWER)
    async def muzyka(inter: nextcord.Interaction):
        pass

    @muzyka.subcommand(name="graj", description="Wklej link YouTube / Spotify albo wpisz nazwę piosenki")
    async def graj_cmd(inter: nextcord.Interaction,
                       co: str = nextcord.SlashOption(name="link_lub_nazwa", description="Link YouTube/Spotify (utwór, album, playlista) albo nazwa"),
                       wymieszaj: bool = nextcord.SlashOption(description="Wymieszać playlistę?", required=False, default=False)):
        await graj(inter, co, wymieszaj)

    async def graj(inter: nextcord.Interaction, co: str, wymieszaj: bool) -> None:
        ch = _na_kanale(inter)
        if not ch:
            return await inter.response.send_message("🎧 Najpierw wejdź na kanał głosowy, potem `/muzyka graj`.", ephemeral=True)
        await inter.response.defer()
        o = odtwarzacz(bot, inter.guild)
        try:
            opis, utwory = await rozwiaz(bot.hass, co, inter.user.display_name)
        except Exception as err:  # noqa: BLE001
            _LOGGER.warning("Nie znaleziono %s: %s", co, err)
            return await inter.followup.send(f"😕 Nic nie znalazłem dla: `{co[:200]}`")
        if not utwory:
            return await inter.followup.send("😕 Pusta playlista albo nic nie znalazłem.")
        if wymieszaj:
            random.shuffle(utwory)
        miejsce = MAX_KOLEJKA - len(o.kolejka)
        utwory = utwory[:max(miejsce, 0)]
        if not utwory:
            return await inter.followup.send(f"📜 Kolejka jest pełna ({MAX_KOLEJKA}).")
        try:
            await o.polacz(ch)
        except Exception as err:  # noqa: BLE001
            _LOGGER.exception("Nie mogę wejść na kanał głosowy")
            return await inter.followup.send(f"⚠️ Nie mogę wejść na {ch.mention}: {err}")
        o.kanal_tekst = inter.channel
        o.kolejka += utwory
        if len(utwory) == 1:
            u = utwory[0]
            txt = f"➕ Dodane: **{u.tytul}** ({_czas(u.czas)})" + (f" – {len(o.kolejka)}. w kolejce" if o.teraz else "")
        else:
            txt = f"{opis}\n➕ Dodane **{len(utwory)}** utworów do kolejki."
        await inter.followup.send(txt + f" · 🔊 {ch.mention}")
        if not o.vc.is_playing() and not o.vc.is_paused() and not o.teraz:
            await o.graj_nastepny()

    @muzyka.subcommand(name="swieta", description="Świąteczne radio – kolędy i hity 🎄")
    async def swieta(inter: nextcord.Interaction):
        await graj(inter, SWIETA_PLAYLISTA, True)

    @muzyka.subcommand(name="kolejka", description="Co gra i co dalej")
    async def kolejka(inter: nextcord.Interaction):
        o = odtwarzacz(bot, inter.guild)
        e = o.embed_teraz()
        if o.kolejka:
            linie = [f"`{i}.` {u.tytul[:70]}" for i, u in enumerate(o.kolejka[:15], 1)]
            if len(o.kolejka) > 15:
                linie.append(f"… i {len(o.kolejka) - 15} więcej")
            e.add_field(name="📜 Następne", value="\n".join(linie), inline=False)
        await inter.response.send_message(embed=e, ephemeral=True)

    @muzyka.subcommand(name="pomin", description="Następny utwór")
    async def pomin(inter: nextcord.Interaction):
        await akcja(inter, "pomin")

    @muzyka.subcommand(name="pauza", description="Pauza / wznów")
    async def pauza(inter: nextcord.Interaction):
        await akcja(inter, "pauza")

    @muzyka.subcommand(name="powtarzaj", description="Powtarzaj obecny utwór (włącz/wyłącz)")
    async def powtarzaj(inter: nextcord.Interaction):
        await akcja(inter, "petla")

    @muzyka.subcommand(name="wymieszaj", description="Wymieszaj kolejkę")
    async def wymieszaj_cmd(inter: nextcord.Interaction):
        o = odtwarzacz(bot, inter.guild)
        random.shuffle(o.kolejka)
        await inter.response.send_message(f"🔀 Wymieszane ({len(o.kolejka)} utworów).")

    @muzyka.subcommand(name="stop", description="Zatrzymaj i wyjdź z kanału")
    async def stop(inter: nextcord.Interaction):
        await akcja(inter, "stop")

    async def _glos(member: nextcord.Member, przed: nextcord.VoiceState, po: nextcord.VoiceState) -> None:
        """Wyjdź, gdy wszyscy opuścili kanał."""
        o = ODTWARZACZE.get(member.guild.id)
        if not o or not o.vc or not o.vc.is_connected():
            return
        if member.id == bot.client.user.id and po.channel is None:
            o.kolejka.clear()
            o.teraz = None
            return
        if not [m for m in o.vc.channel.members if not m.bot]:
            o._zaplanuj_wyjscie(60)

    c.add_listener(_glos, "on_voice_state_update")
