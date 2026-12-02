"""Filtr linków 18+: wykrywa linki do pornografii (także przez skracacze/przekierowania, filmy YouTube 18+,
strony z etykietą RTA / rating=adult) – usuwa wiadomość i wyrzuca (kick/ban/wyciszenie) autora.

Kanały oznaczone na Discordzie jako „18+” są pomijane. Administratorów nie wyrzuca (tylko usuwa wiadomość).
"""
from __future__ import annotations

import asyncio
import logging
import re
from urllib.parse import urlparse

import aiohttp

from homeassistant.helpers.aiohttp_client import async_get_clientsession

_LOGGER = logging.getLogger(__name__)

DOMENY = {
    "pornhub.com", "pornhub.org", "xvideos.com", "xvideos2.com", "xvideos.red", "xnxx.com", "xnxx.tv", "xhamster.com", "xhamster.desi",
    "xhamster2.com", "xhamsterlive.com", "redtube.com", "youporn.com", "tube8.com", "spankbang.com", "eporner.com", "txxx.com",
    "hqporner.com", "porntrex.com", "beeg.com", "tnaflix.com", "drtuber.com", "sunporno.com", "motherless.com", "youjizz.com",
    "thumbzilla.com", "porn.com", "4tube.com", "fuq.com", "ixxx.com", "porndig.com", "pornone.com", "hclips.com", "upornia.com",
    "vjav.com", "javhd.com", "missav.com", "missav.ws", "jable.tv", "rule34.xxx", "rule34video.com", "e621.net", "gelbooru.com",
    "nhentai.net", "hanime.tv", "hentaihaven.xxx", "hentai.tv", "onlyfans.com", "fansly.com", "chaturbate.com", "stripchat.com",
    "bongacams.com", "cam4.com", "camsoda.com", "livejasmin.com", "myfreecams.com", "manyvids.com", "clips4sale.com", "brazzers.com",
    "realitykings.com", "bangbros.com", "naughtyamerica.com", "pornpics.com", "imagefap.com", "erome.com", "thothub.to",
    "fapello.com", "coomer.su", "coomer.party", "kemono.su", "sxyprn.com", "xmoviesforyou.com", "noodlemagazine.com",
    "pornhat.com", "xgroovy.com", "anysex.com", "porn300.com", "pornzog.com", "fapster.xxx", "redgifs.com", "scrolller.com",
    "ruporn.tv", "sex.com", "xxx.com", "cumlouder.com", "faphouse.com", "xfreehd.com", "pornoxo.com", "sexvid.xxx",
}
SLOWA_DOMENY = re.compile(r"(porn|xxx|hentai|xvideo|xnxx|xhamster|nsfw|sex(cam|tape|y?tube|vid)|camgirl|milf|onlyfan|rule34|fap|nude|naked|erotic|erotyk|redtube)", re.I)
TLD_18 = (".xxx", ".porn", ".sex", ".adult")
SKRACACZE = {"bit.ly", "tinyurl.com", "t.co", "goo.gl", "cutt.ly", "is.gd", "ow.ly", "rebrand.ly", "shorturl.at", "tiny.cc", "rb.gy",
             "s.id", "t.ly", "v.gd", "bl.ink", "linktr.ee", "short.io", "adf.ly", "shorte.st", "ouo.io", "link.tl"}
ZAUFANE = {"discord.com", "discord.gg", "discordapp.com", "discordapp.net", "tenor.com", "giphy.com", "spotify.com", "open.spotify.com",
           "github.com", "webdroonix.github.io", "google.com", "wikipedia.org", "twitch.tv", "kick.com", "home-assistant.io", "tipply.pl"}
YT = {"youtube.com", "www.youtube.com", "m.youtube.com", "youtu.be", "music.youtube.com"}
ZNACZNIKI_18 = re.compile(r"(RTA-5042-1996-1400-1577-RTA|<meta[^>]+name=[\"']rating[\"'][^>]+content=[\"'](adult|mature|RTA)"
                          r"|<meta[^>]+content=[\"'](adult|RTA-5042[^\"']*)[\"'][^>]+name=[\"']rating)", re.I)
YT_18 = re.compile(r"(og:restrictions:age[\"'][^>]*content=[\"']18\+|\"isFamilySafe\":false|LOGIN_REQUIRED\"[^}]{0,200}(age|wiek))", re.I)
CACHE: dict[str, str | None] = {}


def _host(url: str) -> str:
    try:
        return (urlparse(url).hostname or "").lower().removeprefix("www.")
    except ValueError:
        return ""


def _pasuje(host: str) -> bool:
    if not host:
        return False
    czesci = host.split(".")
    for i in range(len(czesci) - 1):
        if ".".join(czesci[i:]) in DOMENY:
            return True
    return host.endswith(TLD_18) or bool(SLOWA_DOMENY.search(host))


def _zaufana(host: str) -> bool:
    return any(host == z or host.endswith("." + z) for z in ZAUFANE)


async def sprawdz(hass, url: str) -> str | None:
    """Zwraca powód (tekst), jeśli link jest 18+, inaczej None."""
    url = url.rstrip(".,!?)>]*_~|")
    if url in CACHE:
        return CACHE[url]
    host = _host(url)
    powod = f"strona 18+ ({host})" if _pasuje(host) else None
    if not powod and not _zaufana(host):
        powod = await _pobierz(hass, url, host)
    if len(CACHE) > 2000:
        CACHE.clear()
    CACHE[url] = powod
    return powod


async def _pobierz(hass, url: str, host: str) -> str | None:
    s = async_get_clientsession(hass)
    hdr = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/124 Safari/537.36",
           "Accept-Language": "pl,en;q=0.8", "Cookie": "CONSENT=YES+cb; SOCS=CAI"}
    try:
        async with s.get(url, headers=hdr, timeout=aiohttp.ClientTimeout(total=8), allow_redirects=True, max_redirects=8) as r:
            koncowy = _host(str(r.url))
            for h in [_host(str(x.url)) for x in r.history] + [koncowy]:
                if _pasuje(h):
                    return f"przekierowanie na stronę 18+ ({h})" if h != host else f"strona 18+ ({h})"
            if "html" not in (r.headers.get("Content-Type") or ""):
                return None
            tresc = (await r.content.read(600_000)).decode("utf-8", "replace")
    except (aiohttp.ClientError, asyncio.TimeoutError, ValueError, UnicodeError):
        return None
    if koncowy in YT or host in YT:
        return "film YouTube z ograniczeniem wiekowym 18+" if YT_18.search(tresc) else None
    if ZNACZNIKI_18.search(tresc[:200_000]):
        return f"strona oznaczona jako 18+ ({koncowy})"
    tytul = re.search(r"<title[^>]*>(.*?)</title>", tresc[:100_000], re.I | re.S)
    if tytul and re.search(r"\b(porn\w*|xxx|hentai|sex ?tape|onlyfans|nsfw|nudes?|naked|erotic|erotyk\w*|porno\w*)\b", tytul.group(1), re.I):
        return f"tytuł strony 18+ ({tytul.group(1).strip()[:60]})"
    return None
