"""Świąteczny serwer Discord: budowa kanałów i ról, losowanie rang na 7 dni, powitania."""
from __future__ import annotations

import os
import io

from datetime import date, datetime, timedelta
import logging

import nextcord

from homeassistant.util import dt as dt_util

from . import swieta as S
from .const import STRONA

_LOGGER = logging.getLogger(__name__)
CZERWONY = 0xC0392B
KATEGORIA = "🎄 ŚWIĘTA"
KANALY = [
    ("📅┃kalendarz-adwentowy", "Codziennie nowe okienko kalendarza adwentowego, losowania rang i życzenia. Tylko bot tu pisze.", True),
    ("🎁┃prezenty-i-życzenia", "Pochwal się prezentem albo złóż życzenia 🎁", False),
    ("😂┃świąteczne-suchary", "Najgorsze świąteczne żarty – /zart pomoże 😄", False),
    ("⛄┃zimowe-zdjęcia", "Choinki, śnieg, pierniki – wrzucajcie zdjęcia ❄️", False),
    ("🥂┃sylwester", "Plany na Sylwestra i odliczanie – /sylwester", False),
    ("❄️┃zabawy", "Quiz dnia, śnieżki, wspólna choinka i Mikołajki – /quiz /sniezka /bombka /mikolajki", False),
]
GLOSOWE = ["🎶 Kolędowanie", "🍽️ Wigilia przy stole"]
ROLE = [
    ("🎅 Mikołaj tygodnia", 0xE53935),
    ("🛡️ Moderator świąteczny", 0x8E24AA),
    ("⭐ Gwiazdka", 0xFDD835),
    ("🧝 Elf", 0x43A047),
    ("☃️ Bałwanek", 0x81D4FA),
    ("🦌 Renifer", 0x8D6E63),
]
# (nazwa, miesiąc, dzień, godzina od, czas trwania h, kanał głosowy lub None, miejsce, opis)
WYDARZENIA = [
    ("🎅 Mikołajki", 12, 6, 18, 3, None, "W domu i pod poduszką 🎁", "Kto był grzeczny? Pochwalcie się prezentami na 🎁┃prezenty-i-życzenia!"),
    ("🎶 Wieczór kolęd", 12, 20, 19, 2, "🎶 Kolędowanie", None, "Śpiewamy kolędy na kanale głosowym – każdy fałszuje, nikt nie ocenia 🎶"),
    ("⭐ Wigilia", 12, 24, 17, 5, "🍽️ Wigilia przy stole", None, "Pierwsza gwiazdka, opłatek i dwanaście potraw. Wesołych Świąt! ⭐"),
    ("🎄 Boże Narodzenie", 12, 25, 10, 12, None, "Przy choince 🎄", "Wesołych Świąt Bożego Narodzenia!"),
    ("🎁 Drugi dzień świąt", 12, 26, 10, 12, None, "U rodziny 🍰", "Odpoczywamy, jemy i gramy w planszówki."),
    ("🥂 Sylwester", 12, 31, 20, 6, "🎶 Kolędowanie", None, "Odliczamy razem do północy! /sylwester pokaże, ile zostało 🎆"),
    ("👑 Trzech Króli", 1, 6, 10, 10, None, "Orszak Trzech Króli 👑", "Ostatni dzień sezonu świątecznego – kto znajdzie migdał w cieście?"),
]
NIEBEZPIECZNE = ("administrator", "manage_guild", "manage_roles", "manage_channels", "ban_members", "kick_members", "manage_webhooks", "moderate_members")


def bezpieczna(r: nextcord.Role) -> bool:
    """Rangi do losowania nie mogą dawać prawdziwej władzy nad serwerem."""
    if r.is_default() or r.managed:
        return False
    return not any(getattr(r.permissions, p, False) for p in NIEBEZPIECZNE)


def obrazek(d: date) -> str | None:
    """Gotowa grafika kalendarza na dany dzień (adwent/01.jpg … 24.jpg, renderowane wcześniej)."""
    p = os.path.join(os.path.dirname(__file__), "adwent", f"{d.day:02d}.jpg")
    return p if d.month == 12 and 1 <= d.day <= 24 and os.path.isfile(p) else None


def plik(d: date) -> nextcord.File | None:
    p = obrazek(d)
    return nextcord.File(p, filename="adwent.jpg") if p else None


def sylwester(d: date, sw=None) -> tuple[nextcord.Embed, nextcord.File] | None:
    """25–31.12 i 1.01: odliczanie do Nowego Roku z grafiką (sylwester/ROK/DD.jpg). Brak grafiki = None (zostaje zwykły wpis)."""
    if not ((d.month == 12 and d.day >= 25) or (d.month == 1 and d.day == 1)):
        return None
    rok = d.year + 1 if d.month == 12 else d.year
    p = os.path.join(os.path.dirname(__file__), "sylwester", str(rok), f"{d.day:02d}.jpg")
    if not os.path.isfile(p):
        return None
    if sw:
        e = nextcord.Embed(title=f"{sw[2]} {sw[1]}", description=sw[3], color=CZERWONY)
    else:
        n = (date(rok, 1, 1) - d).days
        e = nextcord.Embed(title=f"🎆 Do Nowego Roku {rok}: {S.dni(n)}", description="Odliczamy razem! 🥂 `/sylwester` pokaże dokładny czas.", color=CZERWONY)
    e.set_image(url="attachment://sylwester.jpg")
    return e, nextcord.File(p, filename="sylwester.jpg")


def okienko(d: date) -> nextcord.Embed:
    e = nextcord.Embed(title=f"🎄 Okienko {d.day} z 24", description=S.ADWENT[d.day - 1], color=CZERWONY)
    if obrazek(d):
        e.set_image(url="attachment://adwent.jpg")
    e.set_footer(text=("Dziś Wigilia! ⭐" if d.day == 24 else f"Do Wigilii: {S.dni(S.do_wigilii(d))}") + " · " + STRONA)
    return e


async def utworz_wydarzenia(g: nextcord.Guild) -> list[str]:
    """Tworzy świąteczne wydarzenia Discord (tylko przyszłe, bez duplikatów)."""
    teraz = dt_util.now()
    tz = teraz.tzinfo
    istniejace = {e.name for e in g.scheduled_events}
    kat = nextcord.utils.get(g.categories, name=KATEGORIA)
    log = []
    for nazwa, m, d, h, ile, glos, miejsce, opis in WYDARZENIA:
        rok = teraz.year + (1 if (m < teraz.month or (m == 1 and teraz.month == 12)) else 0)
        start = datetime(rok, m, d, h, 0, tzinfo=tz)
        if start <= teraz + timedelta(minutes=5) or nazwa in istniejace:
            continue
        kanal = None
        if glos:
            kanal = nextcord.utils.get(g.voice_channels, name=glos)
        try:
            if kanal:
                ev = await g.create_scheduled_event(
                    name=nazwa, entity_type=nextcord.ScheduledEventEntityType.voice, channel=kanal, start_time=start,
                    end_time=start + timedelta(hours=ile), description=opis, reason="Świąteczne wydarzenia",
                )
            else:
                ev = await g.create_scheduled_event(
                    name=nazwa, entity_type=nextcord.ScheduledEventEntityType.external,
                    metadata=nextcord.EntityMetadata(location=miejsce or "Discord"), start_time=start,
                    end_time=start + timedelta(hours=ile), description=opis, reason="Świąteczne wydarzenia",
                )
            log.append(f"📆 {ev.name} – {start:%d.%m %H:%M}")
        except nextcord.Forbidden:
            log.append("⚠️ brak uprawnienia do tworzenia wydarzeń (dodaj bota ponownie nowym linkiem)")
            break
    return log


def _moze(bot, inter: nextcord.Interaction) -> bool:
    perms = getattr(inter.user, "guild_permissions", None)
    return bot.wolno(inter.user.id) or bool(perms and perms.administrator)


async def zbuduj(bot, g: nextcord.Guild, zmien_nazwe: bool, wydarzenia: bool = True) -> list[str]:
    log = []
    dane = bot.serwer(g.id)
    kat = nextcord.utils.get(g.categories, name=KATEGORIA) or await g.create_category(KATEGORIA, reason="Świąteczny serwer")
    log.append(f"📁 {kat.name}")
    kalendarz = None
    for nazwa, temat, tylko_bot in KANALY:
        ch = nextcord.utils.get(g.text_channels, name=nazwa.lower()) or nextcord.utils.get(kat.text_channels, name=nazwa)
        if ch is None:
            nadpisania = {}
            if tylko_bot:
                nadpisania = {
                    g.default_role: nextcord.PermissionOverwrite(send_messages=False, add_reactions=True),
                    g.me: nextcord.PermissionOverwrite(send_messages=True, embed_links=True),
                }
            ch = await g.create_text_channel(nazwa, category=kat, topic=temat, overwrites=nadpisania, reason="Świąteczny serwer")
        log.append(f"#{ch.name}")
        if tylko_bot:
            kalendarz = ch
    for nazwa in GLOSOWE:
        v = nextcord.utils.get(kat.voice_channels, name=nazwa) or await g.create_voice_channel(nazwa, category=kat, reason="Świąteczny serwer")
        log.append(f"🔊 {v.name}")
    ids = []
    for nazwa, kolor in ROLE:
        r = nextcord.utils.get(g.roles, name=nazwa) or await g.create_role(
            name=nazwa, colour=nextcord.Colour(kolor), hoist=True, mentionable=True, permissions=nextcord.Permissions.none(), reason="Świąteczne rangi"
        )
        ids.append(r.id)
        log.append(f"🏷️ {r.name}")
    from .licznik import utworz_kanal

    try:
        lc = await utworz_kanal(bot, g)
        log.append(f"⏳ {lc.name}")
    except nextcord.HTTPException:
        log.append("⚠️ nie udało się utworzyć kanału-licznika")
    dane["rangi"] = ids
    dane["kanal"] = kalendarz.id if kalendarz else dane.get("kanal")
    dane["kategoria"] = kat.id
    if zmien_nazwe and not g.name.startswith("🎄"):
        dane["stara_nazwa"] = g.name
        try:
            await g.edit(name=("🎄 " + g.name)[:100], reason="Świąteczny serwer")
            log.append(f"✏️ nazwa serwera: {g.name}")
        except nextcord.Forbidden:
            log.append("⚠️ brak uprawnienia do zmiany nazwy serwera")
    await bot.zapisz()
    if wydarzenia:
        log += await utworz_wydarzenia(g)
    if kalendarz:
        powitanie = nextcord.Embed(
            title="🎄 Witajcie w świątecznym serwerze!",
            color=CZERWONY,
            description=(
                "**Co tu się dzieje:**\n"
                "📅 Codziennie od 1 do 24 grudnia – nowe okienko kalendarza adwentowego\n"
                "🎲 Co 7 dni losowanie świątecznych rang: " + ", ".join(n for n, _ in ROLE) + "\n"
                "⏳ Kanał-licznik na górze i `/odliczanie` – ile zostało do Wigilii i wydarzeń, na żywo\n"
                "🎁 Życzenia w polskie święta, odliczanie do Wigilii i Sylwestra\n"
                "📆 Wydarzenia: Mikołajki, Wieczór kolęd, Wigilia, Boże Narodzenie, Sylwester, Trzech Króli – kliknij „Interesuje mnie”\n\n"
                "🧠 Codziennie quiz na ❄️┃zabawy, śnieżki, wspólna choinka i Mikołajki z losowaniem prezentów\n\n"
                "**Komendy:** `/odliczanie` `/adwent` `/swieta` `/sylwester` `/zart` `/rangi` `/quiz` `/sniezka` `/bombka` `/choinka` `/mikolajki` `/ranking`"
            ),
        )
        powitanie.set_footer(text="Bot domowy · Home Assistant")
        msg = await kalendarz.send(embed=powitanie)
        try:
            await msg.pin()
        except nextcord.HTTPException:
            pass
        d = dt_util.now().date()
        if d.month == 12 and d.day <= 24:
            await kalendarz.send(embed=okienko(d), file=plik(d) or nextcord.utils.MISSING)
    return log


async def rozbierz(bot, g: nextcord.Guild) -> list[str]:
    log = []
    dane = bot.serwer(g.id)
    from .przebranie import wylacz as zdejmij_przebranie

    if dane.get("przebranie"):
        log += await zdejmij_przebranie(bot, g)
    await bot.wygas(g, wszystko=True)
    lc = g.get_channel(int(dane.get("licznik") or 0))
    if lc and lc.category_id != (dane.get("kategoria") or 0):
        try:
            await lc.delete(reason="Koniec świąt")
            log.append(f"🗑️ {lc.name}")
        except nextcord.HTTPException:
            pass
    kat = g.get_channel(dane.get("kategoria") or 0) or nextcord.utils.get(g.categories, name=KATEGORIA)
    if kat:
        for ch in list(kat.channels):
            await ch.delete(reason="Koniec świąt")
            log.append(f"🗑️ {ch.name}")
        await kat.delete(reason="Koniec świąt")
    nazwy = {w[0] for w in WYDARZENIA}
    for ev in list(g.scheduled_events):
        if ev.name in nazwy:
            try:
                await ev.delete()
                log.append(f"🗑️ {ev.name}")
            except nextcord.HTTPException:
                pass
    for rid in dane.get("rangi", []):
        r = g.get_role(int(rid))
        if r:
            await r.delete(reason="Koniec świąt")
            log.append(f"🗑️ {r.name}")
    if dane.get("stara_nazwa"):
        try:
            await g.edit(name=dane["stara_nazwa"], reason="Koniec świąt")
            log.append("✏️ przywrócona nazwa serwera")
        except nextcord.Forbidden:
            pass
    bot.dane["serwery"].pop(str(g.id), None)
    await bot.zapisz()
    return log


async def powitaj(bot, m: nextcord.Member) -> None:
    dane = bot.dane["serwery"].get(str(m.guild.id)) or {}
    ch = m.guild.get_channel(int(dane.get("powitanie_kanal") or 0))
    if not isinstance(ch, nextcord.TextChannel) or not ch.permissions_for(m.guild.me).send_messages:
        return
    from . import karta as KR

    tekst = (dane.get("powitanie") or "👋 Witamy {osoba} na {serwer}! Rozgość się 🎄").replace("{osoba}", m.mention).replace("{serwer}", m.guild.name)[:1800]
    numer = sum(1 for x in m.guild.members if not x.bot) or m.guild.member_count or 0
    sw = KR.swieta()
    e = nextcord.Embed(description=tekst + "\n\n" + ("🎄 Zajrzyj do kalendarza adwentowego i baw się z nami!\n" if sw else "")
                       + "💬 Masz pytanie? Napisz do mnie na PV albo użyj **/pomoc**.", color=0xD4AF37 if sw else 0x5865F2)
    e.set_footer(text=f"{m.guild.name} · jesteś z nami jako #{numer}", icon_url=m.guild.icon.url if m.guild.icon else None)
    v = nextcord.ui.View()
    v.add_item(nextcord.ui.Button(label="Strona Webdroonix", url="https://webdroonix.github.io/ha-niezbednik/", emoji="🌐"))
    plik = None
    try:
        av = await m.display_avatar.with_size(256).with_format("png").read()
    except (nextcord.HTTPException, ValueError):
        av = None
    try:
        png = await bot.hass.async_add_executor_job(KR.rysuj, av, m.display_name, m.guild.name, numer, sw)
        plik = nextcord.File(io.BytesIO(png), filename="powitanie.png")
        e.set_image(url="attachment://powitanie.png")
    except Exception:  # noqa: BLE001
        _LOGGER.exception("Karta powitalna")
    await ch.send(content=m.mention, embed=e, view=v, **({"file": plik} if plik else {}),
                  allowed_mentions=nextcord.AllowedMentions(users=True, everyone=False, roles=False))


def rejestruj(c: nextcord.Client, bot) -> None:
    @c.slash_command(name="zbuduj_swieta", description="Urządź świąteczny serwer: kanały, rangi, kalendarz adwentowy (domownicy/admin)", contexts=[nextcord.InteractionContextType.guild])
    async def zbuduj_cmd(
        inter: nextcord.Interaction,
        zmien_nazwe: bool = nextcord.SlashOption(description="Dodać 🎄 do nazwy serwera?", required=False, default=True),
        losuj_teraz: bool = nextcord.SlashOption(description="Od razu wylosować rangi na 7 dni? (domyślnie nie – losowanie co tydzień o 8:00)", required=False, default=False),
        wydarzenia: bool = nextcord.SlashOption(description="Utworzyć świąteczne wydarzenia (Wigilia, Sylwester…)?", required=False, default=True),
        przebierz: bool = nextcord.SlashOption(description="Zmienić też nazwy istniejących kanałów i rang na świąteczne?", required=False, default=True),
    ):
        if not _moze(bot, inter):
            return await inter.response.send_message("🔒 Tylko domownicy albo administrator serwera.", ephemeral=True)
        await inter.response.defer(ephemeral=True)
        try:
            log = await zbuduj(bot, inter.guild, zmien_nazwe, wydarzenia)
            if przebierz:
                from .przebranie import wlacz as przebierz_serwer

                log += await przebierz_serwer(bot, inter.guild)
            if losuj_teraz:
                wyn = await bot.losuj(inter.guild)
                log.append("🎲 wylosowano: " + (", ".join(wyn) if wyn else "brak osób do losowania"))
        except nextcord.Forbidden:
            return await inter.followup.send(
                "⚠️ Brakuje mi uprawnień (zarządzanie kanałami, rolami, serwerem). Dodaj mnie ponownie tym linkiem:\n" + (bot.zaproszenie or ""), ephemeral=True
            )
        await inter.followup.send("✅ Świąteczny serwer gotowy!\n" + "\n".join(log)[:1900], ephemeral=True)

    @c.slash_command(name="usun_swieta", description="Po świętach: usuń świąteczne kanały i rangi, przywróć stare nazwy (domownicy/admin)", contexts=[nextcord.InteractionContextType.guild])
    async def usun_cmd(
        inter: nextcord.Interaction,
        potwierdzam: bool = nextcord.SlashOption(description="Na pewno usunąć świąteczne kanały razem z wiadomościami?"),
    ):
        if not _moze(bot, inter):
            return await inter.response.send_message("🔒 Tylko domownicy albo administrator serwera.", ephemeral=True)
        if not potwierdzam:
            return await inter.response.send_message("Nic nie usunąłem 🙂", ephemeral=True)
        await inter.response.defer(ephemeral=True)
        log = await rozbierz(bot, inter.guild)
        try:
            await inter.followup.send("🧹 Posprzątane po świętach:\n" + "\n".join(log)[:1900], ephemeral=True)
        except nextcord.HTTPException:
            pass

    @c.slash_command(name="losuj", description="Wylosuj świąteczne rangi na 7 dni (domownicy/admin)", contexts=[nextcord.InteractionContextType.guild])
    async def losuj_cmd(
        inter: nextcord.Interaction,
        ranga: nextcord.Role = nextcord.SlashOption(description="Tylko ta jedna ranga (puste = wszystkie świąteczne)", required=False, default=None),
    ):
        if not _moze(bot, inter):
            return await inter.response.send_message("🔒 Tylko domownicy albo administrator serwera.", ephemeral=True)
        if ranga is not None and not bezpieczna(ranga):
            return await inter.response.send_message("🛑 Tej rangi nie losuję – daje prawdziwe uprawnienia (np. ban, zarządzanie). Losuję tylko rangi „dla zabawy”.", ephemeral=True)
        if ranga is not None and not ranga < inter.guild.me.top_role:
            return await inter.response.send_message("⚠️ Ta ranga jest wyżej niż moja – przesuń moją rangę wyżej w ustawieniach serwera.", ephemeral=True)
        if ranga is None and not bot.serwer(inter.guild.id).get("rangi"):
            return await inter.response.send_message("Najpierw `/zbuduj_swieta` albo podaj konkretną rangę.", ephemeral=True)
        await inter.response.defer()
        wyn = await bot.losuj(inter.guild, ranga)
        await inter.followup.send("🎲 " + (", ".join(wyn) if wyn else "Nie mam kogo wylosować – niech ktoś coś napisze na serwerze!"))

    @c.slash_command(name="wydarzenie", description="Utwórz wydarzenie na serwerze (domownicy/admin)", contexts=[nextcord.InteractionContextType.guild])
    async def wydarzenie_cmd(
        inter: nextcord.Interaction,
        nazwa: str = nextcord.SlashOption(description="Np. „🎮 Turniej świąteczny”", max_length=100),
        data: str = nextcord.SlashOption(description="Dzień, np. 27.12 albo 27.12.2026"),
        godzina: str = nextcord.SlashOption(description="Np. 19:00", required=False, default="19:00"),
        godziny: int = nextcord.SlashOption(description="Ile trwa (godziny)", required=False, default=2, min_value=1, max_value=48),
        opis: str = nextcord.SlashOption(description="Opis", required=False, default="", max_length=900),
        kanal: nextcord.VoiceChannel = nextcord.SlashOption(description="Kanał głosowy (puste = wydarzenie „w realu”)", required=False, default=None),
        miejsce: str = nextcord.SlashOption(description="Miejsce, jeśli bez kanału głosowego", required=False, default="Discord", max_length=100),
    ):
        if not _moze(bot, inter):
            return await inter.response.send_message("🔒 Tylko domownicy albo administrator serwera.", ephemeral=True)
        teraz = dt_util.now()
        try:
            cz = [int(x) for x in data.strip().split(".") if x]
            hh, mm = (int(x) for x in godzina.strip().split(":")[:2])
            rok = cz[2] if len(cz) > 2 else teraz.year
            start = datetime(rok, cz[1], cz[0], hh, mm, tzinfo=teraz.tzinfo)
            if len(cz) < 3 and start < teraz:
                start = start.replace(year=rok + 1)
        except (ValueError, IndexError):
            return await inter.response.send_message("Nie rozumiem daty – użyj np. `27.12` i godziny `19:00`.", ephemeral=True)
        if start <= teraz:
            return await inter.response.send_message("To już było 🙂 Podaj przyszłą datę.", ephemeral=True)
        await inter.response.defer()
        try:
            if kanal:
                ev = await inter.guild.create_scheduled_event(name=nazwa, entity_type=nextcord.ScheduledEventEntityType.voice, channel=kanal,
                                                              start_time=start, end_time=start + timedelta(hours=godziny), description=opis or nextcord.utils.MISSING)
            else:
                ev = await inter.guild.create_scheduled_event(name=nazwa, entity_type=nextcord.ScheduledEventEntityType.external,
                                                              metadata=nextcord.EntityMetadata(location=miejsce or "Discord"), start_time=start,
                                                              end_time=start + timedelta(hours=godziny), description=opis or nextcord.utils.MISSING)
        except nextcord.Forbidden:
            return await inter.followup.send("⚠️ Nie mam uprawnienia do wydarzeń – dodaj mnie ponownie tym linkiem:\n" + (bot.zaproszenie or ""))
        await inter.followup.send(f"📆 Utworzone: **{ev.name}** – <t:{int(start.timestamp())}:F> (<t:{int(start.timestamp())}:R>)\nhttps://discord.com/events/{inter.guild.id}/{ev.id}")

    @c.slash_command(name="rangi_zabierz", description="Zabierz wszystkim świąteczne rangi (domownicy/admin)", contexts=[nextcord.InteractionContextType.guild])
    async def rangi_zabierz_cmd(
        inter: nextcord.Interaction,
        wstrzymaj: bool = nextcord.SlashOption(description="Wstrzymać też cotygodniowe losowanie? (włączysz je znowu przez /losuj)", required=False, default=False),
    ):
        if not _moze(bot, inter):
            return await inter.response.send_message("🔒 Tylko domownicy albo administrator serwera.", ephemeral=True)
        await inter.response.defer(ephemeral=True)
        dane = bot.serwer(inter.guild.id)
        ile = len(dane.get("nagrody", []))
        await bot.wygas(inter.guild, wszystko=True)
        if wstrzymaj:
            dane["bez_losowania"] = True
        await bot.zapisz()
        await inter.followup.send(f"🧹 Zabrałem świąteczne rangi ({ile})." + (" Cotygodniowe losowanie wstrzymane – `/losuj` włączy je z powrotem." if wstrzymaj else " Następne losowanie za tydzień o 8:00."), ephemeral=True)

    @c.slash_command(name="rangi", description="Kto ma teraz świąteczne rangi i do kiedy", contexts=[nextcord.InteractionContextType.guild])
    async def rangi_cmd(inter: nextcord.Interaction):
        dane = bot.serwer(inter.guild.id)
        linie = []
        for n in dane.get("nagrody", []):
            r = inter.guild.get_role(n["r"])
            if r:
                linie.append(f"<@{n['u']}> → **{r.name}** (do <t:{int(dt_util.parse_datetime(n['do']).timestamp())}:f>)")
        if dane.get("losowanie"):
            nast = int(dt_util.parse_datetime(dane["losowanie"]).timestamp()) + 7 * 86400
            linie.append(f"\nNastępne losowanie: <t:{nast}:R>")
        await inter.response.send_message(
            embed=nextcord.Embed(title="🏷️ Świąteczne rangi", description="\n".join(linie) or "Jeszcze nikt nie wylosował rangi.", color=CZERWONY),
            allowed_mentions=nextcord.AllowedMentions.none(),
        )

    @c.event
    async def on_member_join(m: nextcord.Member):
        """Powitanie na kanale wybranym w panelu (Serwer → Ustawienia bota). Przy włączonej weryfikacji – dopiero po zweryfikowaniu."""
        dane = bot.dane["serwery"].get(str(m.guild.id)) or {}
        if (dane.get("weryfikacja") or {}).get("wl"):
            return
        await powitaj(bot, m)
