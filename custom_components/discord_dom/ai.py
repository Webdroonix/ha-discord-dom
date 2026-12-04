"""Czat z Claude prosto przez OmniRoute – BEZ narzędzi Home Assistanta (żadnego sterowania domem).

Używany przez panel (zakładka Claude) i helpop bota na Discordzie (PV, @wzmianka, /zapytaj).
Adres i klucz OmniRoute są brane z istniejącej integracji ai_subscription_assist – nic nie jest zapisane w kodzie.
"""
from __future__ import annotations

import asyncio
import logging
import os

from homeassistant.core import HomeAssistant
from homeassistant.helpers.aiohttp_client import async_get_clientsession

_LOGGER = logging.getLogger(__name__)


class BladAI(Exception):
    """Claude nie odpowiedział."""


GEMINI_URL = "https://generativelanguage.googleapis.com/v1beta/openai"
GEMINI_MODELE = ("gemini-2.5-flash", "gemini-flash-lite-latest", "gemini-flash-latest")  # Gemini bywa przeciążony (503) – po kolei


def _konfiguracje(hass: HomeAssistant) -> list[tuple[str, str, str]]:
    """Kolejność: OmniRoute (Claude) → Gemini (klucz z integracji Google AI albo GEMINI_API_KEY w kopii zapasowej)."""
    out = []
    for e in hass.config_entries.async_entries("ai_subscription_assist"):
        if e.data.get("openai_base_url"):
            model = "claude/claude-haiku-5-5"
            for sub in (getattr(e, "subentries", None) or {}).values():
                model = (sub.data or {}).get("chat_model") or model
            out.append((e.data["openai_base_url"].rstrip("/"), e.data.get("openai_api_key", ""), model))
            break
    klucz = os.environ.get("GEMINI_API_KEY") or next(
        (e.data.get("api_key") for e in hass.config_entries.async_entries("google_generative_ai_conversation") if e.data.get("api_key")), None)
    if klucz:
        out += [(GEMINI_URL, klucz, m) for m in GEMINI_MODELE]
    if not out:
        raise BladAI("Nie znalazłem konfiguracji AI (OmniRoute ani Gemini)")
    return out


async def czat(hass: HomeAssistant, historia: list[dict], pytanie: str, system: str, max_tokens: int = 1000) -> str:
    """Dopisuje pytanie i odpowiedź do `historia` (trzyma ostatnie 16 wiadomości)."""
    konfiguracje = _konfiguracje(hass)
    historia.append({"role": "user", "content": pytanie[:3000]})
    del historia[:-16]
    ostatni = ""
    for url, klucz, model in konfiguracje:
        tresc = {"model": model, "messages": [{"role": "system", "content": system}] + historia, "max_tokens": max_tokens}
        for proba in range(2):
            try:
                async with async_get_clientsession(hass).post(url + "/chat/completions", json=tresc, timeout=90,
                                                             headers={"Authorization": f"Bearer {klucz}"}) as r:
                    j = await r.json(content_type=None)
                    if r.status == 200 and isinstance(j, dict) and j.get("choices"):
                        odp = ((j["choices"][0].get("message") or {}).get("content") or "").strip()
                        if odp:
                            historia.append({"role": "assistant", "content": odp})
                            return odp
                    ostatni = f"HTTP {r.status}"
            except Exception as err:  # noqa: BLE001
                ostatni = str(err) or type(err).__name__
            await asyncio.sleep(2 * (proba + 1))
        _LOGGER.info("AI: %s nie odpowiada (%s) – próbuję następnego", model, ostatni[:100])
    historia.pop()
    raise BladAI(f"AI teraz nie odpowiada ({ostatni[:120]})")
