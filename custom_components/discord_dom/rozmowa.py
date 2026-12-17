"""Rozmowa głosowa z Grażyną przez wiadomości głosowe Discorda (przytrzymaj mikrofon w czacie).

Bot Discorda nie może odbierać dźwięku z kanału głosowego (szyfrowanie DAVE + brak obsługi w bibliotece),
więc rozmowa idzie tak: wiadomość głosowa → rozpoznanie mowy w HA (stt.*) → odpowiedź helpopa (z pamięcią i charakterem)
→ jeśli siedzisz na kanale głosowym: Grażyna mówi tam na głos; w przeciwnym razie odsyła wiadomość głosową.

Kiedy odpowiada na wiadomość głosową: zawsze na PV, na czacie kanału głosowego, w odpowiedzi na wiadomość Grażyny
albo gdy autor siedzi na kanale głosowym, na którym jest Grażyna.
"""
from __future__ import annotations

import asyncio
import base64
import json
import logging
import struct
import time

import aiohttp
import nextcord

from homeassistant.helpers.aiohttp_client import async_get_clientsession

_LOGGER = logging.getLogger(__name__)
STT = ("stt.google_ai_stt", "stt.openai_stt")
MAX_BAJTOW = 4_000_000
MAX_SEKUND = 90
_limit: dict[int, list[float]] = {}


def czy_glosowa(msg: nextcord.Message) -> bool:
    return bool(getattr(msg.flags, "is_voice_message", False) and msg.attachments)


def czy_odpowiadac(bot, msg: nextcord.Message) -> bool:
    if msg.guild is None:
        return True
    if isinstance(msg.channel, nextcord.VoiceChannel):
        return True
    ref = msg.reference.resolved if msg.reference else None
    if isinstance(ref, nextcord.Message) and ref.author.id == bot.client.user.id:
        return True
    vc = msg.guild.voice_client
    st = getattr(msg.author, "voice", None)
    return bool(vc and st and st.channel and vc.channel and st.channel.id == vc.channel.id)


async def _ffmpeg(*arg: str, wejscie: bytes | None = None) -> bytes:
    p = await asyncio.create_subprocess_exec("ffmpeg", "-hide_banner", "-loglevel", "error", *arg,
                                             stdin=asyncio.subprocess.PIPE if wejscie is not None else asyncio.subprocess.DEVNULL,
                                             stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE)
    out, err = await asyncio.wait_for(p.communicate(wejscie), 60)
    if p.returncode:
        raise RuntimeError("ffmpeg: " + err.decode(errors="replace")[-200:])
    return out


async def transkrybuj(hass, dane: bytes) -> str:
    """Opus/OGG → PCM 16 kHz mono → stt.* z Home Assistanta."""
    from homeassistant.components import stt

    pcm = await _ffmpeg("-i", "pipe:0", "-t", str(MAX_SEKUND), "-ac", "1", "-ar", "16000", "-f", "s16le", "pipe:1", wejscie=dane)
    ostatni = "brak silnika rozpoznawania mowy"
    for eid in STT + tuple(s.entity_id for s in hass.states.async_all("stt") if s.entity_id not in STT):
        silnik = stt.async_get_speech_to_text_entity(hass, eid)
        if silnik is None:
            continue
        meta = stt.SpeechMetadata(language="pl-PL", format=stt.AudioFormats.WAV, codec=stt.AudioCodecs.PCM,
                                  bit_rate=stt.AudioBitRates.BITRATE_16, sample_rate=stt.AudioSampleRates.SAMPLERATE_16000,
                                  channel=stt.AudioChannels.CHANNEL_MONO)

        async def strumien():
            for i in range(0, len(pcm), 32000):
                yield pcm[i:i + 32000]

        try:
            w = await silnik.internal_async_process_audio_stream(meta, strumien())
        except Exception as err:  # noqa: BLE001
            ostatni = f"{eid}: {err}"
            continue
        if w.result == stt.SpeechResultState.SUCCESS and (w.text or "").strip():
            return w.text.strip()
        ostatni = f"{eid}: nic nie zrozumiano"
    raise RuntimeError(ostatni)


async def wyslij_glosowa(bot, kanal_id: int, plik_mp3: str, odp_na: int | None = None) -> None:
    """Wiadomość głosowa od bota (OGG/Opus + fala dźwięku) – przez REST API Discorda."""
    with open(plik_mp3, "rb") as f:
        mp3 = f.read()
    ogg = await _ffmpeg("-i", "pipe:0", "-ac", "1", "-ar", "48000", "-c:a", "libopus", "-b:a", "48k", "-f", "ogg", "pipe:1", wejscie=mp3)
    pcm = await _ffmpeg("-i", "pipe:0", "-ac", "1", "-ar", "8000", "-f", "s16le", "pipe:1", wejscie=mp3)
    n = len(pcm) // 2
    probki = struct.unpack(f"<{n}h", pcm[: n * 2]) if n else (0,)
    krok = max(1, len(probki) // 256)
    fala = bytes(min(255, int(max(abs(x) for x in probki[i:i + krok]) / 128)) for i in range(0, krok * 256, krok) if probki[i:i + krok])
    tresc = {"flags": 8192, "attachments": [{"id": 0, "filename": "voice-message.ogg", "duration_secs": round(n / 8000, 2),
                                             "waveform": base64.b64encode(fala or b"\0").decode()}]}
    if odp_na:
        tresc["message_reference"] = {"message_id": str(odp_na), "fail_if_not_exists": False}
        tresc["allowed_mentions"] = {"replied_user": False}
    form = aiohttp.FormData()
    form.add_field("payload_json", json.dumps(tresc), content_type="application/json")
    form.add_field("files[0]", ogg, filename="voice-message.ogg", content_type="audio/ogg")
    async with async_get_clientsession(bot.hass).post(f"https://discord.com/api/v10/channels/{kanal_id}/messages", data=form,
                                                     headers={"Authorization": f"Bot {bot.token}"}, timeout=aiohttp.ClientTimeout(total=60)) as r:
        if r.status >= 300:
            raise RuntimeError(f"Discord {r.status}: {(await r.text())[:200]}")


async def obsluz(bot, msg: nextcord.Message) -> None:
    """Wiadomość głosowa do Grażyny → odpowiedź (na głos)."""
    from . import glos as GL
    from . import helpop as HP

    teraz = time.time()
    _limit[msg.author.id] = [t for t in _limit.get(msg.author.id, []) if teraz - t < 600] + [teraz]
    if len(_limit[msg.author.id]) > 10:
        return await msg.reply("⏳ Dużo wiadomości głosowych naraz – daj mi chwilkę 🙂", mention_author=False)
    zal = msg.attachments[0]
    if zal.size > MAX_BAJTOW:
        return await msg.reply("🎙️ Za długie nagranie – max ok. półtorej minuty.", mention_author=False)
    async with msg.channel.typing():
        try:
            tekst = await transkrybuj(bot.hass, await zal.read())
        except Exception as err:  # noqa: BLE001
            _LOGGER.info("Rozmowa: nie rozpoznano mowy (%s)", err)
            return await msg.reply("🙉 Nie dosłyszałam – spróbuj jeszcze raz, trochę wyraźniej albo bliżej mikrofonu.", mention_author=False)
        odp = await HP.odpowiedz(bot, msg, tekst)
    await msg.reply(f"🎙️ *„{tekst[:300]}”*\n{odp}"[:2000], mention_author=False, allowed_mentions=nextcord.AllowedMentions.none())
    ch = GL.na_glosowym(msg.author) if msg.guild else None
    try:
        if ch:
            await GL.mow(bot, msg.guild, odp, ch, msg.channel)
        else:
            plik = await GL.nagraj(bot.hass, odp)
            await wyslij_glosowa(bot, msg.channel.id, plik, msg.id)
    except Exception:  # noqa: BLE001
        _LOGGER.warning("Rozmowa: odpowiedź głosowa nie wyszła", exc_info=True)
