"""Facebook przez Make.com (albo IFTTT): HA wysyła post na webhook, a scenariusz Make publikuje go na fanpage'u.

Bez kont deweloperskich i tokenów – w HA trzymany jest tylko adres webhooka (w .storage, nie w kodzie).
Dane wysyłane na webhook: {"tekst", "link", "obraz", "zrodlo"} – w Make mapujesz je w module „Facebook Pages → Create a Post”.
"""
from __future__ import annotations

import logging
import re

from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.util import dt as dt_util

_LOGGER = logging.getLogger(__name__)
WEBHOOK_RE = re.compile(r"^https://(hook\.[a-z0-9]+\.make\.com|hook\.make\.com|maker\.ifttt\.com)/[A-Za-z0-9_/?=&.-]+$")
DOMYSLNE = {"webhook": None, "auto": {"adwent": False, "streamy": False, "ogloszenia": False}, "historia": []}


def ust(bot) -> dict:
    f = bot.dane.setdefault("fb", {})
    for k, v in DOMYSLNE.items():
        f.setdefault(k, v if not isinstance(v, (dict, list)) else (dict(v) if isinstance(v, dict) else []))
    return f


async def wyslij(bot, tekst: str, link: str | None = None, obraz: str | None = None, zrodlo: str = "panel") -> None:
    f = ust(bot)
    if not f.get("webhook"):
        raise ValueError("Najpierw wklej adres webhooka z Make.com")
    dane = {"tekst": tekst.strip()[:5000], "link": link or "", "obraz": obraz or "", "zrodlo": zrodlo}
    async with async_get_clientsession(bot.hass).post(f["webhook"], json=dane, timeout=20) as r:
        if r.status >= 300:
            raise ValueError(f"Make.com odpowiedział błędem {r.status} – czy scenariusz jest włączony?")
    f["historia"].insert(0, {"t": dt_util.now().isoformat(timespec="seconds"), "tekst": dane["tekst"][:300], "link": dane["link"], "zrodlo": zrodlo})
    del f["historia"][50:]
    await bot.zapisz()


async def auto(bot, rodzaj: str, tekst: str, link: str | None = None, obraz: str | None = None) -> None:
    """Automatyczny post (adwent / streamy / ogloszenia), jeśli włączony – błędy tylko do logu."""
    f = ust(bot)
    if not f.get("webhook") or not (f.get("auto") or {}).get(rodzaj):
        return
    try:
        await wyslij(bot, tekst, link, obraz, rodzaj)
    except Exception as err:  # noqa: BLE001
        _LOGGER.warning("Facebook (%s): %s", rodzaj, err)
