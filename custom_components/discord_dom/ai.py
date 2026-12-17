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


# wybór modelu z panelu (zakładka 🧠 Modele AI): {"bot": "grazyna", "panel": "grazyna"} – ustawiane przez panel.py
USTAW: dict[str, str] = {}
ZESTAW = "grazyna"  # zestaw (combo) w OmniRoute tylko dla Grażyny
# modele, które naprawdę działają w OmniRoute i trzymają rolę Grażyny (sprawdzone 17.12.2026) – panel pokazuje je jako polecane.
# NIE: kr/claude-haiku-4.5 i auto/best-chat – Kiro dokleja swój prompt i Haiku często odpowiada „I'm Kiro”.
POLECANE = [
    ("grazyna", "🎄 Zestaw Grażyny", "Kolejka modeli – jak jeden nie odpowie, bierze następny (zalecane)"),
    ("kr/claude-sonnet-4.5", "Claude Sonnet 4.5", "Najmądrzejszy, przez Kiro – nie zużywa Twojej subskrypcji"),
    ("github/gpt-4.1", "GPT-4.1", "OpenAI przez darmowy GitHub Copilot"),
    ("github/gpt-4o", "GPT-4o", "OpenAI przez darmowy GitHub Copilot"),
    ("kr/glm-5", "GLM-5", "Zhipu, szybki i dobry po polsku"),
    ("kr/minimax-m2.5", "MiniMax M2.5", "Chiński, szybki"),
    ("gemini/gemini-2.5-flash", "Gemini 2.5 Flash", "Google, darmowy limit"),
    ("gemini/gemini-3-flash-preview", "Gemini 3 Flash", "Google, nowszy – myśli długo, przy krótkich odpowiedziach ucina"),
    ("gemini/gemini-3.8-flash", "Gemini 3.8 Flash", "Google, najnowszy, ale wolny (~13 s)"),
    ("auto/best-free", "Auto: najlepszy darmowy", "OmniRoute sam wybiera"),
    ("home", "Zestaw „home”", "Ten sam co ogłoszenia na Neście"),
]

GEMINI_URL = "https://generativelanguage.googleapis.com/v1beta/openai"
GEMINI_MODELE = ("gemini-2.5-flash", "gemini-flash-lite-latest", "gemini-flash-latest")  # Gemini bywa przeciążony (503) – po kolei


def omniroute(hass: HomeAssistant) -> tuple[str, str] | None:
    """(adres /v1, klucz) OmniRoute z integracji ai_subscription_assist."""
    for e in hass.config_entries.async_entries("ai_subscription_assist"):
        if e.data.get("openai_base_url"):
            return e.data["openai_base_url"].rstrip("/"), e.data.get("openai_api_key", "")
    return None


def _konfiguracje(hass: HomeAssistant, cel: str = "bot") -> list[tuple[str, str, str]]:
    """Kolejność: model wybrany w panelu → zestaw Grażyny → zestaw asystenta głosowego → Gemini bezpośrednio (zapas, np. w kopii na GitHubie)."""
    out = []
    om = omniroute(hass)
    if om:
        modele = [USTAW.get(cel) or ZESTAW, ZESTAW]
        for e in hass.config_entries.async_entries("ai_subscription_assist"):
            for sub in (getattr(e, "subentries", None) or {}).values():
                if (sub.data or {}).get("chat_model"):
                    modele.append(sub.data["chat_model"])
        for m in dict.fromkeys(modele):
            out.append((om[0], om[1], m))
    klucz = os.environ.get("GEMINI_API_KEY") or next(
        (e.data.get("api_key") for e in hass.config_entries.async_entries("google_generative_ai_conversation") if e.data.get("api_key")), None)
    if klucz:
        out += [(GEMINI_URL, klucz, m) for m in GEMINI_MODELE]
    if not out:
        raise BladAI("Nie znalazłem konfiguracji AI (OmniRoute ani Gemini)")
    return out


async def czat(hass: HomeAssistant, historia: list[dict], pytanie: str, system: str, max_tokens: int = 1000, cel: str = "bot") -> str:
    """Dopisuje pytanie i odpowiedź do `historia` (trzyma ostatnie 16 wiadomości)."""
    konfiguracje = _konfiguracje(hass, cel)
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


# ---------------------------------------------------------------- panel: modele OmniRoute
async def _om(hass: HomeAssistant, metoda: str, sciezka: str, json_=None):
    om = omniroute(hass)
    if not om:
        raise BladAI("Nie ma połączenia z OmniRoute (integracja ai_subscription_assist)")
    baza = om[0][:-3] if om[0].endswith("/v1") else om[0]
    async with async_get_clientsession(hass).request(metoda, baza + sciezka, json=json_, timeout=30,
                                                     headers={"Authorization": f"Bearer {om[1]}"}) as r:
        j = await r.json(content_type=None)
        if r.status >= 300:
            raise BladAI(f"OmniRoute {r.status}: {str(j)[:150]}")
        return j


async def modele(hass: HomeAssistant) -> dict:
    """Polecane + wszystkie modele czatu z OmniRoute + zestaw Grażyny."""
    j = await _om(hass, "GET", "/v1/models")
    ids = sorted({m["id"] for m in j.get("data", []) if isinstance(m, dict)})
    pomin = ("embedding", "image", "tts", "transcribe", "veo", "-live")
    wszystkie = [i for i in ids if not any(p in i for p in pomin) and not i.startswith(("no-think/", "aihorde/"))]
    return {"polecane": [{"id": a, "nazwa": b, "opis": c} for a, b, c in POLECANE], "wszystkie": wszystkie,
            "zestaw": await zestaw(hass), "ustaw": {"bot": USTAW.get("bot") or ZESTAW, "panel": USTAW.get("panel") or ZESTAW}}


async def zestaw(hass: HomeAssistant) -> list[str]:
    c = await _om(hass, "GET", "/api/combos")
    c = c.get("combos", c) if isinstance(c, dict) else c
    z = next((x for x in c if x.get("name") == ZESTAW), None)
    return [m.get("model") if isinstance(m, dict) else m for m in (z or {}).get("models", [])]


async def zapisz_zestaw(hass: HomeAssistant, lista: list[str]) -> list[str]:
    import re

    lista = [str(m).strip() for m in lista if str(m).strip()][:12]
    if not lista:
        raise BladAI("Zestaw musi mieć co najmniej jeden model")
    c = await _om(hass, "GET", "/api/combos")
    c = c.get("combos", c) if isinstance(c, dict) else c
    z = next((x for x in c if x.get("name") == ZESTAW), None)
    modele_ = [{"id": f"{ZESTAW}-model-{i + 1}-" + re.sub(r"[^a-z0-9]+", "-", m.lower()), "kind": "model", "model": m,
                "providerId": m.split("/")[0] if "/" in m else m, "weight": 0} for i, m in enumerate(lista)]
    if z:
        await _om(hass, "PUT", f"/api/combos/{z['id']}", {"name": ZESTAW, "strategy": z.get("strategy") or "priority", "models": modele_})
    else:
        await _om(hass, "POST", "/api/combos", {"name": ZESTAW, "strategy": "priority", "models": modele_})
    return lista


async def testuj(hass: HomeAssistant, model: str) -> dict:
    """Krótkie pytanie do jednego modelu – czy działa i jak szybko."""
    import time

    om = omniroute(hass)
    if not om:
        raise BladAI("Nie ma połączenia z OmniRoute")
    t = time.monotonic()
    tresc = {"model": model, "max_tokens": 120, "messages": [
        {"role": "system", "content": "Jesteś Grażyna, wesoły bot Discorda. Odpowiadasz jednym krótkim zdaniem po polsku."},
        {"role": "user", "content": "Przywitaj się z serwerem w jednym zdaniu."}]}
    try:
        async with async_get_clientsession(hass).post(om[0] + "/chat/completions", json=tresc, timeout=60,
                                                     headers={"Authorization": f"Bearer {om[1]}"}) as r:
            j = await r.json(content_type=None)
            czas = round(time.monotonic() - t, 1)
            if r.status == 200 and isinstance(j, dict) and j.get("choices"):
                odp = ((j["choices"][0].get("message") or {}).get("content") or "").strip()
                return {"ok": bool(odp), "czas": czas, "odp": odp[:300] or "(pusta odpowiedź)", "model": j.get("model") or model}
            msg = ((j or {}).get("error") or {}).get("message") if isinstance(j, dict) else ""
            return {"ok": False, "czas": czas, "odp": f"HTTP {r.status}: {str(msg or j)[:160]}"}
    except Exception as err:  # noqa: BLE001
        return {"ok": False, "czas": round(time.monotonic() - t, 1), "odp": str(err)[:160] or type(err).__name__}
