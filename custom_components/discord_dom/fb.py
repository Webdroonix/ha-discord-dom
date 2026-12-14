"""Facebook przez Make.com (albo IFTTT): HA wysyła post na webhook, a scenariusz Make publikuje go na fanpage'u.

Bez kont deweloperskich i tokenów – w HA trzymany jest tylko adres webhooka (w .storage, nie w kodzie).
Dane wysyłane na webhook: {"tekst", "link", "obraz", "zrodlo"} – w Make mapujesz je w module „Facebook Pages → Create a Post”.
"""
from __future__ import annotations

import asyncio
import logging
import re
from datetime import timedelta

from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.util import dt as dt_util

_LOGGER = logging.getLogger(__name__)
WEBHOOK_RE = re.compile(r"^https://(hook\.[a-z0-9]+\.make\.com|hook\.make\.com|maker\.ifttt\.com)/[A-Za-z0-9_/?=&.-]+$")
DOMYSLNE = {"webhook": None, "auto": {"adwent": False, "streamy": False, "ogloszenia": False, "swieta": True, "zdjecia": True}, "historia": []}
GRAFIKI = "https://webdroonix.github.io/ha-niezbednik/grafiki/"
OPIS_SWIETA = "🎄 Wesołych Świąt! Darmowe dodatki i poradnik do Home Assistanta po polsku. Kalendarz adwentowy ⬇️"
OPIS_ZWYKLY = "🏠 Darmowe dodatki i poradnik do Home Assistanta po polsku. Karty, integracje, bot Discord ⬇️"


PROFILE_DOMYSLNE = {
    "witgarden": {
        "nazwa": "Witgarden", "link": "https://witgarden.pl/",
        "opis": ("Witgarden – usługi ogrodnicze w Sycowie i okolicach (gmina Syców). Usługi: pielęgnacja ogrodów i terenów zielonych, "
                 "kopanie maszynowe i przygotowanie działek, usługa glebogryzarką separacyjną (spulchnianie i przygotowanie gleby pod trawnik i nasadzenia), "
                 "wertykulacja i aeracja trawników, pielęgnacja drzewek, grabienie liści, przycinanie żywopłotów i krzewów, "
                 "koszenie trawników i wykaszanie nieużytków. Kontakt: tel. 531 670 578, w.rusnak@witgarden.pl, strona witgarden.pl."),
        "hashtagi": "#Witgarden #Syców #ogród #ogrodnik #usługiogrodnicze",
        "zdjecia": [f"https://witgarden.pl/images/{n}.jpg" for n in ("zdjecie1", "zdjecie2", "zdjecie3", "zdjecie4", "hero1")],
        "wizytowka": "https://webdroonix.github.io/ha-niezbednik/grafiki/witgarden/wizytowka.jpg",
        "fanpage": "https://www.facebook.com/profile.php?id=61591755736702",
        "harmonogram": {"dni": [1, 4], "godz": 9}, "akceptacja": True,
    },
}


WEBDROONIX = {
    "nazwa": "Webdroonix", "link": "https://webdroonix.github.io/ha-niezbednik/",
    "opis": ("Webdroonix – twórca darmowych dodatków do Home Assistanta po polsku: Animated Appliance Card (pralka, suszarka, zmywarka, piekarnik "
             "na żywo na dashboardzie), School Card (plan lekcji i zastępstwa), Polskie święta (dni wolne w HA offline), bot Discord do sterowania "
             "domem z muzyką i zabawami, Zofia – polski asystent głosowy na Windows. Strona Niezbędnik HA – poradnik od zera, lista kontrolna, "
             "przepisy na automatyzacje. Serwer Discord: discord.gg/45AjPntgNy."),
    "hashtagi": "#HomeAssistant #SmartHome #InteligentnyDom #Webdroonix",
    "harmonogram": {"dni": [0, 2, 4], "godz": 18}, "akceptacja": False,
}
RODZAJE_WD = ["konkretny trik albo automatyzacja do Home Assistanta, którą każdy może zrobić w 5 minut (z krótkim przykładem)",
              "przedstawienie jednego z projektów Webdroonix i do czego się przydaje", "pytanie do fanów o ich inteligentny dom, zachęcające do komentarzy",
              "ciekawostka o smart home albo oszczędzaniu prądu z HA", "zaproszenie na stronę Niezbędnik HA albo serwer Discord – co tam znajdziesz"]

CO_ILE_PROMO = 3          # co który planowy post Webdroonix promuje jeden projekt
NOWOSCI_CO_DNI = 5        # post „Co nowego” najwyżej raz na tyle dni (gdy są nowe wydania na GitHubie)
GH = "https://github.com/Webdroonix/"


async def _projekty(bot) -> list[dict]:
    """Aktualna lista projektów ze strony Niezbędnik (ta sama, co na stronie)."""
    try:
        async with async_get_clientsession(bot.hass).get(WEBDROONIX["link"] + "projects.json", timeout=15) as r:
            d = await r.json(content_type=None)
        return [p for p in d if isinstance(p, dict) and p.get("repo")] if isinstance(d, list) else []
    except Exception as err:  # noqa: BLE001
        _LOGGER.info("FB: brak listy projektów (%s)", err)
        return []


async def _wydania(bot, projekty: list[dict], od: str) -> list[dict]:
    """Wydania (releases) projektów z GitHuba opublikowane po dacie `od` (ISO)."""
    sesja = async_get_clientsession(bot.hass)
    wynik = []
    for p in projekty:
        try:
            async with sesja.get(f"https://api.github.com/repos/Webdroonix/{p['repo']}/releases?per_page=3", timeout=15,
                                 headers={"Accept": "application/vnd.github+json", "User-Agent": "ha-discord-dom"}) as r:
                if r.status != 200:
                    continue
                for x in await r.json():
                    if x.get("draft") or not x.get("published_at") or x["published_at"] <= od:
                        continue
                    opis = re.sub(r"\s+", " ", (x.get("body") or "").replace("#", "")).strip()[:500]
                    wynik.append({"projekt": p.get("title") or p["repo"], "repo": p["repo"], "wersja": x.get("tag_name"),
                                  "data": x["published_at"][:10], "zmiany": opis, "url": x.get("html_url")})
        except Exception as err:  # noqa: BLE001
            _LOGGER.debug("FB: wydania %s: %s", p.get("repo"), err)
    return sorted(wynik, key=lambda w: w["data"], reverse=True)


async def _temat_wd(bot, pr: dict, nr: int) -> tuple[str, str, dict]:
    """Czasem zamiast zwykłego tematu: „Co nowego” (prawdziwe wydania z GitHuba) albo promocja jednego projektu.
    Zwraca (zadanie, fakty, stan do zapisania po udanej publikacji)."""
    teraz = dt_util.now()
    ost = pr.get("nowosci_ost") or (teraz - timedelta(days=14)).isoformat(timespec="seconds")
    projekty = await _projekty(bot)
    if projekty and teraz - dt_util.parse_datetime(ost) >= timedelta(days=NOWOSCI_CO_DNI):
        nowe = await _wydania(bot, projekty, dt_util.as_utc(dt_util.parse_datetime(ost)).strftime("%Y-%m-%dT%H:%M:%SZ"))
        if nowe:
            fakty = "\n".join(f"- {w['projekt']} {w['wersja']} ({w['data']}): {w['zmiany'] or 'poprawki i ulepszenia'} – {GH}{w['repo']}" for w in nowe[:6])
            return ("„Co nowego u Webdroonix” – podsumowanie najnowszych aktualizacji moich projektów: przy każdym nazwa, wersja i "
                    "1 zdanie, co się zmieniło. Zachęć do aktualizacji (HACS → Aktualizacje)", fakty,
                    {"nowosci_ost": teraz.isoformat(timespec="seconds"), "plan_nr": pr.get("plan_nr", 0) + 1})
    plan_nr = pr.get("plan_nr", 0) + 1
    if projekty and plan_nr % CO_ILE_PROMO == 0:
        i = pr.get("promo_nr", 0) % len(projekty)
        p = projekty[i]
        fakty = (f"Projekt: {p.get('title')}\nOpis: {p.get('desc')}\n{'Status: beta (wczesna wersja). ' if p.get('beta') else ''}"
                 f"Link do projektu: {GH}{p['repo']}\nInstalacja: {'pobranie z GitHuba' if p.get('type') == 'app' else 'przez HACS (własne repozytorium) albo ręcznie z GitHuba'}")
        return ("post promujący JEDEN mój projekt (z FAKTÓW): do czego się przydaje, 3–5 konkretnych korzyści, zachęta do wypróbowania "
                "i podania dalej; dodaj link do projektu z FAKTÓW", fakty, {"plan_nr": plan_nr, "promo_nr": i + 1})
    return RODZAJE_WD[nr % len(RODZAJE_WD)], "", {"plan_nr": plan_nr}


def ust(bot, profil: str | None = None) -> dict:
    """Ustawienia profilu: None/„webdroonix” = Twój fanpage (dane["fb"]), inne = dane["fb_profile"][profil]."""
    if profil and profil != "webdroonix":
        pr = bot.dane.setdefault("fb_profile", {}).setdefault(profil, {})
        for k, v in (PROFILE_DOMYSLNE.get(profil) or {}).items():
            pr.setdefault(k, v if not isinstance(v, (dict, list)) else (dict(v) if isinstance(v, dict) else list(v)))
        if profil in PROFILE_DOMYSLNE and "glebogryzark" not in (pr.get("opis") or "") and (pr.get("opis") or "").startswith("Witgarden – usługi"):
            pr["opis"] = PROFILE_DOMYSLNE[profil]["opis"]  # dopisane nowe usługi (glebogryzarka separacyjna, wertykulacja i aeracja)
        pr.setdefault("webhook", None)
        pr.setdefault("historia", [])
        pr.setdefault("auto", {"sezon": True, "swieta": True})
        return pr
    f = bot.dane.setdefault("fb", {})
    for k, v in WEBDROONIX.items():
        f.setdefault(k, dict(v) if isinstance(v, dict) else v)
    for k, v in DOMYSLNE.items():
        f.setdefault(k, v if not isinstance(v, (dict, list)) else (dict(v) if isinstance(v, dict) else []))
    for k, v in DOMYSLNE["auto"].items():
        f["auto"].setdefault(k, v)
    f["auto"].setdefault("sezon", True)
    return f


async def wyslij(bot, tekst: str, link: str | None = None, obraz: str | None = None, zrodlo: str = "panel", profil: str | None = None) -> None:
    f = ust(bot, profil)
    if not f.get("webhook"):
        raise ValueError("Najpierw wklej adres webhooka z Make.com")
    t = tekst.strip()[:5000]
    # Instagram: zawsze potrzebuje zdjęcia, a linki w opisie nie są klikalne
    ig = (t + (f"\n\n🔗 {link.replace('https://', '')} – link w bio" if link else ""))[:2200]
    if not obraz and f.get("zdjecia"):
        obraz = f["zdjecia"][len(f["historia"]) % len(f["zdjecia"])]  # kolejne zdjęcie prac przy każdym poście
    if not obraz:
        from . import swieta as S

        obraz = GRAFIKI + ("post-swieta.jpg" if S.sezon(dt_util.now().date()) else "post.jpg")
    obraz = await _obraz_dla_ig(bot, obraz)
    dane = {"tekst": t, "link": link or "", "obraz": obraz, "tekst_ig": ig, "zrodlo": zrodlo}
    async with async_get_clientsession(bot.hass).post(f["webhook"], json=dane, timeout=20) as r:
        if r.status >= 300:
            raise ValueError(f"Make.com odpowiedział błędem {r.status} – czy scenariusz jest włączony?")
    f["historia"].insert(0, {"t": dt_util.now().isoformat(timespec="seconds"), "tekst": dane["tekst"][:300], "link": dane["link"], "zrodlo": zrodlo})
    del f["historia"][50:]
    await bot.zapisz()
    if f.get("dc_kanal") and zrodlo != "test":
        await promuj_na_dc(bot, f, dane)


async def promuj_na_dc(bot, f: dict, dane: dict) -> None:
    """Każdy post z fanpage'a od razu ogłaszany na wybranym kanale Discord."""
    import nextcord

    ch = bot.client.get_channel(int(f["dc_kanal"]))
    if not isinstance(ch, nextcord.TextChannel):
        return
    e = nextcord.Embed(title=f"📘 Nowy post na fanpage'u {f.get('nazwa', 'Webdroonix')}", description=dane["tekst"][:4000], color=0x1877F2)
    if dane.get("obraz"):
        e.set_image(url=dane["obraz"])
    e.set_footer(text="Polub i udostępnij – to bardzo pomaga! 💙")
    v = nextcord.ui.View()
    if f.get("fanpage"):
        v.add_item(nextcord.ui.Button(label="Zobacz na Facebooku", url=f["fanpage"], emoji="📘"))
    if f.get("instagram"):
        v.add_item(nextcord.ui.Button(label="Instagram", url=f["instagram"], emoji="📸"))
    if dane.get("link"):
        v.add_item(nextcord.ui.Button(label="Strona", url=dane["link"], emoji="🌐"))
    try:
        await ch.send(embed=e, view=v)
    except nextcord.HTTPException as err:
        _LOGGER.warning("Promowanie posta na Discordzie: %s", err)


async def _obraz_dla_ig(bot, url: str) -> str:
    """Instagram przyjmuje tylko JPEG o proporcjach 4:5–1.91:1 – inaczej podmień na domyślną kwadratową grafikę."""
    from . import swieta as S

    zapas = GRAFIKI + ("post-swieta.jpg" if S.sezon(dt_util.now().date()) else "post.jpg")
    if not url or url == zapas:
        return zapas
    try:
        async with async_get_clientsession(bot.hass).get(url, timeout=15) as r:
            if r.status != 200:
                raise ValueError(r.status)
            dane = await r.content.read(8 * 1024 * 1024 + 1)

        def _sprawdz(b: bytes) -> tuple[str, float]:
            import io

            from PIL import Image

            with Image.open(io.BytesIO(b)) as im:
                return im.format, im.width / im.height

        fmt, prop = await bot.hass.async_add_executor_job(_sprawdz, dane)
        if fmt == "JPEG" and 0.8 <= prop <= 1.91 and len(dane) <= 8 * 1024 * 1024:
            return url
        _LOGGER.info("Obrazek %s nie nadaje się na Instagram (%s, proporcje %.2f) – wysyłam domyślny", url, fmt, prop)
    except Exception as err:  # noqa: BLE001
        _LOGGER.info("Nie sprawdzę obrazka %s (%s) – wysyłam domyślny", url, err)
    return zapas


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
            tekst = await _ai(bot, pyt, "fb:swieta")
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


# ---------------------------------------------------------------- posty sezonowe z akceptacją (np. Witgarden)
PORY = {
    (12, 1, 2): "zima – planowanie ogrodu na wiosnę, przycinanie drzew owocowych (koniec zimy), rezerwacja terminów wiosennych, ochrona roślin przed mrozem",
    (3, 4, 5): "wiosna – wertykulacja i aeracja trawnika, przygotowanie gleby glebogryzarką separacyjną pod nowy trawnik, pierwsze koszenie, kopanie działek, nasadzenia, porządki po zimie",
    (6, 7, 8): "lato – regularne koszenie, przycinanie żywopłotów, podlewanie, wykaszanie nieużytków, pielęgnacja krzewów",
    (9, 10, 11): "jesień – grabienie liści, jesienna wertykulacja i aeracja, porządki przed zimą, przycinanie krzewów, ostatnie koszenie, przygotowanie ogrodu do zimy",
}
RODZAJE = ["praktyczna porada dla właścicieli ogrodów (co zrobić teraz)", "przedstawienie jednej z naszych usług i zachęta do kontaktu",
           "pokazanie realizacji (zdjęcie naszej pracy) i krótki opis efektu", "pytanie do obserwujących, które zachęci do komentarzy",
           "przypomnienie o terminach – zapisy na prace w tym sezonie"]


def _pora(m: int) -> str:
    return next(v for k, v in PORY.items() if m in k)


async def _ai(bot, pyt: str, sesja: str) -> str:
    """Tekst posta: najpierw Claude przez OmniRoute (bez narzędzi HA), awaryjnie agent bota."""
    from . import ai

    try:
        return await ai.czat(bot.hass, [], pyt, "Jesteś copywriterem social media. Piszesz po polsku, naturalnie, bez zmyślania faktów.", 1200)
    except ai.BladAI as err:
        _LOGGER.info("FB: Claude (OmniRoute) nie odpowiedział (%s) – próbuję agenta bota", err)
        return await bot.zapytaj(pyt, sesja)


async def napisz_szkic(bot, profil: str, temat: str | None = None, swieto: tuple | None = None) -> str:
    pr = ust(bot, profil)
    teraz = dt_util.now()
    nr = len(pr["historia"]) + len(bot.dane.get("fb_szkice", {}))
    if profil in (None, "webdroonix"):
        fakty = ""
        if temat:
            zadanie = temat
        else:
            zadanie, fakty, pr["_wybor"] = await _temat_wd(bot, pr, nr)
        pyt = (f"Napisz po polsku post na fanpage na Facebooku. Autor: {pr.get('opis')} Dziś {teraz.strftime('%d.%m.%Y')}"
               f"{' (grudzień – możesz nawiązać do świąt i kalendarza adwentowego na stronie)' if teraz.month == 12 else ''}. "
               f"Temat posta: {zadanie}.\n\n"
               + (f"FAKTY (pisz tylko na ich podstawie, nic nie dodawaj od siebie):\n{fakty}\n\n" if fakty else "") +
               "UKŁAD (trzymaj się go dokładnie, jak w tym wzorze):\n"
               "1) pierwsza linia: emoji + chwytliwy nagłówek,\n"
               "2) pusta linia, potem 1–2 krótkie zdania wstępu,\n"
               "3) pusta linia, potem LISTA 4–7 punktów – każdy punkt w osobnej linii i zaczyna się od INNEGO pasującego emoji "
               "(np. ✅ 🧩 🇵🇱 🍳 🔒 🛠️ 📖 💡 ⚡ 📅), punkty krótkie (max ~8 słów),\n"
               "4) pusta linia, potem 👉 https://webdroonix.github.io/ha-niezbednik/\n"
               "5) pusta linia, potem 💬 Masz pytanie albo pomysł? Wbijaj na nasz serwer Discord: https://discord.gg/45AjPntgNy\n"
               f"6) pusta linia, potem hashtagi: {pr.get('hashtagi')}\n\n"
               "WZÓR:\n🎄 Kalendarz adwentowy dla Home Assistanta właśnie wystartował!\n\nMasz Home Assistanta albo dopiero o nim myślisz? "
               "Zrobiłem Niezbędnik Home Assistanta, darmową stronę po polsku, wszystko w jednym miejscu:\n\n✅ lista kontrolna na start, krok po kroku\n"
               "🧩 najlepsze dodatki i karty na dashboard\n🇵🇱 polskie integracje (święta, szkoła, prąd i inne)\n🍳 gotowe przepisy na automatyzacje\n\n"
               "Ton luźny i przyjazny, pisz w pierwszej osobie (jako twórca). Nie wymyślaj funkcji, których projekty nie mają. "
               "Zwróć tylko sam tekst posta, bez cudzysłowów i bez komentarzy.")
        for _ in range(3):
            tekst = await _ai(bot, pyt, f"fb:webdroonix:{nr}")
            if tekst and not tekst.startswith(("😕", "🤔")):
                return tekst
            await asyncio.sleep(20)
        raise ValueError("Claude teraz nie odpowiada – spróbuj za chwilę")
    if swieto:
        zadanie = f"życzenia z okazji: {swieto[1]} ({swieto[2]}) – ciepło, krótko, z akcentem ogrodowym"
    else:
        zadanie = temat or RODZAJE[nr % len(RODZAJE)]
    pyt = (f"Napisz po polsku post na fanpage firmy na Facebooku. Firma: {pr.get('opis')}. "
           f"Teraz jest {teraz.strftime('%d.%m')}, pora roku: {_pora(teraz.month)}. Rodzaj posta: {zadanie}. "
           f"Max 600 znaków, naturalny lokalny ton (sąsiedzi z okolicy), kilka emoji, na końcu numer telefonu i hashtagi: {pr.get('hashtagi', '')}. "
           "Nie wymyślaj cen ani promocji. Tylko sam tekst posta, bez nagłówków i cudzysłowów.")
    for _ in range(3):  # Claude bywa chwilowo niedostępny (np. zaraz po restarcie) – ponów
        tekst = await _ai(bot, pyt, f"fb:{profil}:{nr}")
        if tekst and not tekst.startswith(("😕", "🤔")):
            return tekst
        await asyncio.sleep(20)
    raise ValueError("Claude teraz nie odpowiada – spróbuj za chwilę")


async def wyslij_do_akceptacji(bot, profil: str, tekst: str) -> str:
    """Szkic → prywatna wiadomość do właścicieli z przyciskami. Zwraca id szkicu."""
    import secrets

    import nextcord

    pr = ust(bot, profil)
    sid = secrets.token_hex(4)
    obraz = (pr.get("zdjecia") or [None])[(len(pr["historia"]) + len(bot.dane.get("fb_szkice", {}))) % max(1, len(pr.get("zdjecia") or [1]))]
    bot.dane.setdefault("fb_szkice", {})[sid] = {"profil": profil, "tekst": tekst, "obraz": obraz, "t": dt_util.now().isoformat(timespec="seconds"), "status": "czeka"}
    await bot.zapisz()
    doszlo = 0
    for uid in getattr(bot, "wlasciciele", set()):
        try:
            u = bot.client.get_user(uid) or await bot.client.fetch_user(uid)
            await u.send(embed=_embed_szkic(pr, tekst, obraz), view=_przyciski(sid))
            doszlo += 1
        except Exception as err:  # noqa: BLE001
            _LOGGER.warning("Szkic FB do akceptacji: %s", err)
    if not doszlo:  # bot jeszcze niepołączony / PV zablokowane – nie oznaczaj jako wysłany, ponowna próba za godzinę
        bot.dane["fb_szkice"].pop(sid, None)
        raise RuntimeError("szkic nie dotarł do nikogo na PV (bot niepołączony?)")
    return sid


def _embed_szkic(pr: dict, tekst: str, obraz: str | None):
    import nextcord

    e = nextcord.Embed(title=f"📘 Hej Krzychu! Nowy post dla {pr.get('nazwa')} – opublikować?", description=tekst[:4000], color=0x2E9E57)
    if obraz:
        e.set_image(url=obraz)
    e.set_footer(text="Pójdzie na Facebooka i Instagrama po kliknięciu ✅")
    return e


def _przyciski(sid: str):
    import nextcord

    v = nextcord.ui.View(timeout=None, auto_defer=False)
    for cid, et, styl in ((f"fbz:ok:{sid}", "✅ Opublikuj", nextcord.ButtonStyle.success), (f"fbz:inny:{sid}", "✏️ Napisz inaczej", nextcord.ButtonStyle.secondary),
                          (f"fbz:pom:{sid}", "❌ Pomiń", nextcord.ButtonStyle.danger)):
        v.add_item(nextcord.ui.Button(label=et, style=styl, custom_id=cid))
    return v


async def co_godzine(bot) -> None:
    """Harmonogram profili: w wybrane dni o wybranej godzinie szkic do akceptacji (albo od razu, gdy akceptacja wyłączona)."""
    from . import swieta as S

    teraz = dt_util.now()
    dzis = teraz.date().isoformat()
    for profil in ["webdroonix"] + list((bot.dane.get("fb_profile") or {}).keys()) + [p for p in PROFILE_DOMYSLNE if p not in (bot.dane.get("fb_profile") or {})]:
        pr = ust(bot, profil)
        h = pr.get("harmonogram") or {}
        if not pr.get("webhook"):
            # profil z harmonogramem bez webhooka – raz dziennie przypomnij na PV zamiast milczeć
            if (profil != "webdroonix" and pr["auto"].get("sezon") and teraz.weekday() in (h.get("dni") or [])
                    and int(h.get("godz", 9)) <= teraz.hour and pr.get("brak_webhooka") != dzis):
                pr["brak_webhooka"] = dzis
                for uid in getattr(bot, "wlasciciele", set()):
                    try:
                        u = bot.client.get_user(uid) or await bot.client.fetch_user(uid)
                        await u.send(f"⚠️ Dziś miał być post dla **{pr.get('nazwa', profil)}**, ale profil nie ma adresu webhooka z Make.com.\n"
                                     "Panel → 📘 Facebook → wybierz profil → wklej webhook ze scenariusza Make.")
                    except Exception:  # noqa: BLE001
                        pass
            continue
        if any(z.get("profil") == profil and str(z.get("t", "")).startswith(dzis) for z in (bot.dane.get("fb_szkice") or {}).values()):
            pr["szkic_ost"] = dzis  # szkic na dziś już był (np. wysłany ręcznie) – nie dubluj
            continue
        sw = S.swieto_dzis(teraz.date()) if pr["auto"].get("swieta") and profil != "webdroonix" else None  # Webdroonix: święta w codziennie()
        planowy = pr["auto"].get("sezon") and teraz.weekday() in (h.get("dni") or []) and int(h.get("godz", 9)) <= teraz.hour <= 22
        swiateczny = sw and int(h.get("godz", 9)) <= teraz.hour <= 22
        if not (planowy or swiateczny) or pr.get("szkic_ost") == dzis:
            continue
        try:
            tekst = await napisz_szkic(bot, profil, swieto=sw if swiateczny else None)
            if pr.get("akceptacja", profil != "webdroonix"):
                await wyslij_do_akceptacji(bot, profil, tekst)
            else:
                await wyslij(bot, tekst, pr.get("link"), None, "sezon", profil)
            pr["szkic_ost"] = dzis  # dopiero po sukcesie – po błędzie ponowna próba za godzinę
            pr.update(pr.pop("_wybor", None) or {})  # licznik promocji / data ostatnich nowości
        except Exception as err:  # noqa: BLE001
            _LOGGER.warning("Post sezonowy %s: %s (spróbuję za godzinę)", profil, err)
    await bot.zapisz()


def rejestruj(c, bot) -> None:
    import nextcord

    async def _klik(inter: nextcord.Interaction) -> None:
        if inter.type != nextcord.InteractionType.component:
            return
        cid = (inter.data or {}).get("custom_id", "")
        if not cid.startswith("fbz:"):
            return
        _, co, sid = cid.split(":", 2)
        if inter.user.id not in getattr(bot, "wlasciciele", set()) and not bot.wolno(inter.user.id):
            return await inter.response.send_message("🔒 Tylko właściciel.", ephemeral=True)
        sz = (bot.dane.get("fb_szkice") or {}).get(sid)
        if not sz or sz.get("status") != "czeka":
            return await inter.response.send_message("Ten szkic jest już załatwiony.", ephemeral=True)
        pr = ust(bot, sz["profil"])
        await inter.response.defer()
        try:
            if co == "ok":
                await wyslij(bot, sz["tekst"], pr.get("link"), sz.get("obraz"), "akceptacja", sz["profil"])
                sz["status"] = "opublikowany"
                e = _embed_szkic(pr, sz["tekst"], sz.get("obraz"))
                e.title, e.colour = f"✅ Opublikowane na {pr.get('nazwa')}", nextcord.Colour(0x1877F2)
                await inter.message.edit(embed=e, view=None)
            elif co == "inny":
                sz["tekst"] = await napisz_szkic(bot, sz["profil"])
                await inter.message.edit(embed=_embed_szkic(pr, sz["tekst"], sz.get("obraz")), view=_przyciski(sid))
            else:
                sz["status"] = "pominiety"
                e = _embed_szkic(pr, sz["tekst"], None)
                e.title, e.colour = "❌ Pominięty", nextcord.Colour(0x777777)
                await inter.message.edit(embed=e, view=None)
        except Exception as err:  # noqa: BLE001
            _LOGGER.warning("Akceptacja posta: %s", err)
            await inter.followup.send(f"⚠️ {err}")
        szk = bot.dane.get("fb_szkice") or {}
        for k in [k for k, v in szk.items() if v.get("status") != "czeka"][:-20]:
            szk.pop(k, None)
        await bot.zapisz()

    c.add_listener(_klik, "on_interaction")
