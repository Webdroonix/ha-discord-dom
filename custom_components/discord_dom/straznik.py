"""Strażnik serwera: dziennik linków, blokada zaproszeń do innych serwerów, świąteczna ikona i automatyczny koniec świąt.

- Każdy link w wiadomości trafia do dziennika serwera: kto, gdzie (kanał), jaki link, do kogo (oznaczeni / odpowiedź).
  Opcjonalnie też na kanał-dziennik na Discordzie.
- Zaproszenia do INNYCH serwerów Discord są usuwane (domownicy i administratorzy mogą). 3 usunięcia w ciągu doby → wyciszenie na 1 h.
- 7 stycznia (po Trzech Królach) bot sam: przywraca stare nazwy kanałów i rang, nazwę serwera i oryginalną ikonę serwera.
  Awatar bota wraca sam (ustaw_awatar). Świąteczne kanały zostają – usuwa je dopiero /usun_swieta.
"""
from __future__ import annotations

import asyncio
from datetime import timedelta
import logging
from pathlib import Path
import re
import time

import nextcord

from homeassistant.util import dt as dt_util

from . import swieta as S

_LOGGER = logging.getLogger(__name__)
LINK_RE = re.compile(r"https?://[^\s<>()\"']+", re.I)
ZAPROSZENIE_RE = re.compile(r"(?:https?://)?(?:www\.)?(?:discord(?:app)?\.com/invite|discord\.gg|dsc\.gg|discord\.me|discord\.io|invite\.gg)/([A-Za-z0-9-]+)", re.I)
MAX_LOG = 400
OSTRZEZENIA: dict[tuple[int, int], list[float]] = {}


def _zwolniony(bot, m: nextcord.Member) -> bool:
    p = getattr(m, "guild_permissions", None)
    return bot.wolno(m.id) or bool(p and (p.administrator or p.manage_guild or p.manage_messages))


async def _wlasne_zaproszenie(c: nextcord.Client, g: nextcord.Guild, kod: str) -> bool:
    try:
        inv = await c.fetch_invite(kod, with_counts=False)
        return bool(inv.guild and inv.guild.id == g.id)
    except nextcord.HTTPException:
        return False  # wygasłe/nieznane zaproszenie – traktuj jak obce


def _ikona_plik(bot, gid: int) -> Path:
    return Path(bot.hass.config.path(".storage", f"discord_dom_ikona_{gid}.bin"))


async def ikona_swieta(bot, g: nextcord.Guild) -> str:
    """Świąteczne logo jako ikona serwera; oryginał zapisany do przywrócenia."""
    dane = bot.serwer(g.id)
    nowa = Path(bot.hass.config.path("www", "logo", "webdroonix_swieta.png"))
    if not nowa.exists():
        raise FileNotFoundError("Brak /config/www/logo/webdroonix_swieta.png")
    if not dane.get("ikona_zapisana"):
        stara = await g.icon.read() if g.icon else b""
        await bot.hass.async_add_executor_job(_ikona_plik(bot, g.id).write_bytes, stara)
        dane["ikona_zapisana"] = True
    await g.edit(icon=await bot.hass.async_add_executor_job(nowa.read_bytes), reason="Świąteczna ikona serwera")
    dane["ikona_swieta"] = True
    await bot.zapisz()
    return "🎄 świąteczna ikona serwera"


async def ikona_przywroc(bot, g: nextcord.Guild) -> str | None:
    dane = bot.serwer(g.id)
    if not dane.get("ikona_zapisana"):
        return None
    plik = _ikona_plik(bot, g.id)
    stara = await bot.hass.async_add_executor_job(plik.read_bytes) if plik.exists() else b""
    await g.edit(icon=stara or None, reason="Koniec świąt – oryginalna ikona")
    dane.pop("ikona_zapisana", None)
    dane.pop("ikona_swieta", None)
    await bot.hass.async_add_executor_job(lambda: plik.unlink(missing_ok=True))
    await bot.zapisz()
    return "🖼️ przywrócona oryginalna ikona serwera"


async def koniec_swiat(bot, g: nextcord.Guild) -> list[str]:
    """Przywraca przedświąteczny wygląd: nazwy kanałów/rang, nazwę i ikonę serwera."""
    from .przebranie import wylacz as zdejmij

    dane = bot.serwer(g.id)
    log: list[str] = []
    if dane.get("przebranie"):
        log += await zdejmij(bot, g)
    if dane.get("stara_nazwa"):
        try:
            await g.edit(name=dane["stara_nazwa"], reason="Koniec świąt")
            log.append(f"✏️ nazwa serwera: {dane['stara_nazwa']}")
            dane.pop("stara_nazwa", None)
        except nextcord.HTTPException:
            log.append("⚠️ nie zmieniono nazwy serwera")
    try:
        r = await ikona_przywroc(bot, g)
        if r:
            log.append(r)
    except nextcord.HTTPException:
        log.append("⚠️ nie przywrócono ikony")
    dane["koniec_swiat"] = dt_util.now().date().isoformat()
    await bot.zapisz()
    return log


async def sprawdz_sezon(bot) -> None:
    """Godzinny hak: po 6 stycznia sam wraca do zwykłego wyglądu (raz na sezon)."""
    d = dt_util.now().date()
    if S.sezon(d):
        return
    for g in bot.client.guilds:
        dane = bot.dane["serwery"].get(str(g.id))
        if not dane:
            continue
        if dane.get("przebranie") or dane.get("ikona_zapisana") or (dane.get("stara_nazwa") and g.name.startswith("🎄")):
            log = await koniec_swiat(bot, g)
            _LOGGER.info("Koniec świąt na %s: %s", g.name, log)
            kid = dane.get("kanal")
            ch = g.get_channel(int(kid)) if kid else None
            if ch:
                try:
                    await ch.send("🎄➡️🏠 **Koniec sezonu świątecznego!** Kanały, rangi, nazwa i ikona serwera wróciły do zwykłego wyglądu. Do zobaczenia w grudniu! ⛄")
                except nextcord.HTTPException:
                    pass


def warny(bot, gid: int, uid: int) -> list[dict]:
    return ((bot.dane["serwery"].get(str(gid)) or {}).get("warny") or {}).get(str(uid), [])


async def warn(bot, g: nextcord.Guild, m: nextcord.Member, powod: str, kto: str) -> dict:
    """Ostrzeżenie: zapis + prywatna wiadomość; 3 ostrzeżenia w 30 dni → wyciszenie na 1 h."""
    dane = bot.serwer(g.id)
    lista = dane.setdefault("warny", {}).setdefault(str(m.id), [])
    lista.append({"t": dt_util.now().isoformat(timespec="seconds"), "powod": powod[:300] or "bez powodu", "kto": kto[:40]})
    granica = (dt_util.now() - timedelta(days=30)).isoformat()
    ostatnie = [w for w in lista if w["t"] >= granica]
    kara = None
    if len(ostatnie) >= 3 and len(ostatnie) % 3 == 0:
        try:
            await m.edit(timeout=timedelta(hours=1), reason=f"{len(ostatnie)} ostrzeżenia w 30 dni")
            kara = "🔇 wyciszenie na 1 h"
        except nextcord.HTTPException:
            kara = None
    await bot.zapisz()
    e = nextcord.Embed(title=f"⚠️ Ostrzeżenie na serwerze {g.name}", color=0xF4B400, description=powod[:1000] or "bez powodu")
    e.add_field(name="Ostrzeżenia (30 dni)", value=f"{len(ostatnie)} / 3")
    if kara:
        e.add_field(name="Kara", value=kara)
    e.set_footer(text="3 ostrzeżenia w ciągu 30 dni = wyciszenie na 1 h")
    try:
        await m.send(embed=e)
        dm = True
    except nextcord.HTTPException:
        dm = False
    lk = g.get_channel(int((dane.get("log_kanaly") or {}).get("warny") or dane.get("log_kanal") or 0))
    if lk:
        try:
            await lk.send(f"⚠️ **{m.display_name}** dostał(a) ostrzeżenie od {kto}: {powod[:300] or 'bez powodu'} ({len(ostatnie)}/3)" + (f" → {kara}" if kara else ""),
                          allowed_mentions=nextcord.AllowedMentions.none())
        except nextcord.HTTPException:
            pass
    return {"ile": len(ostatnie), "razem": len(lista), "kara": kara, "dm": dm}


async def usun_warn(bot, gid: int, uid: int, nr: int) -> dict | None:
    lista = (bot.serwer(gid).get("warny") or {}).get(str(uid)) or []
    if not 0 <= nr < len(lista):
        return None
    w = lista.pop(nr)
    if not lista:
        bot.serwer(gid)["warny"].pop(str(uid), None)
    await bot.zapisz()
    return w


def dziennik(bot, gid: int) -> list[dict]:
    return (bot.dane["serwery"].get(str(gid)) or {}).get("linki", [])


KARY_18 = {"kick": "👢 wyrzucony z serwera", "ban": "🔨 zbanowany", "wycisz": "🔇 wyciszony na 24 h", "usun": "🗑️ tylko usunięta wiadomość"}


async def _kara_18(bot, g: nextcord.Guild, msg: nextcord.Message, powod: str, kara: str, linki: list[str]) -> None:
    """Link 18+: usuń wiadomość, napisz do autora, wyrzuć go (admini – tylko usunięcie) i zapisz w logach."""
    m = msg.author
    try:
        await msg.delete()
    except nextcord.HTTPException:
        pass
    if isinstance(m, nextcord.Member) and _zwolniony(bot, m):
        kara = "usun"
    tekst_powodu = f"Link 18+ ({powod})"
    if kara != "usun":
        try:
            await m.send(f"🔞 Twoja wiadomość na serwerze **{g.name}** zawierała link z treściami 18+ ({powod}). "
                         f"Takie treści są zakazane – zostałeś(-aś) {KARY_18.get(kara, kara).split(' ', 1)[1]}.")
        except nextcord.HTTPException:
            pass
    wynik = KARY_18.get(kara, kara)
    try:
        if kara == "kick":
            await g.kick(m, reason=tekst_powodu)
        elif kara == "ban":
            await g.ban(m, reason=tekst_powodu, delete_message_seconds=86400)
        elif kara == "wycisz" and isinstance(m, nextcord.Member):
            await m.edit(timeout=timedelta(hours=24), reason=tekst_powodu)
    except nextcord.HTTPException as err:
        wynik = f"⚠️ nie udało się ukarać ({err.status}) – usunięta wiadomość"
    try:
        await msg.channel.send(f"🔞 Usunięto link 18+ od **{m.display_name}** – {wynik.split(' ', 1)[1] if wynik[0] != '⚠' else 'wiadomość usunięta'}.", delete_after=15)
    except nextcord.HTTPException:
        pass
    dane = bot.serwer(g.id)
    dane.setdefault("linki", []).insert(0, {"t": dt_util.now().isoformat(timespec="seconds"), "kto": m.display_name, "kto_id": str(m.id),
                                            "kanal": getattr(msg.channel, "name", "?"), "kanal_id": str(msg.channel.id), "linki": linki[:5],
                                            "do": [], "usuniete": True, "url": msg.jump_url, "kara": f"🔞 {wynik} – {powod}"})
    del dane["linki"][MAX_LOG:]
    await bot.zapisz()
    lk = g.get_channel(int((dane.get("log_kanaly") or {}).get("linki") or dane.get("log_kanal") or 0))
    if lk:
        e = nextcord.Embed(color=0x8B0000, title="🔞 Link 18+", description="\n".join(f"🔗 `{x[:150]}`" for x in linki[:5]))
        e.set_author(name=f"{m.display_name} (@{m}) → #{getattr(msg.channel, 'name', '?')}", icon_url=m.display_avatar.url)
        e.add_field(name="Powód", value=powod[:1000])
        e.add_field(name="Kara", value=wynik)
        e.add_field(name="ID", value=str(m.id))
        try:
            await lk.send(embed=e, allowed_mentions=nextcord.AllowedMentions.none())
        except nextcord.HTTPException:
            pass


def rejestruj(c: nextcord.Client, bot) -> None:
    async def _wiadomosc(msg: nextcord.Message) -> None:
        if msg.author.bot or not msg.guild or not msg.content:
            return
        linki = LINK_RE.findall(msg.content)
        zapr = ZAPROSZENIE_RE.findall(msg.content)
        if not linki and not zapr:
            return
        g = msg.guild
        dane = bot.serwer(g.id)
        do = [m.display_name for m in msg.mentions if not m.bot]
        if msg.reference and isinstance(msg.reference.resolved, nextcord.Message) and msg.reference.resolved.author.id != msg.author.id:
            do.insert(0, "↩️ " + msg.reference.resolved.author.display_name)
        usun = False
        nsfw_powod = None
        ust18 = dane.get("nsfw") or {}
        if linki and ust18.get("wl", True) and not (hasattr(msg.channel, "is_nsfw") and msg.channel.is_nsfw()):
            from . import nsfw as NS

            wyniki = await asyncio.gather(*(NS.sprawdz(bot.hass, u) for u in linki[:5]), return_exceptions=True)
            nsfw_powod = next((w for w in wyniki if isinstance(w, str)), None)
        if nsfw_powod:
            await _kara_18(bot, g, msg, nsfw_powod, ust18.get("kara", "kick"), linki)
            return
        if zapr and dane.get("blokuj_zaproszenia", True) and isinstance(msg.author, nextcord.Member) and not _zwolniony(bot, msg.author):
            for kod in zapr:
                if not await _wlasne_zaproszenie(c, g, kod):
                    usun = True
                    break
        wpis = {
            "t": dt_util.now().isoformat(timespec="seconds"), "kto": msg.author.display_name, "kto_id": str(msg.author.id),
            "kanal": getattr(msg.channel, "name", "?"), "kanal_id": str(msg.channel.id),
            "linki": list(dict.fromkeys(linki + [f"discord.gg/{k}" for k in zapr if not any(k in x for x in linki)]))[:5],
            "do": do[:5], "usuniete": usun, "url": msg.jump_url,
        }
        dane.setdefault("linki", []).insert(0, wpis)
        del dane["linki"][MAX_LOG:]
        if usun:
            try:
                await msg.delete()
                await msg.channel.send(f"🚫 {msg.author.mention}, zaproszenia do innych serwerów są tu zablokowane.", delete_after=8)
            except nextcord.HTTPException:
                wpis["usuniete"] = False
            klucz = (g.id, msg.author.id)
            teraz = time.time()
            OSTRZEZENIA[klucz] = [t for t in OSTRZEZENIA.get(klucz, []) if teraz - t < 86400] + [teraz]
            if len(OSTRZEZENIA[klucz]) >= 3:
                try:
                    await msg.author.edit(timeout=timedelta(hours=1), reason="3× zaproszenie do innego serwera w ciągu doby")
                    wpis["kara"] = "🔇 wyciszony na 1 h"
                    OSTRZEZENIA.pop(klucz, None)
                except nextcord.HTTPException:
                    pass
        await bot.zapisz()
        lk = g.get_channel(int((dane.get("log_kanaly") or {}).get("linki") or dane.get("log_kanal") or 0))
        if lk and lk.id != msg.channel.id:
            e = nextcord.Embed(color=0xE53935 if usun else 0x5865F2,
                               description=("🚫 **Usunięte zaproszenie**\n" if usun else "") + "\n".join(f"🔗 {x}" for x in wpis["linki"]))
            e.set_author(name=f"{msg.author.display_name} → #{wpis['kanal']}", icon_url=msg.author.display_avatar.url)
            if do:
                e.add_field(name="Do kogo", value=", ".join(do)[:1000])
            if not usun:
                e.add_field(name="Wiadomość", value=f"[przejdź]({msg.jump_url})")
            if wpis.get("kara"):
                e.add_field(name="Kara", value=wpis["kara"])
            try:
                await lk.send(embed=e, allowed_mentions=nextcord.AllowedMentions.none())
            except nextcord.HTTPException:
                pass

    c.add_listener(_wiadomosc, "on_message")

    from .serwer import _moze

    @c.slash_command(name="warn", description="Daj komuś ostrzeżenie (domownicy/admin)", contexts=[nextcord.InteractionContextType.guild])
    async def warn_cmd(inter: nextcord.Interaction,
                       osoba: nextcord.Member = nextcord.SlashOption(description="Kto?"),
                       powod: str = nextcord.SlashOption(description="Za co?", max_length=300)):
        if not _moze(bot, inter):
            return await inter.response.send_message("🔒 Tylko domownicy albo administrator serwera.", ephemeral=True)
        if osoba.bot or osoba.id == inter.guild.owner_id:
            return await inter.response.send_message("🙃 Tej osobie nie dam ostrzeżenia.", ephemeral=True)
        await inter.response.defer(ephemeral=True)
        w = await warn(bot, inter.guild, osoba, powod, inter.user.display_name)
        await inter.followup.send(f"⚠️ Ostrzeżenie dla {osoba.mention}: **{w['ile']}/3** (30 dni)" + (f" → {w['kara']}" if w["kara"] else "")
                                  + ("" if w["dm"] else "\n(nie dostał(a) prywatnej wiadomości – ma je zablokowane)"), ephemeral=True)

    @c.slash_command(name="warn_usun", description="Usuń jedno ostrzeżenie (numer z /warny) (domownicy/admin)", contexts=[nextcord.InteractionContextType.guild])
    async def warn_usun_cmd(inter: nextcord.Interaction,
                            osoba: nextcord.Member = nextcord.SlashOption(description="Kto?"),
                            numer: int = nextcord.SlashOption(description="Numer ostrzeżenia z /warny (1 = najstarsze)", min_value=1)):
        if not _moze(bot, inter):
            return await inter.response.send_message("🔒 Tylko domownicy albo administrator serwera.", ephemeral=True)
        w = await usun_warn(bot, inter.guild.id, osoba.id, numer - 1)
        await inter.response.send_message(f"🗑️ Usunięte ostrzeżenie #{numer} dla {osoba.mention}: {w['powod']}" if w else "Nie ma takiego ostrzeżenia – sprawdź `/warny`.",
                                          ephemeral=True)

    @c.slash_command(name="warny", description="Ostrzeżenia danej osoby (domownicy/admin)", contexts=[nextcord.InteractionContextType.guild])
    async def warny_cmd(inter: nextcord.Interaction, osoba: nextcord.Member = nextcord.SlashOption(description="Kto?")):
        if not _moze(bot, inter):
            return await inter.response.send_message("🔒 Tylko domownicy albo administrator serwera.", ephemeral=True)
        l = warny(bot, inter.guild.id, osoba.id)
        txt = "\n".join(f"**{i}.** `{w['t'][:10]}` {w['powod']} – *{w['kto']}*" for i, w in enumerate(l, 1))[-1800:] or "Brak ostrzeżeń 😇"
        await inter.response.send_message(f"⚠️ **{osoba.display_name}** – ostrzeżeń: {len(l)}\n{txt}"[:1900], ephemeral=True)
