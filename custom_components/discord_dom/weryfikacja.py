"""Weryfikacja nowych osób: dopóki ktoś nie kliknie i nie wybierze właściwej ikonki, widzi tylko kanał #weryfikacja.

Jak to działa:
- rola „✅ Zweryfikowany”, kanał „✅┃weryfikacja” (widoczny dla wszystkich, pisać może tylko bot),
- każdy kanał/kategoria, które @everyone dotąd widział, dostaje: @everyone – nie widzi, Zweryfikowany – widzi,
  (kanały prywatne zostają prywatne; poprzednie uprawnienia zapamiętane, „wyłącz” przywraca je co do bitu),
- obecni członkowie dostają rolę od razu, więc nikt nie traci dostępu,
- przycisk → wybór właściwej ikonki z 4 (proste sito na boty) → rola + powitanie.
"""
from __future__ import annotations

import io

import asyncio
import logging
import random
import re
import time

import nextcord

_LOGGER = logging.getLogger(__name__)
ROLA = "✅ Zweryfikowany"
KANAL = "✅┃weryfikacja"
IKONY = [("🎄", "choinkę"), ("⛄", "bałwana"), ("🎁", "prezent"), ("🦌", "renifera"), ("⭐", "gwiazdkę"), ("🍪", "piernika"), ("🔔", "dzwonek"), ("🧦", "skarpetę")]
REGULAMIN = """### 🤝 Szacunek
**1.** Szanuj innych – zero obrażania, hejtu, rasizmu, nękania i dramy.
**2.** Nie podszywaj się pod innych ani pod administrację.
**3.** Nie udostępniaj cudzych danych (adresy, numery telefonów, zdjęcia).
### 💬 Czat i kanały
**4.** Bez spamu i floodu – także emotkami, pingami i capslockiem.
**5.** Pisz na kanałach zgodnie z ich tematem.
**6.** Zakaz reklamy innych serwerów i zaproszeń bez zgody administracji.
### 🔞 Treści
**7.** Zero NSFW, drastycznych i nielegalnych treści. **Link 18+ = natychmiastowe wyrzucenie** – bot sprawdza każdy link.
**8.** Bez piractwa, cheatów, scamów i podejrzanych plików.
### 🛡️ Administracja
**9.** Słuchaj administracji. Kary: ⚠️ ostrzeżenie → 🔇 wyciszenie → 👢 wyrzucenie → 🔨 ban.
**10.** Problem albo sprawa do admina? Napisz do **Grażyny na PV** – przekaże dalej 🆘
### 🎉 Najważniejsze
**11.** Baw się dobrze i pomagaj innym! 💜"""
STARY_REG = """**1.** Szanuj innych – zero obrażania, hejtu, rasizmu i nękania.
**2.** Bez spamu i floodu, także emotkami i oznaczeniami.
**3.** Zakaz reklamowania innych serwerów i wysyłania zaproszeń bez zgody admina.
**4.** Żadnych treści NSFW, drastycznych ani nielegalnych.
**5.** Pisz na kanałach zgodnie z ich tematem.
**6.** Nie podszywaj się pod innych ani pod administrację.
**7.** Nie udostępniaj cudzych danych osobowych (adresy, numery, zdjęcia).
**8.** Słuchaj administracji – za łamanie zasad: ostrzeżenie, wyciszenie, wyrzucenie albo ban.
**9.** Baw się dobrze! 🎄"""
ZADANIA: dict[tuple[int, int], tuple[int, float]] = {}  # (gid, uid) -> (dobra ikona, ważne do)


def role_po(bot, g: nextcord.Guild) -> list[nextcord.Role]:
    """Rangi nadawane po weryfikacji (oprócz ✅ Zweryfikowany). Domyślnie ranga „Members” / „Member” / „Członek”, jeśli istnieje."""
    w = (bot.dane["serwery"].get(str(g.id)) or {}).get("weryfikacja") or {}
    if "role_po" in w:
        ids = w["role_po"] or []
        return [r for r in (g.get_role(int(i)) for i in ids) if r and not r.managed and r < g.me.top_role]
    for r in sorted(g.roles, key=lambda r: -r.position):
        rdzen = re.sub(r"^[^\w]+|[^\w]+$", "", r.name.lower(), flags=re.UNICODE)  # „🧸┆Member” → „member”
        if rdzen in ("members", "member", "członek", "członkowie", "czlonek", "członkini") and not r.managed and r < g.me.top_role:
            return [r]
    return []


def ranga_member_za_wysoko(g: nextcord.Guild) -> str | None:
    """Nazwa rangi Member, jeśli istnieje, ale jest wyżej niż ranga bota (bot nie może jej nadać)."""
    for r in g.roles:
        rdzen = re.sub(r"^[^\w]+|[^\w]+$", "", r.name.lower(), flags=re.UNICODE)
        if rdzen in ("members", "member", "członek", "członkowie", "czlonek") and not r < g.me.top_role:
            return r.name
    return None


def _ow_dane(ow: nextcord.PermissionOverwrite) -> list[int]:
    a, d = ow.pair()
    return [a.value, d.value]


def stan(bot, g: nextcord.Guild) -> dict:
    w = bot.serwer(g.id).get("weryfikacja") or {}
    rola = g.get_role(int(w.get("rola") or 0))
    return {
        "role_po": [str(r.id) for r in role_po(bot, g)],
        "za_wysoko": ranga_member_za_wysoko(g), "bot_ranga": g.me.top_role.name,
        "wlaczona": bool(w.get("wl")),
        "kanal": w.get("kanal"),
        "zweryfikowani": len(rola.members) if rola else 0,
        "czekaja": [{"id": str(m.id), "nazwa": m.display_name} for m in g.members if not m.bot and rola and rola not in m.roles][:50],
    }


async def wlacz(bot, g: nextcord.Guild, obecni: bool = True) -> list[str]:
    dane = bot.serwer(g.id)
    w = dane.setdefault("weryfikacja", {})
    log: list[str] = []
    rola = g.get_role(int(w.get("rola") or 0)) or nextcord.utils.get(g.roles, name=ROLA)
    if rola is None:
        rola = await g.create_role(name=ROLA, colour=nextcord.Colour(0x2E9E57), permissions=nextcord.Permissions.none(), reason="Weryfikacja")
        log.append(f"🏷️ {rola.name}")
    w["rola"] = rola.id
    ev = g.default_role
    ch = g.get_channel(int(w.get("kanal") or 0))
    if ch is None:
        ch = await g.create_text_channel(KANAL, position=0, topic="Kliknij przycisk, żeby zobaczyć resztę serwera ✅", overwrites={
            ev: nextcord.PermissionOverwrite(view_channel=True, read_message_history=True, send_messages=False, add_reactions=False),
            rola: nextcord.PermissionOverwrite(view_channel=False),
            g.me: nextcord.PermissionOverwrite(view_channel=True, send_messages=True, embed_links=True),
        }, reason="Weryfikacja")
        log.append(f"#{ch.name}")
    w["kanal"] = ch.id
    zap = w.setdefault("stare", {})  # id kanału -> {"ev": [allow, deny] | None, "rola": bool}
    # najpierw role obecnym – żeby nikt nie stracił dostępu ani na sekundę
    if obecni:
        n = 0
        for m in g.members:
            if not m.bot and rola not in m.roles:
                try:
                    await m.add_roles(rola, reason="Weryfikacja – obecni członkowie")
                    n += 1
                    await asyncio.sleep(0.3)
                except nextcord.HTTPException:
                    pass
        log.append(f"✅ rola dla {n} obecnych osób")
    for k in sorted(g.channels, key=lambda c: (not isinstance(c, nextcord.CategoryChannel), c.position)):
        if k.id == ch.id or str(k.id) in zap or isinstance(k, nextcord.Thread):
            continue
        # kanał zsynchronizowany z kategorią dziedziczy zmianę kategorii
        if not isinstance(k, nextcord.CategoryChannel) and k.category and k.permissions_synced and str(k.category.id) in zap:
            continue
        if not k.permissions_for(ev).view_channel:
            continue  # prywatny – zostaje jak był
        stary = k.overwrites.get(ev)
        try:
            ow = k.overwrites_for(ev)
            ow.view_channel = False
            if g.me not in k.overwrites:
                await k.set_permissions(g.me, view_channel=True, reason="Weryfikacja – bot widzi wszystko")
                ja_dodany = True
            else:
                ja_dodany = False
            await k.set_permissions(ev, overwrite=ow, reason="Weryfikacja")
            await k.set_permissions(rola, view_channel=True, reason="Weryfikacja")
            zap[str(k.id)] = {"ev": _ow_dane(stary) if stary else None, "bot": ja_dodany}
            await bot.zapisz()
            await asyncio.sleep(0.3)
        except nextcord.HTTPException:
            log.append(f"⚠️ nie mogę zmienić: {k.name}")
    w["wl"] = True
    await bot.zapisz()
    await _wiadomosc(bot, ch)
    log.append(f"🔒 ukryte przed niezweryfikowanymi: {len(zap)} kanałów/kategorii")
    return log


def regulamin(bot, gid: int) -> str:
    wl = ((bot.dane["serwery"].get(str(gid)) or {}).get("weryfikacja") or {}).get("regulamin") or ""
    if wl.startswith("**1.** Szanuj innych – zero obrażania, hejtu, rasizmu i nękania.") and wl.rstrip().endswith("Baw się dobrze! 🎄"):
        wl = ""  # stary domyślny regulamin → nowy, ładniejszy
    return wl or REGULAMIN


def _kolor() -> int:
    from .karta import swieta

    return 0xC9302C if swieta() else 0x5865F2


def _embed_reg(g: nextcord.Guild, tekst: str, z_banerem: bool = False) -> nextcord.Embed:
    e = nextcord.Embed(title=f"📜 Regulamin serwera {g.name}" if not z_banerem else None, color=_kolor(), description=tekst[:4000])
    if z_banerem:
        e.set_image(url="attachment://regulamin.png")
    elif g.icon:
        e.set_thumbnail(url=g.icon.url)
    e.set_footer(text="Dołączając do serwera, akceptujesz te zasady · /regulamin pokaże je w każdej chwili")
    return e


def _embed_wer(g: nextcord.Guild) -> nextcord.Embed:
    from .karta import swieta

    e = nextcord.Embed(title="🔐 Weryfikacja – 3 szybkie kroki", color=0x2E9E57, description=(
        f"Witaj na **{g.name}**! {'🎄' if swieta() else '👋'} Zanim zobaczysz resztę serwera, potwierdź, że jesteś człowiekiem:\n\n"
        "**1️⃣** Przeczytaj regulamin powyżej\n"
        "**2️⃣** Kliknij zielony przycisk **„Akceptuję regulamin”**\n"
        "**3️⃣** Wybierz ikonkę, o którą poprosi bot\n\n"
        "🎉 Gotowe – dostajesz rangę i dostęp do wszystkich kanałów!"))
    e.add_field(name="❓ Coś nie działa?", value="Napisz do bota **na PV** – przekaże sprawę administracji.", inline=True)
    e.add_field(name="🛡️ Po co to?", value="Chroni serwer przed botami, spamem i raidami.", inline=True)
    e.set_footer(text=f"{g.member_count or ''} osób już z nami 💜".strip())
    return e


async def _wiadomosc(bot, ch: nextcord.TextChannel, odswiez: bool = False) -> None:
    """Baner + regulamin + instrukcja z przyciskiem w #weryfikacja (edytuje istniejącą wiadomość bota zamiast dublować)."""
    from . import karta as KR

    g = ch.guild
    w = bot.serwer(g.id).setdefault("weryfikacja", {})
    sw = KR.swieta()
    wersja = f"v2-{'sw' if sw else 'zw'}-{g.icon.key if g.icon else ''}-{g.name}"
    plik = None
    if w.get("baner") != wersja:
        try:
            ikona = await g.icon.with_size(256).with_format("png").read() if g.icon else None
        except (nextcord.HTTPException, ValueError):
            ikona = None
        try:
            png = await bot.hass.async_add_executor_job(KR.baner, ikona, "REGULAMIN", "Przeczytaj zasady i dołącz do nas", g.name, sw)
            plik = nextcord.File(io.BytesIO(png), filename="regulamin.png")
        except Exception:  # noqa: BLE001
            _LOGGER.exception("Baner regulaminu")
    reg = _embed_reg(g, regulamin(bot, g.id), z_banerem=bool(plik) or bool(w.get("baner")))
    wit = _embed_wer(g)
    v = nextcord.ui.View(timeout=None, auto_defer=False)
    v.add_item(nextcord.ui.Button(label="Akceptuję regulamin", emoji="✅", style=nextcord.ButtonStyle.success, custom_id="wf_start"))
    v.add_item(nextcord.ui.Button(label="Strona", emoji="🌐", url="https://webdroonix.github.io/ha-niezbednik/"))
    stara = None
    if w.get("wiadomosc"):
        try:
            stara = await ch.fetch_message(int(w["wiadomosc"]))
        except nextcord.HTTPException:
            stara = None
    if stara is None:
        async for m in ch.history(limit=20):
            if m.author.id == g.me.id and m.components:
                stara = m
                break
    if stara is not None and plik is None and not stara.attachments and w.get("baner"):
        w["baner"] = None  # załącznik zniknął – przy następnym odświeżeniu narysuj ponownie
        reg = _embed_reg(g, regulamin(bot, g.id))
    if stara is not None:
        if plik:
            await stara.edit(embeds=[reg, wit], view=v, file=plik, attachments=[])
        else:
            await stara.edit(embeds=[reg, wit], view=v)
    else:
        stara = await ch.send(embeds=[reg, wit], view=v, **({"file": plik} if plik else {}))
    if plik:
        w["baner"] = wersja
    w["wiadomosc"] = stara.id
    await bot.zapisz()


async def ustaw_regulamin(bot, g: nextcord.Guild, tekst: str) -> None:
    w = bot.serwer(g.id).setdefault("weryfikacja", {})
    w["regulamin"] = tekst.strip()[:4000] or None
    await bot.zapisz()
    ch = g.get_channel(int(w.get("kanal") or 0))
    if isinstance(ch, nextcord.TextChannel):
        await _wiadomosc(bot, ch)


async def wylacz(bot, g: nextcord.Guild, usun: bool = True) -> list[str]:
    w = bot.serwer(g.id).get("weryfikacja") or {}
    rola = g.get_role(int(w.get("rola") or 0))
    ev = g.default_role
    log = []
    for kid, s in list((w.get("stare") or {}).items()):
        k = g.get_channel(int(kid))
        try:
            if k:
                if s.get("ev"):
                    await k.set_permissions(ev, overwrite=nextcord.PermissionOverwrite.from_pair(
                        nextcord.Permissions(s["ev"][0]), nextcord.Permissions(s["ev"][1])), reason="Weryfikacja wyłączona")
                else:
                    await k.set_permissions(ev, overwrite=None, reason="Weryfikacja wyłączona")
                if rola:
                    await k.set_permissions(rola, overwrite=None, reason="Weryfikacja wyłączona")
                if s.get("bot"):
                    await k.set_permissions(g.me, overwrite=None, reason="Weryfikacja wyłączona")
                await asyncio.sleep(0.3)
            w["stare"].pop(kid, None)
        except nextcord.HTTPException:
            log.append(f"⚠️ nie przywrócono: {k.name if k else kid}")
    log.append("🔓 przywrócone uprawnienia kanałów")
    if usun:
        ch = g.get_channel(int(w.get("kanal") or 0))
        for co in (ch, rola):
            if co:
                try:
                    await co.delete(reason="Weryfikacja wyłączona")
                    log.append(f"🗑️ {co.name}")
                except nextcord.HTTPException:
                    pass
        reg = w.get("regulamin")
        bot.serwer(g.id).pop("weryfikacja", None)
        if reg:
            bot.serwer(g.id)["weryfikacja"] = {"regulamin": reg}
    else:
        w["wl"] = False
    await bot.zapisz()
    return log


def rejestruj(c: nextcord.Client, bot) -> None:
    from .serwer import _moze

    async def _klik(inter: nextcord.Interaction) -> None:
        if inter.type != nextcord.InteractionType.component or not inter.guild:
            return
        cid = (inter.data or {}).get("custom_id", "")
        if not cid.startswith("wf_"):
            return
        g, u = inter.guild, inter.user
        w = bot.serwer(g.id).get("weryfikacja") or {}
        rola = g.get_role(int(w.get("rola") or 0))
        try:
            if rola is None:
                return await inter.response.send_message("Weryfikacja jest wyłączona.", ephemeral=True)
            if rola in getattr(u, "roles", []):
                return await inter.response.send_message("✅ Już jesteś zweryfikowany/a – miłej zabawy!", ephemeral=True)
            if cid == "wf_start":
                wybor = random.sample(range(len(IKONY)), 4)
                dobra = random.choice(wybor)
                ZADANIA[(g.id, u.id)] = (dobra, time.time() + 300)
                v = nextcord.ui.View(timeout=300, auto_defer=False)
                for i in wybor:
                    v.add_item(nextcord.ui.Button(emoji=IKONY[i][0], style=nextcord.ButtonStyle.secondary, custom_id=f"wf_i:{i}"))
                e = nextcord.Embed(color=0x2E9E57, title="✅ Regulamin zaakceptowany!",
                                   description=f"Ostatni krok 🔐 – kliknij **{IKONY[dobra][0]} {IKONY[dobra][1]}** poniżej 👇\n-# Masz 5 minut.")
                return await inter.response.send_message(embed=e, view=v, ephemeral=True)
            if cid.startswith("wf_i:"):
                z = ZADANIA.pop((g.id, u.id), None)
                if not z or z[1] < time.time():
                    return await inter.response.send_message("⌛ Za długo – kliknij jeszcze raz „Akceptuję regulamin”.", ephemeral=True)
                if int(cid.split(":")[1]) != z[0]:
                    return await inter.response.send_message("❌ Nie ta ikonka – kliknij jeszcze raz „Akceptuję regulamin”.", ephemeral=True)
                await inter.response.defer(ephemeral=True)  # najpierw potwierdź Discordowi (limit 3 s), potem nadaj rangi
                await u.add_roles(rola, reason="Weryfikacja przyciskiem")
                dodatkowe = [r for r in role_po(bot, g) if r not in u.roles]
                if dodatkowe:
                    try:
                        await u.add_roles(*dodatkowe, reason="Weryfikacja – rangi po weryfikacji")
                    except nextcord.HTTPException as err:
                        _LOGGER.warning("Weryfikacja: nie nadano %s dla %s: %s", [r.name for r in dodatkowe], u, err)
                e = nextcord.Embed(color=0xFFC83D, title=f"🎉 Witamy na pokładzie, {u.display_name}!",
                                   description="Weryfikacja zakończona – widzisz już **cały serwer**.\n\n"
                                               "📌 Zajrzyj na kanały i przywitaj się\n💬 `/pomoc` – co potrafi bot\n🆘 Problem? Napisz do bota na PV")
                e.set_thumbnail(url=u.display_avatar.url)
                await inter.followup.send(embed=e, ephemeral=True)
                _LOGGER.info("Weryfikacja: %s zweryfikowany/a na %s", u, g.name)
                from .serwer import powitaj

                await powitaj(bot, u)
        except nextcord.Forbidden as err:
            _LOGGER.warning("Weryfikacja: brak uprawnień dla %s: %s", u, err)
            try:
                tekst = "⚠️ Nie mogę nadać roli – moja rola musi być wyżej niż „✅ Zweryfikowany”. Daj znać administracji."
                if inter.response.is_done():
                    await inter.followup.send(tekst, ephemeral=True)
                else:
                    await inter.response.send_message(tekst, ephemeral=True)
            except nextcord.HTTPException:
                pass
        except nextcord.HTTPException as err:
            _LOGGER.warning("Weryfikacja: błąd Discorda przy %s (%s): %s", cid, u, err)

    c.add_listener(_klik, "on_interaction")

    async def _start() -> None:
        """Po starcie bota: odśwież wiadomość w #weryfikacja (regulamin + przycisk)."""
        for g in c.guilds:
            w = (bot.dane["serwery"].get(str(g.id)) or {}).get("weryfikacja") or {}
            ch = g.get_channel(int(w.get("kanal") or 0)) if w.get("wl") else None
            if isinstance(ch, nextcord.TextChannel):
                try:
                    await _wiadomosc(bot, ch)
                except nextcord.HTTPException as err:
                    _LOGGER.debug("Nie odświeżono #weryfikacja: %s", err)

    c.add_listener(_start, "on_ready")

    @c.slash_command(name="regulamin", description="Regulamin serwera 📜", contexts=[nextcord.InteractionContextType.guild])
    async def regulamin_cmd(inter: nextcord.Interaction):
        await inter.response.send_message(embed=_embed_reg(inter.guild, regulamin(bot, inter.guild.id)), ephemeral=True)

    @c.slash_command(name="weryfikacja", description="Weryfikacja nowych osób przyciskiem (domownicy/admin)",
                     contexts=[nextcord.InteractionContextType.guild])
    async def weryfikacja_cmd(
        inter: nextcord.Interaction,
        tryb: str = nextcord.SlashOption(description="Co zrobić?", choices={"✅ Włącz": "wlacz", "🔓 Wyłącz i posprzątaj": "wylacz", "📊 Stan": "stan"}),
    ):
        if not _moze(bot, inter):
            return await inter.response.send_message("🔒 Tylko domownicy albo administrator serwera.", ephemeral=True)
        if tryb == "stan":
            s = stan(bot, inter.guild)
            return await inter.response.send_message(
                f"Weryfikacja: **{'włączona' if s['wlaczona'] else 'wyłączona'}** · zweryfikowani: {s['zweryfikowani']} · czekają: {len(s['czekaja'])}"
                + ("\n" + ", ".join(x["nazwa"] for x in s["czekaja"][:30]) if s["czekaja"] else ""), ephemeral=True)
        await inter.response.defer(ephemeral=True)
        try:
            log = await (wlacz(bot, inter.guild) if tryb == "wlacz" else wylacz(bot, inter.guild))
        except nextcord.Forbidden:
            return await inter.followup.send("⚠️ Brakuje mi uprawnień do ról i kanałów.", ephemeral=True)
        await inter.followup.send(("✅ Weryfikacja włączona!\n" if tryb == "wlacz" else "🔓 Weryfikacja wyłączona.\n") + "\n".join(log)[:1800], ephemeral=True)
