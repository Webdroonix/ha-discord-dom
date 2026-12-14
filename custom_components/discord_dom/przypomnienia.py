"""Przypomnienia (/przypomnij – dla każdego, na PV albo na kanale) i harmonogram wiadomości z panelu
(jednorazowo albo co dzień / tydzień / miesiąc, zwykły tekst albo ramka z tytułem, opcjonalny ping).
"""
from __future__ import annotations

import asyncio
from datetime import datetime, timedelta
import logging
import re
import secrets

import nextcord

from homeassistant.util import dt as dt_util

_LOGGER = logging.getLogger(__name__)
KOLOR = 0x22D3EE
POWTORZ = {"brak": "jednorazowo", "dzien": "codziennie", "tydzien": "co tydzień", "miesiac": "co miesiąc"}
LIMIT_OSOBA = 15


def kiedy(tekst: str) -> datetime | None:
    """„10m”, „2h”, „1d12h”, „18:30”, „jutro 9:00”, „24.12 17:00”, „24.12.2026 17:00”, „2026-12-24T17:00” → czas lokalny."""
    from .konkursy import czas

    t = (tekst or "").strip().lower()
    teraz = dt_util.now()
    if not t:
        return None
    dl = czas(t)
    if dl:
        return teraz + dl
    try:
        if "t" in t and re.fullmatch(r"\d{4}-\d{2}-\d{2}t\d{2}:\d{2}", t):
            return datetime.fromisoformat(t.upper()).replace(tzinfo=teraz.tzinfo)
    except ValueError:
        return None
    m = re.fullmatch(r"(?:(dzis|dziś|jutro|pojutrze)\s*)?(?:(\d{1,2})\.(\d{1,2})(?:\.(\d{4}))?\s+)?(?:o\s*)?(\d{1,2})(?::(\d{2}))?", t)
    if not m or (not m.group(1) and not m.group(2) and ":" not in t and "o" not in t):
        return None
    slowo, d, mies, rok, h, mi = m.groups()
    try:
        cel = teraz.replace(hour=int(h), minute=int(mi or 0), second=0, microsecond=0)
        if d:
            cel = cel.replace(year=int(rok) if rok else teraz.year, month=int(mies), day=int(d))
            if not rok and cel < teraz:
                cel = cel.replace(year=teraz.year + 1)
        elif slowo in ("jutro",):
            cel += timedelta(days=1)
        elif slowo == "pojutrze":
            cel += timedelta(days=2)
        elif cel <= teraz and not slowo:
            cel += timedelta(days=1)
    except ValueError:
        return None
    return cel


def _lista(bot) -> list:
    return bot.dane.setdefault("przypomnienia", [])


def plan(bot, gid: int) -> dict:
    return bot.serwer(gid).setdefault("plan", {})


def _nastepny(t: datetime, co: str) -> datetime | None:
    if co == "dzien":
        return t + timedelta(days=1)
    if co == "tydzien":
        return t + timedelta(days=7)
    if co == "miesiac":
        m = t.month % 12 + 1
        r = t.year + (t.month == 12)
        for dzien in (t.day, 30, 29, 28):
            try:
                return t.replace(year=r, month=m, day=dzien)
            except ValueError:
                continue
    return None


async def _wyslij_przyp(bot, p: dict) -> None:
    c = bot.client
    e = nextcord.Embed(title="⏰ Przypomnienie", description=p["tresc"][:3900], color=KOLOR)
    e.set_footer(text="Ustawione " + dt_util.parse_datetime(p["utworzono"]).strftime("%d.%m %H:%M"))
    if not p.get("pv") and p.get("kid"):
        ch = c.get_channel(int(p["kid"]))
        if ch is not None and ch.permissions_for(ch.guild.me).send_messages:
            await ch.send(content=f"<@{p['uid']}>", embed=e, allowed_mentions=nextcord.AllowedMentions(users=True, roles=False, everyone=False))
            return
    u = c.get_user(int(p["uid"])) or await c.fetch_user(int(p["uid"]))
    await u.send(embed=e)


async def wyslij_plan(bot, g: nextcord.Guild, w: dict) -> None:
    ch = g.get_channel(int(w.get("kanal") or 0))
    if not isinstance(ch, (nextcord.TextChannel, nextcord.VoiceChannel, nextcord.Thread)):
        raise ValueError("Kanał nie istnieje")
    if not ch.permissions_for(g.me).send_messages:
        raise ValueError(f"Bot nie może pisać na #{ch.name}")
    ping = w.get("ping") or ""
    content = "@everyone" if ping == "everyone" else (f"<@&{ping}>" if ping else None)
    am = nextcord.AllowedMentions(everyone=ping == "everyone", roles=bool(ping and ping != "everyone"), users=True)
    if w.get("tytul"):
        try:
            kol = int(str(w.get("kolor") or "#22d3ee").lstrip("#"), 16)
        except ValueError:
            kol = KOLOR
        e = nextcord.Embed(title=w["tytul"][:250], description=w["tresc"][:3900], color=kol)
        if w.get("obraz"):
            e.set_image(url=w["obraz"])
        await ch.send(content=content, embed=e, allowed_mentions=am)
    else:
        await ch.send(content=((content + "\n") if content else "") + w["tresc"][:1900], allowed_mentions=am)


async def _petla(bot) -> None:
    c = bot.client
    while not c.is_closed():
        teraz = dt_util.now()
        # przypomnienia
        lista = _lista(bot)
        gotowe = [p for p in lista if dt_util.parse_datetime(p["kiedy"]) <= teraz]
        for p in gotowe:
            try:
                await _wyslij_przyp(bot, p)
            except Exception as err:  # noqa: BLE001
                _LOGGER.warning("Przypomnienie dla %s: %s", p.get("uid"), err)
            lista.remove(p)
        # harmonogram
        zmiana = bool(gotowe)
        for g in list(c.guilds):
            for wid, w in list(plan(bot, g.id).items()):
                if not w.get("wl", True) or not w.get("kiedy"):
                    continue
                t = dt_util.parse_datetime(w["kiedy"])
                if t > teraz:
                    continue
                zmiana = True
                try:
                    if teraz - t < timedelta(hours=6):  # po długiej przerwie nie zalewamy kanału zaległościami
                        await wyslij_plan(bot, g, w)
                    w["ostatnio"] = teraz.isoformat(timespec="seconds")
                    w["blad"] = ""
                except Exception as err:  # noqa: BLE001
                    w["blad"] = str(err)[:200]
                    _LOGGER.warning("Harmonogram %s: %s", wid, err)
                nast = _nastepny(t, w.get("powtarzaj") or "brak")
                while nast and nast <= teraz:
                    nast = _nastepny(nast, w["powtarzaj"])
                if nast:
                    w["kiedy"] = nast.isoformat(timespec="minutes")
                else:
                    w["wl"] = False
                    w["kiedy"] = ""
        if zmiana:
            await bot.zapisz()
        await asyncio.sleep(15)


async def panel(bot, g: nextcord.Guild, akcja: str, d: dict):
    pl = plan(bot, g.id)
    if akcja == "plan":
        out = [{"id": k, **{x: v for x, v in w.items()}, "kanal": str(w.get("kanal") or ""), "ping": str(w.get("ping") or "")} for k, w in pl.items()]
        out.sort(key=lambda x: (not x.get("wl", True), x.get("kiedy") or "9999"))
        gid = str(g.id)
        przyp = [{"kto": getattr(g.get_member(int(p["uid"])), "display_name", p["uid"]), "kiedy": p["kiedy"], "pv": p.get("pv"),
                  "tresc": p["tresc"][:120]} for p in _lista(bot) if p.get("gid") == gid]
        return {"lista": out, "przypomnienia": sorted(przyp, key=lambda x: x["kiedy"])[:50], "powtorz": POWTORZ}
    if akcja in ("plan_dodaj", "plan_zmien"):
        tresc = str(d.get("tresc") or "").strip()
        if not tresc:
            raise ValueError("Napisz treść wiadomości")
        t = kiedy(str(d.get("kiedy") or ""))
        if not t:
            raise ValueError("Podaj datę i godzinę")
        if t < dt_util.now() - timedelta(minutes=1):
            raise ValueError("Ta godzina już minęła")
        if not g.get_channel(int(d.get("kanal") or 0)):
            raise ValueError("Wybierz kanał")
        obraz = str(d.get("obraz") or "").strip()[:400]
        if obraz and not obraz.startswith("https://"):
            raise ValueError("Obrazek musi być linkiem https://")
        ping = str(d.get("ping") or "")
        if ping and ping != "everyone" and not g.get_role(int(ping) if ping.isdigit() else 0):
            raise ValueError("Nie ma takiej rangi do oznaczenia")
        wid = str(d.get("id") or "") if akcja == "plan_zmien" else secrets.token_hex(4)
        if akcja == "plan_zmien" and wid not in pl:
            raise ValueError("Nie ma takiej wiadomości")
        pl[wid] = {"kanal": int(d["kanal"]), "tresc": tresc[:3900], "tytul": str(d.get("tytul") or "").strip()[:250],
                   "kolor": str(d.get("kolor") or "#22d3ee")[:7], "obraz": obraz, "ping": ping,
                   "powtarzaj": d.get("powtarzaj") if d.get("powtarzaj") in POWTORZ else "brak",
                   "kiedy": t.isoformat(timespec="minutes"), "wl": True, "ostatnio": (pl.get(wid) or {}).get("ostatnio", ""), "blad": ""}
        await bot.zapisz()
        return {"id": wid}
    if akcja == "plan_usun":
        pl.pop(str(d.get("id")), None)
        await bot.zapisz()
        return True
    if akcja == "plan_wl":
        w = pl.get(str(d.get("id")))
        if not w:
            raise ValueError("Nie ma takiej wiadomości")
        if d.get("wl") and (not w.get("kiedy") or dt_util.parse_datetime(w["kiedy"]) < dt_util.now()):
            raise ValueError("Ustaw nową datę – stara już minęła")
        w["wl"] = bool(d.get("wl"))
        await bot.zapisz()
        return True
    if akcja == "plan_teraz":
        w = pl.get(str(d.get("id")))
        if not w:
            raise ValueError("Nie ma takiej wiadomości")
        await wyslij_plan(bot, g, w)
        w["ostatnio"] = dt_util.now().isoformat(timespec="seconds")
        await bot.zapisz()
        return True
    raise ValueError("Nieznana akcja")


def rejestruj(c: nextcord.Client, bot) -> None:
    stan = {"start": False}

    async def _gotowy() -> None:
        if not stan["start"]:
            stan["start"] = True
            c.loop.create_task(_petla(bot))

    def _moje(uid: int) -> list:
        return sorted((p for p in _lista(bot) if p["uid"] == str(uid)), key=lambda p: p["kiedy"])

    def _widok(uid: int) -> tuple[nextcord.Embed, nextcord.ui.View]:
        moje = _moje(uid)
        opis = "\n".join(f"`{i + 1}.` <t:{int(dt_util.parse_datetime(p['kiedy']).timestamp())}:R> {'📩' if p.get('pv') else '💬'} {p['tresc'][:80]}"
                         for i, p in enumerate(moje[:10])) or "Nie masz żadnych przypomnień. Dodaj: `/przypomnij`"
        e = nextcord.Embed(title="⏰ Twoje przypomnienia", description=opis, color=KOLOR)
        v = nextcord.ui.View(timeout=None, auto_defer=False)
        for i, p in enumerate(moje[:10]):
            v.add_item(nextcord.ui.Button(label=f"🗑️ {i + 1}", style=nextcord.ButtonStyle.secondary, custom_id=f"prz:usun:{p['id']}"))
        return e, v

    async def _klik(inter: nextcord.Interaction) -> None:
        if inter.type != nextcord.InteractionType.component:
            return
        cid = (inter.data or {}).get("custom_id", "")
        if not cid.startswith("prz:usun:"):
            return
        pid = cid.split(":", 2)[2]
        lista = _lista(bot)
        for p in list(lista):
            if p["id"] == pid and p["uid"] == str(inter.user.id):
                lista.remove(p)
        await bot.zapisz()
        e, v = _widok(inter.user.id)
        await inter.response.edit_message(embed=e, view=v)

    @c.slash_command(name="przypomnij", description="Przypomnę Ci o czymś – na PV albo tutaj na kanale ⏰")
    async def przypomnij(inter: nextcord.Interaction,
                         za: str = nextcord.SlashOption(name="kiedy", description="Np. 10m, 2h, 1d, 18:30, jutro 9:00, 24.12 17:00", max_length=40),
                         tresc: str = nextcord.SlashOption(description="O czym przypomnieć?", max_length=1000),
                         tutaj: bool = nextcord.SlashOption(description="Przypomnij na tym kanale (domyślnie na PV)", required=False, default=False)):
        t = kiedy(za)
        if not t:
            return await inter.response.send_message("⏰ Nie rozumiem czasu. Przykłady: `10m`, `2h`, `1d`, `18:30`, `jutro 9:00`, `24.12 17:00`.", ephemeral=True)
        if t <= dt_util.now():
            return await inter.response.send_message("⏰ Ta godzina już minęła.", ephemeral=True)
        if t > dt_util.now() + timedelta(days=366):
            return await inter.response.send_message("⏰ Najdalej rok do przodu.", ephemeral=True)
        if len(_moje(inter.user.id)) >= LIMIT_OSOBA:
            return await inter.response.send_message(f"⏰ Masz już {LIMIT_OSOBA} przypomnień – usuń któreś: `/przypomnienia`.", ephemeral=True)
        na_kanale = bool(tutaj and inter.guild)
        _lista(bot).append({"id": secrets.token_hex(4), "uid": str(inter.user.id), "gid": str(inter.guild.id) if inter.guild else "",
                            "kid": str(inter.channel.id) if na_kanale else "", "pv": not na_kanale, "tresc": tresc,
                            "kiedy": t.isoformat(timespec="seconds"), "utworzono": dt_util.now().isoformat(timespec="seconds")})
        await bot.zapisz()
        await inter.response.send_message(f"⏰ Przypomnę <t:{int(t.timestamp())}:R> (<t:{int(t.timestamp())}:f>) " + ("tutaj na kanale." if na_kanale else "na PV."),
                                          ephemeral=True)

    @c.slash_command(name="przypomnienia", description="Twoje przypomnienia (z usuwaniem)")
    async def przypomnienia(inter: nextcord.Interaction):
        e, v = _widok(inter.user.id)
        await inter.response.send_message(embed=e, view=v, ephemeral=True)

    c.add_listener(_gotowy, "on_ready")
    c.add_listener(_klik, "on_interaction")
