"""Grażyna mówi na kanale głosowym – głosem Zofii (Edge TTS pl-PL-ZofiaNeural z Home Assistanta).

/glos powiedz <tekst>   – przeczyta tekst
/glos zapytaj <pytanie> – odpowie (helpop/AI) na czacie i na głos
@Grażyna <pytanie>      – jeśli piszesz, siedząc na głosowym, odpowiedź też usłyszysz
usługa discord_dom.powiedz – z automatyzacji HA
"""
from __future__ import annotations

import hashlib
import logging
import os
import re
import time

import nextcord

_LOGGER = logging.getLogger(__name__)

SILNIK = "tts.edge_tts_service_edge_tts"
JEZYK = "pl-PL"
GLOS = "pl-PL-ZofiaNeural"
KATALOG = "/tmp/discord_dom_muzyka"  # ta sama mała pamięć co muzyka (max kilka plików)
MAX_ZNAKOW = 600
PRZERWA = 8  # s między wypowiedziami na serwer (anty-spam)
TYLKO_SERWER = [nextcord.InteractionContextType.guild]
_ostatnio: dict[int, float] = {}


def do_mowy(tekst: str) -> str:
    """Bez markdownu, linków, wzmianek i emoji – żeby nie czytała „gwiazdka gwiazdka”."""
    t = re.sub(r"<a?:\w+:\d+>|<[@#&!]+\d+>", "", tekst)
    t = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", t)
    t = re.sub(r"https?://\S+", "link", t)
    t = re.sub(r"[*_`~>|#]", "", t)
    t = re.sub(r"[\U0001F000-\U0001FFFF☀-➿️‍]", "", t)
    return re.sub(r"\s+", " ", t).strip()[:MAX_ZNAKOW]


async def nagraj(hass, tekst: str) -> str:
    """Tekst → plik MP3 głosem Zofii; zwraca ścieżkę."""
    from homeassistant.components.tts import async_get_media_source_audio, generate_media_source_id

    tekst = do_mowy(tekst)
    if not tekst:
        raise ValueError("pusty tekst")
    mid = generate_media_source_id(hass, tekst, engine=SILNIK, language=JEZYK, options={"voice": GLOS})
    rozsz, dane = await async_get_media_source_audio(hass, mid)
    sciezka = os.path.join(KATALOG, f"mowa_{hashlib.md5(tekst.encode()).hexdigest()[:12]}.{rozsz or 'mp3'}")

    def zapisz() -> None:
        from .muzyka import _sprzataj_pamiec

        _sprzataj_pamiec()
        with open(sciezka, "wb") as f:
            f.write(dane)

    await hass.async_add_executor_job(zapisz)
    return sciezka


async def mow(bot, g: nextcord.Guild, tekst: str, gdzie: nextcord.VoiceChannel | None = None, tekstowy=None) -> str | None:
    """Powiedz na głosowym. Zwraca nazwę kanału albo None (nikogo nie ma / za szybko)."""
    from . import muzyka as MZ

    teraz = time.monotonic()
    if teraz - _ostatnio.get(g.id, 0) < PRZERWA:
        return None
    o = MZ.odtwarzacz(bot, g)
    if gdzie is None:
        if o.vc and o.vc.is_connected():
            gdzie = o.vc.channel
        else:
            pelne = [(len([m for m in ch.members if not m.bot]), ch) for ch in g.voice_channels]
            pelne = [x for x in pelne if x[0] > 0]
            if not pelne:
                return None
            gdzie = max(pelne, key=lambda x: x[0])[1]
    _ostatnio[g.id] = teraz
    plik = await nagraj(bot.hass, tekst)
    await o.polacz(o.vc.channel if o.vc and o.vc.is_connected() else gdzie)
    if tekstowy and not o.kanal_tekst:
        o.kanal_tekst = tekstowy
    u = MZ.Utwor(plik, "🗣️ Grażyna mówi", "Grażyna", None, None)
    u.mowa = True
    o.kolejka.insert(0, u)
    if o.vc.is_playing() or o.vc.is_paused():
        if o.teraz and not getattr(o.teraz, "mowa", False):
            o.kolejka.insert(1, o.teraz)  # przerwana piosenka wraca po wypowiedzi
        o.pomin = True
        o.vc.stop()
    elif not o.teraz:
        await o.graj_nastepny()
    return o.vc.channel.name if o.vc and o.vc.channel else gdzie.name


def na_glosowym(member) -> nextcord.VoiceChannel | None:
    st = getattr(member, "voice", None)
    return st.channel if st and st.channel else None


def rejestruj(c: nextcord.Client, bot) -> None:
    @c.slash_command(name="glos", description="Grażyna mówi na kanale głosowym 🗣️", contexts=TYLKO_SERWER)
    async def glos(inter: nextcord.Interaction):
        pass

    @glos.subcommand(name="powiedz", description="Grażyna przeczyta tekst na Twoim kanale głosowym")
    async def powiedz(inter: nextcord.Interaction,
                      tekst: str = nextcord.SlashOption(description="Co ma powiedzieć?", max_length=MAX_ZNAKOW)):
        ch = na_glosowym(inter.user)
        if not ch:
            return await inter.response.send_message("🎧 Najpierw wejdź na kanał głosowy.", ephemeral=True)
        await inter.response.defer(ephemeral=True)
        try:
            gdzie = await mow(bot, inter.guild, tekst, ch, inter.channel)
        except Exception as err:  # noqa: BLE001
            _LOGGER.warning("Głos – nie mogę powiedzieć", exc_info=True)
            return await inter.followup.send(f"⚠️ Nie wyszło: {err}", ephemeral=True)
        await inter.followup.send(f"🗣️ Mówię na 🔊 {gdzie}" if gdzie else "⏳ Chwilkę – dopiero co mówiłam.", ephemeral=True)

    @glos.subcommand(name="zapytaj", description="Zadaj pytanie – Grażyna odpowie na czacie i na głos")
    async def zapytaj(inter: nextcord.Interaction,
                      pytanie: str = nextcord.SlashOption(description="O co chcesz zapytać?", max_length=1500)):
        from . import helpop as HP

        ch = na_glosowym(inter.user)
        await inter.response.defer()

        class _Msg:  # minimalny odpowiednik wiadomości dla helpopa
            author, guild, channel, jump_url = inter.user, inter.guild, inter.channel, ""

        odp = await HP.odpowiedz(bot, _Msg(), pytanie)
        await inter.followup.send(f"> {pytanie[:200]}\n{odp}"[:2000], allowed_mentions=nextcord.AllowedMentions.none())
        if ch:
            try:
                await mow(bot, inter.guild, odp, ch, inter.channel)
            except Exception:  # noqa: BLE001
                _LOGGER.warning("Głos – odpowiedź nie przeczytana", exc_info=True)
