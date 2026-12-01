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
DOMYSLNE = {"webhook": None, "auto": {"adwent": False, "streamy": False, "ogloszenia": False, "swieta": True, "zdjecia": True}, "historia": []}
GRAFIKI = "https://webdroonix.github.io/ha-niezbednik/grafiki/"
OPIS_SWIETA = "🎄 Wesołych Świąt! Darmowe dodatki i poradnik do Home Assistanta po polsku. Kalendarz adwentowy ⬇️"
OPIS_ZWYKLY = "🏠 Darmowe dodatki i poradnik do Home Assistanta po polsku. Karty, integracje, bot Discord ⬇️"


def ust(bot) -> dict:
    f = bot.dane.setdefault("fb", {})
    for k, v in DOMYSLNE.items():
        f.setdefault(k, v if not isinstance(v, (dict, list)) else (dict(v) if isinstance(v, dict) else []))
    for k, v in DOMYSLNE["auto"].items():
        f["auto"].setdefault(k, v)
    return f


async def wyslij(bot, tekst: str, link: str | None = None, obraz: str | None = None, zrodlo: str = "panel") -> None:
    f = ust(bot)
    if not f.get("webhook"):
        raise ValueError("Najpierw wklej adres webhooka z Make.com")
    t = tekst.strip()[:5000]
    # Instagram: zawsze potrzebuje zdjęcia, a linki w opisie nie są klikalne
    ig = (t + (f"\n\n🔗 {link.replace('https://', '')} – link w bio" if link else ""))[:2200]
    dane = {"tekst": t, "link": link or "", "obraz": obraz or (GRAFIKI + "post-swieta.png"), "tekst_ig": ig, "zrodlo": zrodlo}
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


async def codziennie(bot) -> bool:
    """Świąteczny post w dni świąt (Claude pisze) + przypomnienia o zdjęciach 1.12 i 7.01. Zwraca True, gdy wysłano post świąteczny."""
    from datetime import date

    from . import swieta as S

    f = ust(bot)
    d = dt_util.now().date()
    dzis = d.isoformat()
    wyslano = False
    sw = S.swieto_dzis(d)
    if not sw and d.month == 12 and d.day == 1:
        sw = (d, "Start kalendarza adwentowego", "🎄", "Rusza kalendarz adwentowy Home Assistanta – codziennie nowe okienko z trikiem!")
    if sw and f.get("webhook") and f["auto"].get("swieta") and f.get("swieta_ost") != dzis:
        _, nazwa, emoji, zyczenia = sw
        pyt = (f"Napisz po polsku krótki, ciepły post na fanpage na Facebooku z okazji: {nazwa} ({emoji}). Max 500 znaków, kilka emoji, "
               "na końcu 3-4 hashtagi. Autor: Webdroonix – twórca darmowych dodatków do Home Assistanta i strony Niezbędnik HA. "
               "Możesz delikatnie nawiązać do inteligentnego domu (lampki, automatyzacje), ale bez nachalnej reklamy. Tylko sam tekst posta.")
        try:
            tekst = await bot.zapytaj(pyt, "fb:swieta")
        except Exception:  # noqa: BLE001
            tekst = ""
        if not tekst or tekst.startswith(("😕", "🤔")):
            tekst = f"{emoji} {zyczenia}\n\n#HomeAssistant #SmartHome #Webdroonix"
        try:
            await wyslij(bot, tekst, "https://webdroonix.github.io/ha-niezbednik/", None, "swieta")
            f["swieta_ost"] = dzis
            wyslano = True
        except Exception as err:  # noqa: BLE001
            _LOGGER.warning("Facebook (święta): %s", err)
    if f["auto"].get("zdjecia") and (d.month, d.day) in ((12, 1), (1, 7)) and f.get("przyp_ost") != dzis:
        await _przypomnij(bot, d.month == 12)
        f["przyp_ost"] = dzis
    await bot.zapisz()
    return wyslano


async def _przypomnij(bot, na_swieta: bool) -> None:
    import nextcord

    e = nextcord.Embed(color=0xC0392B if na_swieta else 0x1877F2,
                       title="🎄 Czas przebrać fanpage na święta!" if na_swieta else "🏠 Koniec świąt – przywróć zwykły fanpage")
    if na_swieta:
        e.description = (f"Facebook nie pozwala botom zmieniać zdjęć, więc to jedna minuta dla Ciebie:\n\n"
                         f"🖼️ **Zdjęcie profilowe:** [pobierz]({GRAFIKI}profil-swieta.png)\n"
                         f"🌄 **Zdjęcie w tle:** [pobierz]({GRAFIKI}okladka-swieta.png)\n"
                         f"✏️ **Wstęp (opis):**\n```{OPIS_SWIETA}```")
    else:
        e.description = (f"Przywróć swoje zwykłe zdjęcie profilowe i zdjęcie w tle.\n\n✏️ **Wstęp (opis):**\n```{OPIS_ZWYKLY}```")
    e.set_footer(text="Fanpage → Edytuj → zdjęcia i Wstęp")
    for uid in getattr(bot, "wlasciciele", set()):
        try:
            u = bot.client.get_user(uid) or await bot.client.fetch_user(uid)
            await u.send(embed=e)
        except Exception as err:  # noqa: BLE001
            _LOGGER.debug("Przypomnienie FB: %s", err)
