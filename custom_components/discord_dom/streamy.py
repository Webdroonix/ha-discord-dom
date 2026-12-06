"""Powiadomienia: ktoś zaczął stream (YouTube / Twitch / Kick) albo wrzucił film na YouTube.

Bez kluczy API: YouTube – kanał RSS (nowe filmy) i strona /live, Twitch – strona kanału (isLiveBroadcast),
Kick – publiczne API kanału. Sprawdzanie co 3 minuty. Przy dodaniu stan jest zapamiętywany po cichu (bez zalewu starych filmów).
"""
from __future__ import annotations

import asyncio
import logging
import re
import secrets

import nextcord

from homeassistant.helpers.aiohttp_client import async_get_clientsession

_LOGGER = logging.getLogger(__name__)
UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0 Safari/537.36",
      "Accept-Language": "pl-PL,pl;q=0.9,en;q=0.8", "Cookie": "SOCS=CAI"}  # SOCS = pominięcie strony zgody YouTube (UE)
PLATFORMY = {"youtube": ("YouTube", 0xFF0000, "▶️"), "twitch": ("Twitch", 0x9146FF, "🟣"), "kick": ("Kick", 0x53FC18, "🟢")}
MAX = 100
LIMIT_OSOBA = 10
KATEGORIA = "📺 PROMO"
KANALY_PLATFORM = {"youtube": ("▶️┃youtube", "Nowe filmy i streamy z YouTube – kanały ludzi z serwera 📣"),
                   "twitch": ("🟣┃twitch", "Kto z serwera teraz streamuje na Twitchu 🟣"),
                   "kick": ("🟢┃kick", "Kto z serwera teraz streamuje na Kicku 🟢")}


async def utworz_kanaly(bot, g: nextcord.Guild) -> dict:
    """Kategoria 📺 PROMO z osobnym kanałem dla każdej platformy (pisze tylko bot)."""
    dane = bot.serwer(g.id)
    mapa = dane.setdefault("streamy_kanaly", {})
    kat = g.get_channel(int(dane.get("streamy_kat") or 0)) or nextcord.utils.get(g.categories, name=KATEGORIA)
    if kat is None:
        kat = await g.create_category(KATEGORIA, reason="Kanały promo", overwrites={
            g.default_role: nextcord.PermissionOverwrite(send_messages=False, add_reactions=True),
            g.me: nextcord.PermissionOverwrite(view_channel=True, send_messages=True, embed_links=True, mention_everyone=True)})
    dane["streamy_kat"] = kat.id
    for p, (nazwa, temat) in KANALY_PLATFORM.items():
        ch = g.get_channel(int(mapa.get(p) or 0))
        if ch is None:
            ch = await g.create_text_channel(nazwa, category=kat, topic=temat, reason="Kanały promo")
        mapa[p] = ch.id
    await bot.zapisz()
    return mapa


def kanal_dla(bot, gid: int, platforma: str, kanal_id: int | None) -> int:
    if kanal_id:
        return int(kanal_id)
    k = ((bot.dane["serwery"].get(str(gid)) or {}).get("streamy_kanaly") or {}).get(platforma)
    if not k:
        raise ValueError("Wybierz kanał albo najpierw utwórz kanały promo (YouTube/Twitch/Kick)")
    return int(k)


def _nazwa(tekst: str, platforma: str) -> str:
    """Link albo nazwa → sama nazwa kanału (@handle, slug, UC… dla YouTube)."""
    t = tekst.strip().strip("<>").rstrip("/")
    if platforma == "youtube":
        m = re.search(r"youtube\.com/(?:channel/(UC[\w-]{22})|(@[\w.-]+)|c/([\w.-]+)|user/([\w.-]+))", t)
        if m:
            return next(x for x in m.groups() if x)
        return t if t.startswith(("@", "UC")) else "@" + t
    m = re.search(r"(?:twitch\.tv|kick\.com)/([\w-]+)", t)
    return (m.group(1) if m else t.lstrip("@")).lower()


def rozbij(tekst: str, domyslna: str) -> list[tuple[str, str]]:
    """Kilka linków/nazw (linie, przecinki, spacje) → [(platforma, tekst)]; platforma z linku, inaczej domyślna."""
    out = []
    for kawalek in re.split(r"[\s,;]+", tekst.strip()):
        k = kawalek.strip().strip("<>")
        if not k:
            continue
        if re.search(r"youtube\.com|youtu\.be", k, re.I):
            p = "youtube"
        elif re.search(r"twitch\.tv", k, re.I):
            p = "twitch"
        elif re.search(r"kick\.com", k, re.I):
            p = "kick"
        else:
            p = domyslna
        if (p, k) not in out:
            out.append((p, k))
    return out[:MAX]


async def dodaj_wiele(bot, g: nextcord.Guild, tekst: str, domyslna: str, kanal_id: int | None, ping: str = "",
                      osoba: nextcord.Member | None = None) -> list[dict]:
    wyniki = []
    for p, k in rozbij(tekst, domyslna):
        try:
            if osoba is not None:
                moje = [x for x in bot.serwer(g.id).get("streamy", []) if x.get("osoba") == str(osoba.id)]
                if len(moje) >= LIMIT_OSOBA:
                    raise ValueError(f"Masz już {LIMIT_OSOBA} kanały – usuń któryś: /promuj usun")
            w = await dodaj(bot, g, p, k, kanal_dla(bot, g.id, p, kanal_id), ping, osoba)
            wyniki.append({"ok": True, "platforma": p, "pokaz": w["pokaz"], "live": w["live"]})
        except Exception as err:  # noqa: BLE001
            wyniki.append({"ok": False, "platforma": p, "pokaz": k[:60], "blad": str(err)[:120]})
    return wyniki


async def _get(hass, url: str, jsonem: bool = False):
    s = async_get_clientsession(hass)
    async with s.get(url, headers={**UA, **({"Accept": "application/json"} if jsonem else {})}, timeout=20) as r:
        if r.status != 200:
            raise ValueError(f"{url} → {r.status}")
        return await (r.json(content_type=None) if jsonem else r.text())


async def yt_id(hass, nazwa: str) -> tuple[str, str]:
    if nazwa.startswith("UC") and len(nazwa) == 24:
        url = f"https://www.youtube.com/channel/{nazwa}"
    elif nazwa.startswith("@"):
        url = f"https://www.youtube.com/{nazwa}"
    else:
        url = f"https://www.youtube.com/c/{nazwa}"
    h = await _get(hass, url)
    m = re.search(r'"externalId":"(UC[\w-]{22})"', h) or re.search(r'<link rel="canonical" href="https://www\.youtube\.com/channel/(UC[\w-]{22})"', h)
    if not m:
        raise ValueError("Nie znalazłem kanału YouTube")
    t = re.search(r'<meta property="og:title" content="([^"]+)"', h)
    return m.group(1), (t.group(1) if t else nazwa)


async def stan(hass, w: dict) -> dict:
    """Zwraca {"live": bool, "live_id", "tytul", "link", "obraz", "film": (id, tytul, link) | None}."""
    p = w["platforma"]
    if p == "youtube":
        cid = w["cid"]
        out: dict = {"live": False, "film": None}
        rss = await _get(hass, f"https://www.youtube.com/feeds/videos.xml?channel_id={cid}")
        m = re.search(r"<entry>.*?<yt:videoId>([\w-]+)</yt:videoId>.*?<title>(.*?)</title>", rss, re.S)
        if m:
            import html as H

            out["film"] = (m.group(1), H.unescape(m.group(2)), f"https://www.youtube.com/watch?v={m.group(1)}")
        h = await _get(hass, f"https://www.youtube.com/channel/{cid}/live")
        kan = re.search(r'<link rel="canonical" href="https://www\.youtube\.com/watch\?v=([\w-]+)"', h)
        if kan and '"isLive":true' in h and '"isUpcoming":true' not in h:
            t = re.search(r'<meta name="title" content="([^"]+)"', h)
            import html as H

            out.update(live=True, live_id=kan.group(1), tytul=H.unescape(t.group(1)) if t else "Na żywo",
                       link=f"https://www.youtube.com/watch?v={kan.group(1)}", obraz=f"https://i.ytimg.com/vi/{kan.group(1)}/hqdefault_live.jpg")
        return out
    if p == "twitch":
        # publiczne GQL Twitcha (strona kanału nie zawiera już isLiveBroadcast)
        sess = async_get_clientsession(hass)
        q = {"query": '{user(login:"%s"){stream{id title}}}' % re.sub(r"[^\w]", "", w["nazwa"]).lower()}
        async with sess.post("https://gql.twitch.tv/gql", json=q, timeout=20,
                             headers={"Client-Id": "kimne78kx3ncx6brgo4mv6wki5h1ko", "User-Agent": UA["User-Agent"]}) as r:
            if r.status != 200:
                raise ValueError(f"twitch gql → {r.status}")
            st = (((await r.json(content_type=None)).get("data") or {}).get("user") or {}).get("stream")
        live = bool(st)
        return {"live": live, "live_id": "live" if live else None, "tytul": (st or {}).get("title") or "",
                "link": f"https://www.twitch.tv/{w['nazwa']}",
                "obraz": f"https://static-cdn.jtvnw.net/previews-ttv/live_user_{w['nazwa']}-640x360.jpg", "film": None}
    d = await _get(hass, f"https://kick.com/api/v2/channels/{w['nazwa']}", True)
    ls = d.get("livestream") or {}
    return {"live": bool(ls), "live_id": str(ls.get("id")) if ls else None, "tytul": ls.get("session_title") or "",
            "link": f"https://kick.com/{w['nazwa']}", "obraz": ((ls.get("thumbnail") or {}).get("url")) if ls else None, "film": None}


async def dodaj(bot, g: nextcord.Guild, platforma: str, tekst: str, kanal_id: int, ping: str = "",
                osoba: nextcord.Member | None = None) -> dict:
    dane = bot.serwer(g.id)
    lista = dane.setdefault("streamy", [])
    if len(lista) >= MAX:
        raise ValueError(f"Maksymalnie {MAX} obserwowanych")
    if platforma not in PLATFORMY:
        raise ValueError("Wybierz YouTube, Twitch albo Kick")
    nazwa = _nazwa(tekst, platforma)
    if not re.fullmatch(r"@?[\w.-]{2,60}", nazwa):
        raise ValueError("Zła nazwa kanału")
    w = {"id": secrets.token_hex(4), "platforma": platforma, "nazwa": nazwa, "pokaz": nazwa, "kanal": int(kanal_id),
         "ping": ping if ping in ("", "everyone", "here") or ping.isdigit() else "", "live": False, "live_id": None, "film": None,
         "osoba": str(osoba.id) if osoba else None, "osoba_nazwa": osoba.display_name if osoba else None}
    if platforma == "youtube":
        w["cid"], w["pokaz"] = await yt_id(bot.hass, nazwa)
    elif platforma == "kick":
        d = await _get(bot.hass, f"https://kick.com/api/v2/channels/{nazwa}", True)
        w["pokaz"] = (d.get("user") or {}).get("username") or nazwa
    s = await stan(bot.hass, w)  # stan startowy po cichu
    w["live"], w["live_id"] = s["live"], s.get("live_id")
    w["film"] = s["film"][0] if s.get("film") else None
    if any(x["platforma"] == platforma and x["nazwa"] == nazwa for x in lista):
        raise ValueError("Ten kanał już jest obserwowany")
    lista.append(w)
    await bot.zapisz()
    return w


async def _oglos(bot, g: nextcord.Guild, w: dict, s: dict, film: bool) -> None:
    ch = g.get_channel(int(w["kanal"]))
    if not isinstance(ch, nextcord.TextChannel):
        return
    nazwa, kolor, ikona = PLATFORMY[w["platforma"]]
    if film:
        fid, tytul, link = s["film"]
        e = nextcord.Embed(title=tytul[:256], url=link, color=kolor, description=f"🎬 **{w['pokaz']}** wrzucił(a) nowy film na YouTube!"
                           + (f"\n👤 kanał <@{w['osoba']}> z naszego serwera" if w.get("osoba") else ""))
        e.set_image(url=f"https://i.ytimg.com/vi/{fid}/hqdefault.jpg")
    else:
        link = s["link"]
        e = nextcord.Embed(title=(s.get("tytul") or f"{w['pokaz']} na żywo")[:256], url=link, color=kolor,
                           description=f"🔴 **{w['pokaz']}** właśnie odpala **stream** na {nazwa}!"
                           + (f"\n👤 <@{w['osoba']}> z naszego serwera – wpadnijcie wesprzeć! 💜" if w.get("osoba") else ""))
        if s.get("obraz"):
            e.set_image(url=s["obraz"])
    e.set_footer(text=f"{ikona} {nazwa}")
    v = nextcord.ui.View()
    v.add_item(nextcord.ui.Button(label="Oglądaj" if not film else "Obejrzyj film", url=link, emoji="📺"))
    p = w.get("ping") or ""
    tresc = "@everyone" if p == "everyone" else "@here" if p == "here" else (f"<@&{p}>" if p.isdigit() else None)
    await ch.send(content=tresc, embed=e, view=v,
                  allowed_mentions=nextcord.AllowedMentions(everyone=p in ("everyone", "here"), roles=p.isdigit(), users=False))


MULTI: dict[tuple[int, str], dict] = {}  # (gid, osoba/nazwa) -> {"msg", "t", "plat"} – jedno ogłoszenie na multistream
OKNO_MULTI = 45 * 60


def _klucz(w: dict) -> str:
    return "o:" + w["osoba"] if w.get("osoba") else "n:" + (w.get("pokaz") or w["nazwa"]).lower().lstrip("@")


def _embed_live(pary: list[tuple[dict, dict]]) -> tuple[nextcord.Embed, nextcord.ui.View]:
    """Jedno ogłoszenie dla wszystkich platform, na których osoba jest teraz live."""
    w0, s0 = pary[0]
    nazwy = [PLATFORMY[w["platforma"]][0] for w, _ in pary]
    multi = len(pary) > 1
    kolor = PLATFORMY[w0["platforma"]][1]
    opis = (f"🔴 **{w0['pokaz']}** właśnie odpala **{'multistream' if multi else 'stream'}** na {' + '.join(nazwy)}!")
    if w0.get("osoba"):
        opis += f"\n👤 <@{w0['osoba']}> z naszego serwera – wpadnijcie wesprzeć! 💜"
    e = nextcord.Embed(title=(s0.get("tytul") or f"{w0['pokaz']} na żywo")[:256], url=s0["link"], color=kolor, description=opis)
    obraz = next((s.get("obraz") for _, s in pary if s.get("obraz")), None)
    if obraz:
        e.set_image(url=obraz)
    e.set_footer(text=" · ".join(f"{PLATFORMY[w['platforma']][2]} {PLATFORMY[w['platforma']][0]}" for w, _ in pary))
    v = nextcord.ui.View()
    for w, s in pary:
        v.add_item(nextcord.ui.Button(label=f"Oglądaj na {PLATFORMY[w['platforma']][0]}", url=s["link"], emoji=PLATFORMY[w["platforma"]][2]))
    return e, v


async def _oglos_live(bot, g: nextcord.Guild, klucz: str, pary: list[tuple[dict, dict]]) -> None:
    teraz = asyncio.get_running_loop().time()
    stare = MULTI.get((g.id, klucz))
    e, v = _embed_live(pary)
    if stare and teraz - stare["t"] < OKNO_MULTI:
        try:  # druga/trzecia platforma doszła – dopisz do tego samego ogłoszenia
            await stare["msg"].edit(embed=e, view=v)
            stare["t"] = teraz
            return
        except nextcord.HTTPException:
            pass
    w0 = pary[0][0]
    ch = g.get_channel(int(w0["kanal"]))
    if not isinstance(ch, nextcord.TextChannel):
        return
    p = w0.get("ping") or ""
    tresc = "@everyone" if p == "everyone" else "@here" if p == "here" else (f"<@&{p}>" if p.isdigit() else None)
    msg = await ch.send(content=tresc, embed=e, view=v,
                        allowed_mentions=nextcord.AllowedMentions(everyone=p in ("everyone", "here"), roles=p.isdigit(), users=False))
    MULTI[(g.id, klucz)] = {"msg": msg, "t": teraz}
    from . import fb as FB

    nazwy = " + ".join(PLATFORMY[w["platforma"]][0] for w, _ in pary)
    await FB.auto(bot, "streamy", f"🔴 {w0['pokaz']} właśnie streamuje na {nazwy}!\n{pary[0][1].get('tytul') or ''}\n\nWpadnijcie wesprzeć 💜", pary[0][1]["link"])


async def sprawdz(bot) -> None:
    if not bot.client.is_ready():
        return
    zmiana = False
    for g in bot.client.guilds:
        lista = list((bot.dane["serwery"].get(str(g.id)) or {}).get("streamy", []))
        stany: dict[str, dict] = {}
        startuja: set[str] = set()
        for w in lista:
            try:
                s = await stan(bot.hass, w)
            except Exception as err:  # noqa: BLE001
                _LOGGER.debug("Stream %s/%s: %s", w["platforma"], w["nazwa"], err)
                await asyncio.sleep(1)
                continue
            stany[w["id"]] = s
            if s["live"]:
                w["off"] = 0
                if not w["live"] or (s.get("live_id") and s.get("live_id") != w.get("live_id") and w["platforma"] != "twitch"):
                    startuja.add(_klucz(w))
                    if not w["live"]:
                        bot.hass.bus.async_fire("discord_dom_live", {"platforma": w["platforma"], "nazwa": w.get("pokaz") or w["nazwa"]})
                if not w["live"] or s.get("live_id") != w.get("live_id"):
                    w["live"], w["live_id"] = True, s.get("live_id")
                    zmiana = True
            elif w["live"]:
                # koniec streamu dopiero po 3 kolejnych sprawdzeniach offline (~9 min) – bez podwójnych ogłoszeń
                w["off"] = w.get("off", 0) + 1
                if w["off"] >= 3:
                    w["live"], w["live_id"], w["off"] = False, None, 0
                zmiana = True
            if s.get("film") and s["film"][0] != w.get("film"):
                if s["film"][0] != s.get("live_id"):  # live też trafia do RSS – nie ogłaszaj dwa razy
                    await _oglos(bot, g, w, s, True)
                w["film"] = s["film"][0]
                zmiana = True
            await asyncio.sleep(1)
        for klucz in startuja:
            pary = [(w, stany[w["id"]]) for w in lista if _klucz(w) == klucz and w["id"] in stany and stany[w["id"]]["live"]]
            if pary:
                try:
                    await _oglos_live(bot, g, klucz, pary)
                except nextcord.HTTPException as err:
                    _LOGGER.debug("Ogłoszenie streamu: %s", err)
    if zmiana:
        await bot.zapisz()


def _raport(wyn: list[dict]) -> str:
    if not wyn:
        return "😕 Nic nie podałeś."
    return "\n".join((f"✅ {PLATFORMY[x['platforma']][2]} **{x['pokaz']}**" + (" 🔴 live" if x.get("live") else "")) if x["ok"]
                     else f"❌ {x['pokaz']} – {x['blad']}" for x in wyn)[:1900]


def rejestruj(c: nextcord.Client, bot) -> None:
    from .serwer import _moze

    @c.slash_command(name="streamy", description="Powiadomienia o streamach i filmach (YouTube / Twitch / Kick)", contexts=[nextcord.InteractionContextType.guild])
    async def streamy(inter: nextcord.Interaction):
        pass

    @streamy.subcommand(name="dodaj", description="Ogłaszaj, gdy ktoś zacznie stream albo wrzuci film (domownicy/admin)")
    async def dodaj_cmd(inter: nextcord.Interaction,
                        platforma: str = nextcord.SlashOption(description="Dla samych nazw (z linków bot pozna sam)",
                                                              choices={"▶️ YouTube": "youtube", "🟣 Twitch": "twitch", "🟢 Kick": "kick"}),
                        kto: str = nextcord.SlashOption(description="Link(i) albo nazwy – kilka oddziel spacją lub przecinkiem"),
                        kanal: nextcord.TextChannel = nextcord.SlashOption(description="Gdzie ogłaszać? (puste = osobny kanał dla platformy)", required=False, default=None),
                        ping: nextcord.Role = nextcord.SlashOption(description="Kogo oznaczyć (opcjonalnie)", required=False, default=None)):
        if not _moze(bot, inter):
            return await inter.response.send_message("🔒 Tylko domownicy albo administrator serwera.", ephemeral=True)
        await inter.response.defer(ephemeral=True)
        p = ("everyone" if ping.is_default() else str(ping.id)) if ping else ""
        wyn = await dodaj_wiele(bot, inter.guild, kto, platforma, kanal.id if kanal else None, p)
        await inter.followup.send(_raport(wyn), ephemeral=True)

    @streamy.subcommand(name="kanaly", description="Utwórz osobne kanały ▶️youtube 🟣twitch 🟢kick w kategorii 📺 PROMO (domownicy/admin)")
    async def kanaly_cmd(inter: nextcord.Interaction):
        if not _moze(bot, inter):
            return await inter.response.send_message("🔒 Tylko domownicy albo administrator serwera.", ephemeral=True)
        await inter.response.defer(ephemeral=True)
        try:
            mapa = await utworz_kanaly(bot, inter.guild)
        except nextcord.Forbidden:
            return await inter.followup.send("⚠️ Brak uprawnień do tworzenia kanałów.", ephemeral=True)
        await inter.followup.send("✅ Kanały promo gotowe: " + " ".join(f"<#{v}>" for v in mapa.values())
                                  + "\nKażdy może dodać swój kanał komendą `/promuj`.", ephemeral=True)

    @c.slash_command(name="promuj", description="Promuj kanał YouTube / Twitch / Kick osoby z serwera 📣 (domownicy/admin)", contexts=[nextcord.InteractionContextType.guild])
    async def promuj(inter: nextcord.Interaction):
        pass

    @promuj.subcommand(name="dodaj", description=f"Dodaj kanał osoby – bot ogłosi jej streamy i filmy z oznaczeniem (max {LIMIT_OSOBA} na osobę)")
    async def promuj_dodaj(inter: nextcord.Interaction,
                           linki: str = nextcord.SlashOption(description="Link(i) do kanału – YouTube, Twitch, Kick"),
                           osoba: nextcord.Member = nextcord.SlashOption(description="Czyj to kanał? (puste = Twój)", required=False, default=None)):
        if not _moze(bot, inter):
            return await inter.response.send_message("🔒 Promować kanały mogą tylko domownicy i administratorzy.", ephemeral=True)
        dane = bot.serwer(inter.guild.id)
        if not dane.get("streamy_kanaly"):
            return await inter.response.send_message("📺 Najpierw utwórz kanały promo: `/streamy kanaly`.", ephemeral=True)
        if not re.search(r"youtube\.com|youtu\.be|twitch\.tv|kick\.com", linki, re.I):
            return await inter.response.send_message("🔗 Wklej pełny link do swojego kanału, np. `https://kick.com/twojanazwa`.", ephemeral=True)
        await inter.response.defer(ephemeral=True)
        kto = osoba or inter.user
        wyn = await dodaj_wiele(bot, inter.guild, linki, "youtube", None, "", kto)
        await inter.followup.send(_raport(wyn) + f"\n\nGdy {kto.mention} zacznie stream albo wrzuci film, bot ogłosi to na kanale promo 📣", ephemeral=True)

    @promuj.subcommand(name="lista", description="Promowane kanały osób z serwera")
    async def promuj_moje(inter: nextcord.Interaction):
        if not _moze(bot, inter):
            return await inter.response.send_message("🔒 Tylko domownicy albo administrator serwera.", ephemeral=True)
        l = [w for w in bot.serwer(inter.guild.id).get("streamy", []) if w.get("osoba")]
        await inter.response.send_message("\n".join(f"{PLATFORMY[w['platforma']][2]} **{w['pokaz']}** – <@{w['osoba']}> → <#{w['kanal']}>" for w in l)
                                          or "Nikt nie jest promowany. `/promuj dodaj`", ephemeral=True)

    @promuj.subcommand(name="usun", description="Usuń promowany kanał")
    async def promuj_usun(inter: nextcord.Interaction, nazwa: str = nextcord.SlashOption(description="Nazwa z /promuj lista")):
        if not _moze(bot, inter):
            return await inter.response.send_message("🔒 Tylko domownicy albo administrator serwera.", ephemeral=True)
        dane = bot.serwer(inter.guild.id)
        k = nazwa.strip().lower().lstrip("@")
        przed = len(dane.get("streamy", []))
        dane["streamy"] = [w for w in dane.get("streamy", []) if k not in (w["nazwa"].lower().lstrip("@"), w["pokaz"].lower())]
        await bot.zapisz()
        await inter.response.send_message("🗑️ Usunięte." if len(dane["streamy"]) < przed else "Nie znalazłem – sprawdź `/promuj moje`.", ephemeral=True)

    @streamy.subcommand(name="lista", description="Kogo obserwuję")
    async def lista_cmd(inter: nextcord.Interaction):
        l = bot.serwer(inter.guild.id).get("streamy", [])
        txt = "\n".join(f"{PLATFORMY[w['platforma']][2]} **{w['pokaz']}** → <#{w['kanal']}>{' 🔴 live' if w['live'] else ''}" for w in l)
        await inter.response.send_message(txt or "Nikogo nie obserwuję. `/streamy dodaj`", ephemeral=True)

    @streamy.subcommand(name="usun", description="Przestań obserwować (domownicy/admin)")
    async def usun_cmd(inter: nextcord.Interaction, kto: str = nextcord.SlashOption(description="Nazwa z /streamy lista")):
        if not _moze(bot, inter):
            return await inter.response.send_message("🔒 Tylko domownicy albo administrator serwera.", ephemeral=True)
        dane = bot.serwer(inter.guild.id)
        przed = len(dane.get("streamy", []))
        k = kto.strip().lower().lstrip("@")
        dane["streamy"] = [w for w in dane.get("streamy", []) if k not in (w["nazwa"].lower().lstrip("@"), w["pokaz"].lower())]
        await bot.zapisz()
        await inter.response.send_message("🗑️ Usunięte." if len(dane["streamy"]) < przed else "Nie znalazłem – sprawdź `/streamy lista`.", ephemeral=True)
