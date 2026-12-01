"""Czat z Claude prosto przez OmniRoute – BEZ narzędzi Home Assistanta (żadnego sterowania domem).

Używany przez panel (zakładka Claude) i helpop bota na Discordzie (PV, @wzmianka, /zapytaj).
Adres i klucz OmniRoute są brane z istniejącej integracji ai_subscription_assist – nic nie jest zapisane w kodzie.
"""
from __future__ import annotations

import asyncio
import logging

from homeassistant.core import HomeAssistant
from homeassistant.helpers.aiohttp_client import async_get_clientsession

_LOGGER = logging.getLogger(__name__)


class BladAI(Exception):
    """Claude nie odpowiedział."""


def _konfiguracja(hass: HomeAssistant) -> tuple[str, str, str]:
    for e in hass.config_entries.async_entries("ai_subscription_assist"):
        if e.data.get("openai_base_url"):
            model = "claude/claude-haiku-5-5"
            for sub in (getattr(e, "subentries", None) or {}).values():
                model = (sub.data or {}).get("chat_model") or model
            return e.data["openai_base_url"].rstrip("/"), e.data.get("openai_api_key", ""), model
    raise BladAI("Nie znalazłem konfiguracji OmniRoute w Home Assistancie")


async def czat(hass: HomeAssistant, historia: list[dict], pytanie: str, system: str, max_tokens: int = 1000) -> str:
    """Dopisuje pytanie i odpowiedź do `historia` (trzyma ostatnie 16 wiadomości)."""
    url, klucz, model = _konfiguracja(hass)
    historia.append({"role": "user", "content": pytanie[:3000]})
    del historia[:-16]
    tresc = {"model": model, "messages": [{"role": "system", "content": system}] + historia, "max_tokens": max_tokens}
    ostatni = ""
    for proba in range(3):
        try:
            async with async_get_clientsession(hass).post(url + "/chat/completions", json=tresc, timeout=90,
                                                         headers={"Authorization": f"Bearer {klucz}"}) as r:
                j = await r.json(content_type=None)
                if r.status == 200 and j.get("choices"):
                    odp = ((j["choices"][0].get("message") or {}).get("content") or "").strip()
                    if odp:
                        historia.append({"role": "assistant", "content": odp})
                        return odp
                ostatni = str((j.get("error") or {}).get("message") or r.status)
        except Exception as err:  # noqa: BLE001
            ostatni = str(err) or type(err).__name__
        await asyncio.sleep(3 * (proba + 1))
    historia.pop()
    raise BladAI(f"Claude teraz nie odpowiada ({ostatni[:120]})")
