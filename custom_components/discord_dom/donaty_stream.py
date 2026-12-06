"""Sterowanie donatami na streamie (serwer donatów w Proxmox CT 104) przez Home Assistanta.

/donaty status | wstrzymaj | wznow | pomin | wyczysc | powiedz <tekst> | papiezowa | tts <wł/wył>
Korzysta z encji i skryptu z packages/donaty.yaml (script.donaty), więc bot nie zna klucza serwera.
Tylko właściciel i domownicy, odpowiedzi widzi tylko pytający.
"""
from __future__ import annotations

import logging

import nextcord

_LOGGER = logging.getLogger(__name__)


def _st(hass, eid: str, attr: str | None = None):
    s = hass.states.get(eid)
    if s is None:
        return None
    return s.attributes.get(attr) if attr else s.state


def _embed(hass) -> nextcord.Embed:
    stan = _st(hass, "sensor.donaty_stan")
    aktywne = stan == "aktywne"
    e = nextcord.Embed(title="💸 Donaty na streamie",
                       color=0x2ECC71 if aktywne else (0xE67E22 if stan == "pauza" else 0x95A5A6))
    if stan in (None, "unavailable", "unknown"):
        e.description = "⚠️ Serwer donatów nie odpowiada."
        return e
    e.add_field(name="Alerty", value="🟢 działają" if aktywne else "⏸️ **PAUZA**")
    e.add_field(name="Czeka w kolejce", value=str(_st(hass, "sensor.donaty_czekajace") or 0))
    e.add_field(name="Tipply", value=str(_st(hass, "sensor.donaty_tipply")))
    e.add_field(name="!tts z czatu", value="włączone" if _st(hass, "sensor.donaty_stan", "ttsCmd") else "wyłączone")
    e.add_field(name="21:37", value=("włączona" if _st(hass, "sensor.donaty_stan", "papiezowa") else "wyłączona")
                + ("" if _st(hass, "sensor.donaty_stan", "barka") else " (brak Barki)"))
    e.add_field(name="Motyw", value="🎄 świąteczny" if _st(hass, "sensor.donaty_stan", "swieta") else "zwykły")
    cel = _st(hass, "sensor.donaty_cel")
    if cel not in (None, "unavailable", "unknown"):
        e.add_field(name=f"Cel: {_st(hass, 'sensor.donaty_cel', 'title') or '–'}",
                    value=f"{float(cel):.2f} / {_st(hass, 'sensor.donaty_cel', 'target')} zł "
                          f"({_st(hass, 'sensor.donaty_cel', 'percent')}%)", inline=False)
    ost = _st(hass, "sensor.donaty_ostatni")
    if ost and ost not in ("brak", "unavailable", "unknown"):
        msg = (_st(hass, "sensor.donaty_ostatni", "message") or "")[:200]
        e.add_field(name="Ostatni donat", value=f"**{ost}**" + (f"\n> {msg}" if msg else ""), inline=False)
    return e


async def _polecenie(bot, cmd: str, dane: dict | None = None) -> None:
    await bot.hass.services.async_call("script", "donaty", {"cmd": cmd, "dane": dane or {}}, blocking=True)
    await bot.hass.services.async_call("homeassistant", "update_entity",
                                       {"entity_id": ["sensor.donaty_stan", "sensor.donaty_czekajace"]}, blocking=True)


def rejestruj(c: nextcord.Client, bot) -> None:
    def wolno(inter: nextcord.Interaction) -> bool:
        return inter.user.id in getattr(bot, "wlasciciele", set()) or bot.wolno(inter.user.id)

    async def wykonaj(inter: nextcord.Interaction, cmd: str, ok: str, dane: dict | None = None):
        if not wolno(inter):
            return await inter.response.send_message("🔒 To sterowanie jest tylko dla streamera.", ephemeral=True)
        await inter.response.defer(ephemeral=True)
        try:
            await _polecenie(bot, cmd, dane)
        except Exception as err:  # noqa: BLE001
            _LOGGER.warning("Donaty – polecenie %s nie wyszło", cmd, exc_info=True)
            return await inter.followup.send(f"⚠️ Nie wyszło: {err}", ephemeral=True)
        await inter.followup.send(ok, embed=_embed(bot.hass), ephemeral=True)

    @c.slash_command(name="donaty", description="Sterowanie donatami na streamie 💸")
    async def donaty(inter: nextcord.Interaction):
        pass

    @donaty.subcommand(name="status", description="Stan donatów: pauza, Tipply, cel, ostatni donat")
    async def status(inter: nextcord.Interaction):
        if not wolno(inter):
            return await inter.response.send_message("🔒 To sterowanie jest tylko dla streamera.", ephemeral=True)
        await inter.response.send_message(embed=_embed(bot.hass), ephemeral=True)

    @donaty.subcommand(name="wstrzymaj", description="Pauza – donaty czekają i polecą po wznowieniu")
    async def wstrzymaj(inter: nextcord.Interaction):
        await wykonaj(inter, "pause", "⏸️ Donaty wstrzymane – czekają w kolejce.")

    @donaty.subcommand(name="wznow", description="Wznów alerty (czekające donaty polecą po kolei)")
    async def wznow(inter: nextcord.Interaction):
        await wykonaj(inter, "resume", "▶️ Donaty wznowione.")

    @donaty.subcommand(name="pomin", description="Pomiń alert, który teraz leci")
    async def pomin(inter: nextcord.Interaction):
        await wykonaj(inter, "skip", "⏭️ Pominięte.")

    @donaty.subcommand(name="wyczysc", description="Wyczyść kolejkę czekających donatów")
    async def wyczysc(inter: nextcord.Interaction):
        await wykonaj(inter, "clear", "🗑️ Kolejka wyczyszczona.")

    @donaty.subcommand(name="papiezowa", description="Odpal godzinę papieżową teraz 🕯️")
    async def papiezowa(inter: nextcord.Interaction):
        await wykonaj(inter, "papiezowa", "🕯️ Wybiła godzina!")

    @donaty.subcommand(name="lastchristmas", description="Odpal Last Christmas na streamie 🎄")
    async def lastchristmas(inter: nextcord.Interaction):
        await wykonaj(inter, "lastchristmas", "🎄 Last Christmas leci!")

    @donaty.subcommand(name="tts", description="Włącz/wyłącz !tts z czatu")
    async def tts(inter: nextcord.Interaction,
                  wlaczone: bool = nextcord.SlashOption(name="wlaczone", description="Czy !tts ma działać?")):
        await wykonaj(inter, "tts-cmd", f"🗣️ !tts z czatu {'włączone' if wlaczone else 'wyłączone'}.", {"enabled": wlaczone})

    @donaty.subcommand(name="powiedz", description="Tekst przeczytany na streamie (lektor)")
    async def powiedz(inter: nextcord.Interaction,
                      tekst: str = nextcord.SlashOption(description="Co ma przeczytać?", max_length=400),
                      glos: str = nextcord.SlashOption(description="Głos (domyślnie Zofia)", required=False, default="zofia",
                                                       choices={"Zofia": "zofia", "Marek": "marek", "Papież": "papiez",
                                                                "Demon": "demon", "Robot": "robot", "Dziadek": "dziadek",
                                                                "Spiker stadionowy": "stadion", "Lektor zwiastuna": "zwiastun"})):
        await wykonaj(inter, "say", "🗣️ Leci na streamie.", {"text": tekst, "voice": glos})
