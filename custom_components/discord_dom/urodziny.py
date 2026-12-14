"""Urodziny: każdy wpisuje swoją datę (/urodziny ustaw), bot o wybranej godzinie składa życzenia na kanale
i na ten dzień daje rangę solenizanta (zabiera ją następnego dnia). Rok jest opcjonalny – bez niego wiek się nie pokazuje.
"""
from __future__ import annotations

import asyncio
from datetime import date
import logging

import nextcord

from homeassistant.util import dt as dt_util

_LOGGER = logging.getLogger(__name__)
KOLOR = 0xF472B6
DOMYSLNY = "🎂 Dziś urodziny obchodzi {osoby}! Wszystkiego najlepszego – zdrowia, szczęścia i samych dobrych dni! 🥳"
MIESIACE = ["stycznia", "lutego", "marca", "kwietnia", "maja", "czerwca", "lipca", "sierpnia", "września", "października", "listopada", "grudnia"]


def ust(bot, gid: int) -> dict:
    u = bot.serwer(gid).setdefault("urodziny", {})
    u.setdefault("wl", True)
    u.setdefault("kanal", None)
    u.setdefault("godzina", "09:00")
    u.setdefault("rola", None)
    u.setdefault("tekst", "")
    u.setdefault("lista", {})  # {uid: "MM-DD" albo "RRRR-MM-DD"}
    u.setdefault("ostatnio", "")
    u.setdefault("z_rola", [])  # komu dziś daliśmy rangę
    return u


def parsuj(tekst: str) -> str | None:
    """„24.12”, „24.12.2001”, „2001-12-24” → „12-24” / „2001-12-24” (sprawdza, czy taki dzień istnieje)."""
    t = (tekst or "").strip().replace("/", ".").replace(" ", "")
    try:
        if "-" in t:
            r, m, d = (int(x) for x in t.split("-"))
        else:
            cz = t.split(".")
            d, m = int(cz[0]), int(cz[1])
            r = int(cz[2]) if len(cz) > 2 and cz[2] else 0
        date(r or 2000, m, d)  # 2000 = rok przestępny, żeby 29.02 przeszło
    except (ValueError, IndexError):
        return None
    if r and not 1900 <= r <= dt_util.now().year:
        return None
    return f"{r:04d}-{m:02d}-{d:02d}" if r else f"{m:02d}-{d:02d}"


def ladnie(wpis: str) -> str:
    cz = wpis.split("-")
    m, d = int(cz[-2]), int(cz[-1])
    return f"{d} {MIESIACE[m - 1]}" + (f" {cz[0]}" if len(cz) == 3 else "")


def _dzien(wpis: str, rok: int) -> date:
    m, d = (int(x) for x in wpis.split("-")[-2:])
    if m == 2 and d == 29:
        try:
            return date(rok, 2, 29)
        except ValueError:
            return date(rok, 2, 28)  # w zwykłym roku świętujemy 28 lutego
    return date(rok, m, d)


def najblizsze(wpis: str) -> date:
    dzis = dt_util.now().date()
    d = _dzien(wpis, dzis.year)
    return d if d >= dzis else _dzien(wpis, dzis.year + 1)


def wiek(wpis: str) -> int | None:
    cz = wpis.split("-")
    return najblizsze(wpis).year - int(cz[0]) if len(cz) == 3 else None


def dzisiejsi(bot, g: nextcord.Guild) -> list[tuple[nextcord.Member, str]]:
    dzis = dt_util.now().date()
    out = []
    for uid, wpis in ust(bot, g.id)["lista"].items():
        m = g.get_member(int(uid))
        if m and _dzien(wpis, dzis.year) == dzis:
            out.append((m, wpis))
    return out


async def zloz_zyczenia(bot, g: nextcord.Guild, test: bool = False) -> int:
    u = ust(bot, g.id)
    ludzie = dzisiejsi(bot, g)
    if test and not ludzie:
        ludzie = [(g.me, "")]
    # ranga solenizanta: zabierz wczorajszym, daj dzisiejszym
    rola = g.get_role(int(u.get("rola") or 0))
    if rola and not test and rola < g.me.top_role:
        for uid in list(u["z_rola"]):
            m = g.get_member(int(uid))
            if m and rola in m.roles and m.id not in {x.id for x, _ in ludzie}:
                try:
                    await m.remove_roles(rola, reason="Koniec urodzin")
                except nextcord.HTTPException:
                    pass
        u["z_rola"] = []
        for m, _ in ludzie:
            try:
                await m.add_roles(rola, reason="Urodziny 🎂")
                u["z_rola"].append(str(m.id))
            except nextcord.HTTPException as err:
                _LOGGER.warning("Ranga urodzinowa: %s", err)
    if not ludzie:
        return 0
    ch = g.get_channel(int(u.get("kanal") or 0)) or g.system_channel
    if not isinstance(ch, nextcord.TextChannel) or not ch.permissions_for(g.me).send_messages:
        return 0
    osoby = ", ".join(m.mention for m, _ in ludzie)
    tekst = (u.get("tekst") or DOMYSLNY).replace("{osoby}", osoby).replace("{serwer}", g.name)
    lata = [f"**{m.display_name}** kończy {w} lat" for m, wp in ludzie if wp and (w := wiek(wp))]
    if lata:
        tekst += "\n🎉 " + " · ".join(lata)
    e = nextcord.Embed(title="🎂 Sto lat!" + (" (test)" if test else ""), description=tekst[:3800], color=KOLOR)
    if len(ludzie) == 1:
        e.set_thumbnail(url=ludzie[0][0].display_avatar.url)
    e.set_footer(text="Dodaj swoje urodziny: /urodziny ustaw")
    msg = await ch.send(content=None if test else osoby, embed=e,
                        allowed_mentions=nextcord.AllowedMentions(users=not test, roles=False, everyone=False))
    for em in ("🎂", "🎉"):
        try:
            await msg.add_reaction(em)
        except nextcord.HTTPException:
            pass
    bot.hass.bus.async_fire("discord_dom_urodziny", {"osoby": [m.display_name for m, _ in ludzie], "serwer": g.name, "test": test})
    return len(ludzie)


async def _petla(bot) -> None:
    c = bot.client
    while not c.is_closed():
        teraz = dt_util.now()
        dzis = teraz.date().isoformat()
        for g in list(c.guilds):
            u = ust(bot, g.id)
            if not u["wl"] or u["ostatnio"] == dzis or teraz.strftime("%H:%M") < (u.get("godzina") or "09:00"):
                continue
            u["ostatnio"] = dzis
            try:
                await zloz_zyczenia(bot, g)
            except Exception:  # noqa: BLE001
                _LOGGER.exception("Urodziny (%s)", g)
            await bot.zapisz()
        await asyncio.sleep(45)


async def panel(bot, g: nextcord.Guild, akcja: str, d: dict):
    u = ust(bot, g.id)
    if akcja == "urodziny":
        lista = []
        for uid, wpis in u["lista"].items():
            m = g.get_member(int(uid))
            nb = najblizsze(wpis)
            lista.append({"id": uid, "nazwa": m.display_name if m else f"(nie ma na serwerze) {uid}", "awatar": m.display_avatar.url if m else "",
                          "data": ladnie(wpis), "wpis": wpis, "za": (nb - dt_util.now().date()).days, "wiek": wiek(wpis), "jest": bool(m)})
        return {"wl": u["wl"], "kanal": str(u.get("kanal") or ""), "godzina": u.get("godzina") or "09:00", "rola": str(u.get("rola") or ""),
                "tekst": u.get("tekst") or "", "domyslny": DOMYSLNY, "lista": sorted(lista, key=lambda x: x["za"])}
    if akcja == "urodziny_ust":
        godz = str(d.get("godzina") or "09:00")[:5]
        if len(godz) != 5 or godz[2] != ":" or not godz.replace(":", "").isdigit() or not ("00:00" <= godz <= "23:59"):
            raise ValueError("Godzina w formacie GG:MM")
        u.update({"wl": bool(d.get("wl")), "kanal": int(d.get("kanal") or 0) or None, "godzina": godz,
                  "rola": int(d.get("rola") or 0) or None, "tekst": str(d.get("tekst") or "")[:800]})
        await bot.zapisz()
        return True
    if akcja == "urodziny_dodaj":
        wpis = parsuj(str(d.get("data") or ""))
        if not wpis:
            raise ValueError("Data jak 24.12 albo 24.12.2001")
        if not g.get_member(int(d.get("u") or 0)):
            raise ValueError("Wybierz osobę z serwera")
        u["lista"][str(int(d["u"]))] = wpis
        await bot.zapisz()
        return True
    if akcja == "urodziny_usun":
        u["lista"].pop(str(d.get("u")), None)
        await bot.zapisz()
        return True
    if akcja == "urodziny_test":
        return {"ile": await zloz_zyczenia(bot, g, test=True)}
    raise ValueError("Nieznana akcja")


def rejestruj(c: nextcord.Client, bot) -> None:
    stan = {"start": False}
    tylko_serwer = [nextcord.InteractionContextType.guild]

    async def _gotowy() -> None:
        if not stan["start"]:
            stan["start"] = True
            c.loop.create_task(_petla(bot))

    @c.slash_command(name="urodziny", description="Urodziny na serwerze – bot złoży Ci życzenia 🎂", contexts=tylko_serwer)
    async def urodziny(inter: nextcord.Interaction):
        pass

    @urodziny.subcommand(name="ustaw", description="Wpisz swoją datę urodzin (rok nie jest wymagany)")
    async def ur_ustaw(inter: nextcord.Interaction,
                       dzien: int = nextcord.SlashOption(description="Dzień (1–31)", min_value=1, max_value=31),
                       miesiac: int = nextcord.SlashOption(description="Miesiąc", choices={m.capitalize(): i + 1 for i, m in enumerate(
                           ["styczeń", "luty", "marzec", "kwiecień", "maj", "czerwiec", "lipiec", "sierpień", "wrzesień", "październik", "listopad", "grudzień"])}),
                       rok: int = nextcord.SlashOption(description="Rok (opcjonalnie – wtedy pokażemy, ile kończysz)", required=False, default=0,
                                                       min_value=1900, max_value=2030)):
        wpis = parsuj(f"{dzien}.{miesiac}.{rok}" if rok else f"{dzien}.{miesiac}")
        if not wpis:
            return await inter.response.send_message("📅 Taki dzień nie istnieje – sprawdź datę.", ephemeral=True)
        ust(bot, inter.guild.id)["lista"][str(inter.user.id)] = wpis
        await bot.zapisz()
        za = (najblizsze(wpis) - dt_util.now().date()).days
        await inter.response.send_message(f"🎂 Zapisane: **{ladnie(wpis)}**. " + ("To dziś – sto lat! 🥳" if za == 0 else f"Do urodzin zostało **{za}** dni."),
                                          ephemeral=True)

    @urodziny.subcommand(name="usun", description="Usuń swoją datę urodzin")
    async def ur_usun(inter: nextcord.Interaction):
        ust(bot, inter.guild.id)["lista"].pop(str(inter.user.id), None)
        await bot.zapisz()
        await inter.response.send_message("🗑️ Usunięte – nie będzie życzeń.", ephemeral=True)

    @urodziny.subcommand(name="lista", description="Najbliższe urodziny na serwerze")
    async def ur_lista(inter: nextcord.Interaction):
        g = inter.guild
        wpisy = []
        for uid, wpis in ust(bot, g.id)["lista"].items():
            m = g.get_member(int(uid))
            if m:
                wpisy.append(((najblizsze(wpis) - dt_util.now().date()).days, m, wpis))
        if not wpisy:
            return await inter.response.send_message("🎂 Nikt jeszcze nie wpisał urodzin. Zrób to pierwszy: `/urodziny ustaw`", ephemeral=True)
        wpisy.sort(key=lambda x: x[0])
        opis = "\n".join(f"{'🎉 **dziś**' if za == 0 else f'za **{za}** dni'} · {m.display_name} – {ladnie(w.split('-', 1)[1] if w.count('-') == 2 else w)}"
                         for za, m, w in wpisy[:15])
        await inter.response.send_message(embed=nextcord.Embed(title="🎂 Najbliższe urodziny", description=opis, color=KOLOR))

    c.add_listener(_gotowy, "on_ready")
