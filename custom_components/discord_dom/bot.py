"""Bot Discord działający wewnątrz Home Assistanta (nextcord)."""
from __future__ import annotations

import asyncio
from datetime import date, datetime
import logging
from typing import Any

import nextcord

from homeassistant.components import conversation, persistent_notification
from homeassistant.components.homeassistant.exposed_entities import async_should_expose
from homeassistant.core import Context, HomeAssistant, callback
from homeassistant.helpers.dispatcher import async_dispatcher_send
from homeassistant.util import dt as dt_util

from . import swieta as S
from .const import DOMAIN, STRONA, UPRAWNIENIA

_LOGGER = logging.getLogger(__name__)
SYGNAL = f"{DOMAIN}_status"
KOLOR = 0x41BDF5
KOLOR_SW = 0xC0392B
ON_OFF = ("light", "switch", "fan", "input_boolean", "media_player", "climate", "cover", "vacuum", "humidifier", "siren", "automation", "script", "scene", "button", "lock")


class DomBot:
    """Opakowanie klienta nextcord: komendy, rozmowa z Assist, wysyłanie wiadomości."""

    def __init__(self, hass: HomeAssistant, token: str, kanal: int | None, uzytkownicy: set[int], agent_id: str | None) -> None:
        self.hass = hass
        self.token = token
        self.kanal = kanal
        self.uzytkownicy = set(uzytkownicy)
        self.agent_id = agent_id
        self.polaczony = False
        self.nazwa = None
        self.zaproszenie = None
        self._rozmowy: dict[int, str] = {}
        self._task: asyncio.Task | None = None
        self.client = nextcord.Client(intents=nextcord.Intents.default(), activity=nextcord.Game("🏠 Pilnuję domu"))
        self._rejestruj()

    # ------------------------------------------------------------------ cykl życia
    async def start(self) -> None:
        self._task = self.hass.async_create_background_task(self._petla(), f"{DOMAIN}_bot")

    async def _petla(self) -> None:
        opoznienie = 5
        while True:
            try:
                await self.client.start(self.token, reconnect=True)
                return
            except nextcord.LoginFailure:
                _LOGGER.error("Discord odrzucił token bota – sprawdź go w konfiguracji integracji")
                return
            except asyncio.CancelledError:
                raise
            except Exception as err:  # noqa: BLE001
                _LOGGER.warning("Bot Discord rozłączony (%s), ponawiam za %s s", err, opoznienie)
                self._ustaw(False)
                await asyncio.sleep(opoznienie)
                opoznienie = min(opoznienie * 2, 300)
                try:
                    await self.client.close()
                except Exception:  # noqa: BLE001
                    pass
                self.client = nextcord.Client(intents=nextcord.Intents.default(), activity=nextcord.Game("🏠 Pilnuję domu"))
                self._rejestruj()

    async def stop(self) -> None:
        try:
            await self.client.close()
        finally:
            if self._task:
                self._task.cancel()
            self._ustaw(False)

    @callback
    def _ustaw(self, stan: bool) -> None:
        self.polaczony = stan
        async_dispatcher_send(self.hass, SYGNAL)

    # ------------------------------------------------------------------ pomocnicze
    def wolno(self, uid: int) -> bool:
        return uid in self.uzytkownicy

    def _dzis(self) -> date:
        return dt_util.now().date()

    def _encje(self, zapytanie: str) -> list[str]:
        q = (zapytanie or "").lower()
        out = []
        for st in self.hass.states.async_all():
            if not async_should_expose(self.hass, conversation.DOMAIN, st.entity_id):
                continue
            nazwa = st.name or st.entity_id
            if q in st.entity_id.lower() or q in nazwa.lower():
                out.append(st.entity_id)
            if len(out) >= 25:
                break
        return out

    def _opis(self, eid: str) -> str:
        st = self.hass.states.get(eid)
        if st is None:
            return f"Nie znam encji `{eid}`."
        jedn = st.attributes.get("unit_of_measurement") or ""
        return f"**{st.name}**: {st.state} {jedn}".strip()

    async def _odmow(self, inter: nextcord.Interaction) -> None:
        await inter.response.send_message("🔒 Tylko domownicy mogą sterować domem.", ephemeral=True)

    async def zapytaj(self, tekst: str, klucz: int) -> str:
        agent = self.agent_id
        if not agent:
            try:
                from homeassistant.components.assist_pipeline import async_get_pipeline

                agent = async_get_pipeline(self.hass).conversation_engine
            except Exception:  # noqa: BLE001
                agent = None
        wynik = await conversation.async_converse(
            self.hass, tekst, self._rozmowy.get(klucz), Context(), language="pl", agent_id=agent
        )
        if wynik.conversation_id:
            self._rozmowy[klucz] = wynik.conversation_id
        mowa = wynik.response.speech.get("plain", {}).get("speech") if wynik.response.speech else None
        return (mowa or "🤔 Nie mam odpowiedzi.")[:1990]

    async def wyslij(self, tresc: str, kanal_id: int | None = None, uzytkownik_id: int | None = None, tytul: str | None = None) -> None:
        if uzytkownik_id:
            cel = await self.client.fetch_user(uzytkownik_id)
        else:
            kid = kanal_id or self.kanal
            if not kid:
                raise ValueError("Brak kanału – ustaw kanał powiadomień w opcjach integracji albo podaj kanal_id")
            cel = self.client.get_channel(kid) or await self.client.fetch_channel(kid)
        if tytul:
            await cel.send(embed=nextcord.Embed(title=tytul, description=tresc[:4000], color=KOLOR))
        else:
            await cel.send(tresc[:2000])

    async def aktualizuj_status(self) -> None:
        d = self._dzis()
        if d.month == 12 and d.day < 24:
            txt = f"🎄 Do Wigilii: {S.dni(S.do_wigilii(d))}"
        elif d.month == 12 and d.day in (24, 25, 26):
            txt = "🎄 Wesołych Świąt!"
        elif d.month == 12 and d.day == 31:
            txt = "🥂 Sylwester!"
        else:
            sw = S.swieto_dzis(d)
            txt = f"{sw[2]} {sw[1]}" if sw else "🏠 Pilnuję domu"
        if self.client.is_ready():
            await self.client.change_presence(activity=nextcord.Game(txt))

    async def codzienny_wpis(self) -> None:
        """Okienko adwentowe 1–24.12, życzenia w polskie święta."""
        if not self.kanal or not self.client.is_ready():
            return
        d = self._dzis()
        if d.month == 12 and d.day <= 24:
            e = nextcord.Embed(title=f"🎄 Okienko {d.day} z 24", description=S.ADWENT[d.day - 1], color=KOLOR_SW)
            e.set_footer(text=("Dziś Wigilia! ⭐" if d.day == 24 else f"Do Wigilii: {S.dni(S.do_wigilii(d))}") + " · kalendarz: " + STRONA)
            await self.wyslij_embed(e)
        sw = S.swieto_dzis(d)
        if sw and not (d.month == 12 and d.day == 24):
            await self.wyslij_embed(nextcord.Embed(title=f"{sw[2]} {sw[1]}", description=sw[3], color=KOLOR_SW))
        await self.aktualizuj_status()

    async def wyslij_embed(self, e: nextcord.Embed) -> None:
        kanal = self.client.get_channel(self.kanal) or await self.client.fetch_channel(self.kanal)
        await kanal.send(embed=e)

    # ------------------------------------------------------------------ zdarzenia i komendy
    def _rejestruj(self) -> None:
        c = self.client
        bot = self

        @c.event
        async def on_ready():
            info = await c.application_info()
            wlasciciele = {m.id for m in info.team.members} if info.team else {info.owner.id}
            bot.uzytkownicy |= wlasciciele
            bot.nazwa = str(c.user)
            bot.zaproszenie = (
                f"https://discord.com/oauth2/authorize?client_id={c.user.id}&scope=bot%20applications.commands&permissions={UPRAWNIENIA}"
            )
            _LOGGER.info("Bot Discord %s połączony, serwery: %s", c.user, len(c.guilds))
            if not c.guilds:
                persistent_notification.async_create(
                    bot.hass,
                    f"Bot **{c.user}** działa, ale nie jest jeszcze na żadnym serwerze.\n\n[Dodaj go do swojego serwera Discord]({bot.zaproszenie})",
                    title="Discord – bot domowy",
                    notification_id=f"{DOMAIN}_zaproszenie",
                )
            else:
                persistent_notification.async_dismiss(bot.hass, f"{DOMAIN}_zaproszenie")
            bot._ustaw(True)
            await bot.aktualizuj_status()

        @c.event
        async def on_disconnect():
            bot._ustaw(False)

        @c.event
        async def on_resumed():
            bot._ustaw(True)

        @c.event
        async def on_message(msg: nextcord.Message):
            if msg.author.bot or c.user is None:
                return
            prywatna = isinstance(msg.channel, nextcord.DMChannel)
            if not prywatna and c.user not in msg.mentions:
                return
            tekst = msg.content.replace(f"<@{c.user.id}>", "").replace(f"<@!{c.user.id}>", "").strip()
            self.hass.bus.async_fire(
                f"{DOMAIN}_wiadomosc",
                {"uzytkownik": str(msg.author), "uzytkownik_id": msg.author.id, "kanal_id": msg.channel.id, "tresc": tekst, "domownik": bot.wolno(msg.author.id)},
            )
            if not tekst:
                await msg.reply("Cześć! 👋 Napisz pytanie albo użyj `/pomoc`.")
                return
            if not bot.wolno(msg.author.id):
                await msg.reply(f"🎄 {S.zart(bot._dzis())}\n\n*(Rozmawiam z AI tylko z domownikami – spróbuj `/swieta` albo `/zart`.)*")
                return
            async with msg.channel.typing():
                try:
                    odp = await bot.zapytaj(tekst, msg.channel.id)
                except Exception as err:  # noqa: BLE001
                    _LOGGER.exception("Błąd rozmowy z Assist")
                    odp = f"⚠️ Nie udało się zapytać Home Assistanta: {err}"
            await msg.reply(odp)

        # --- dla wszystkich
        @c.slash_command(name="pomoc", description="Co potrafi bot domowy")
        async def pomoc(inter: nextcord.Interaction):
            e = nextcord.Embed(title="🏠 Bot domowy", color=KOLOR, description=(
                "**Dla wszystkich**\n`/swieta` – odliczanie do Wigilii i najbliższe święta\n`/adwent` – dzisiejsze okienko kalendarza\n"
                "`/sylwester` – ile do Nowego Roku\n`/zart` – suchar (w grudniu świąteczny)\n\n"
                "**Dla domowników**\n`/zapytaj` – pytanie do asystenta Home Assistanta (AI)\n`/dom` – podsumowanie domu\n"
                "`/stan` – stan encji\n`/wlacz`, `/wylacz` – sterowanie\nOznacz mnie `@` albo napisz prywatnie, żeby pogadać."))
            e.set_footer(text="Home Assistant · " + STRONA)
            await inter.response.send_message(embed=e)

        @c.slash_command(name="swieta", description="Odliczanie do Wigilii i najbliższe polskie święta")
        async def swieta_cmd(inter: nextcord.Interaction):
            d = bot._dzis()
            sw = S.swieto_dzis(d)
            n = S.do_wigilii(d)
            opis = (f"**Dziś: {sw[2]} {sw[1]}!** {sw[3]}\n\n" if sw else "") + (
                "⭐ **Dziś Wigilia!**" if n == 0 else f"🎄 Do Wigilii: **{S.dni(n)}**")
            opis += "\n\n" + "\n".join(f"{e} {nazwa} – za {S.dni((dd - d).days)}" for dd, nazwa, e, _ in S.nastepne(d, 6))
            await inter.response.send_message(embed=nextcord.Embed(title="📅 Polskie święta", description=opis, color=KOLOR_SW))

        @c.slash_command(name="adwent", description="Dzisiejsze okienko adwentowego kalendarza Home Assistanta")
        async def adwent(inter: nextcord.Interaction):
            d = bot._dzis()
            if d.month == 12 and d.day <= 24:
                e = nextcord.Embed(title=f"🎄 Okienko {d.day} z 24", description=S.ADWENT[d.day - 1], color=KOLOR_SW)
            else:
                ile = (date(d.year if d.month < 12 else d.year + 1, 12, 1) - d).days
                e = nextcord.Embed(title="🎄 Kalendarz adwentowy", description=f"Pierwsze okienko otworzy się za **{S.dni(ile)}** (1 grudnia).", color=KOLOR_SW)
            e.set_footer(text=STRONA)
            await inter.response.send_message(embed=e)

        @c.slash_command(name="sylwester", description="Ile zostało do Nowego Roku")
        async def sylwester(inter: nextcord.Interaction):
            teraz = dt_util.now()
            cel = teraz.replace(year=teraz.year + 1, month=1, day=1, hour=0, minute=0, second=0, microsecond=0)
            s = int((cel - teraz).total_seconds())
            dd, h, m = s // 86400, s % 86400 // 3600, s % 3600 // 60
            txt = f"🥂 Do Nowego Roku {teraz.year + 1}: **{dd} d {h} h {m} min**" if dd else f"🎆 Do północy: **{h} h {m} min**!"
            await inter.response.send_message(txt)

        @c.slash_command(name="zart", description="Losowy suchar (w grudniu świąteczny)")
        async def zart(inter: nextcord.Interaction):
            await inter.response.send_message("😄 " + S.zart(bot._dzis()))

        # --- dla domowników
        @c.slash_command(name="zapytaj", description="Zapytaj asystenta Home Assistanta (AI)")
        async def zapytaj(inter: nextcord.Interaction, pytanie: str = nextcord.SlashOption(description="O co zapytać")):
            if not bot.wolno(inter.user.id):
                return await bot._odmow(inter)
            await inter.response.defer()
            try:
                odp = await bot.zapytaj(pytanie, inter.channel_id or inter.user.id)
            except Exception as err:  # noqa: BLE001
                odp = f"⚠️ {err}"
            await inter.followup.send(f"> {pytanie[:200]}\n{odp}"[:2000])

        @c.slash_command(name="dom", description="Podsumowanie domu (tylko dla domowników)")
        async def dom(inter: nextcord.Interaction):
            if not bot.wolno(inter.user.id):
                return await bot._odmow(inter)
            st = bot.hass.states
            osoby = st.async_all("person")
            w_domu = [o.name for o in osoby if o.state == "home"]
            swiatla = [s for s in st.async_all("light") if s.state == "on"]
            pogoda = next(iter(st.async_all("weather")), None)
            linie = [f"👪 W domu: **{', '.join(w_domu) or 'nikogo'}** ({len(w_domu)}/{len(osoby)})",
                     f"💡 Włączone światła: **{len(swiatla)}**" + (f" ({', '.join(s.name for s in swiatla[:6])})" if swiatla else "")]
            if pogoda:
                linie.append(f"🌤️ Pogoda: **{pogoda.state}**, {pogoda.attributes.get('temperature')} {pogoda.attributes.get('temperature_unit', '°C')}")
            d = bot._dzis()
            if S.sezon(d):
                linie.append(f"🎄 Do Wigilii: **{S.dni(S.do_wigilii(d))}**" if d.month == 12 and d.day < 24 else "🎄 Sezon świąteczny")
            await inter.response.send_message(embed=nextcord.Embed(title="🏠 Dom", description="\n".join(linie), color=KOLOR), ephemeral=True)

        @c.slash_command(name="stan", description="Stan encji udostępnionej asystentowi")
        async def stan(inter: nextcord.Interaction, encja: str = nextcord.SlashOption(description="Encja", autocomplete=True)):
            if not bot.wolno(inter.user.id):
                return await bot._odmow(inter)
            if not async_should_expose(bot.hass, conversation.DOMAIN, encja):
                return await inter.response.send_message("Ta encja nie jest udostępniona asystentowi.", ephemeral=True)
            await inter.response.send_message(bot._opis(encja), ephemeral=True)

        async def steruj(inter: nextcord.Interaction, encja: str, wlacz: bool):
            if not bot.wolno(inter.user.id):
                return await bot._odmow(inter)
            if not async_should_expose(bot.hass, conversation.DOMAIN, encja):
                return await inter.response.send_message("Ta encja nie jest udostępniona asystentowi.", ephemeral=True)
            dom_ = encja.split(".")[0]
            if dom_ not in ON_OFF:
                return await inter.response.send_message("Tej encji nie da się włączyć/wyłączyć.", ephemeral=True)
            if dom_ in ("scene", "script", "button"):
                usl = {"scene": ("scene", "turn_on"), "script": ("script", "turn_on"), "button": ("button", "press")}[dom_]
            elif dom_ == "lock":
                usl = ("lock", "unlock" if wlacz else "lock")
            else:
                usl = ("homeassistant", "turn_on" if wlacz else "turn_off")
            await inter.response.defer()
            try:
                await bot.hass.services.async_call(usl[0], usl[1], {"entity_id": encja}, blocking=True, context=Context())
            except Exception as err:  # noqa: BLE001
                return await inter.followup.send(f"⚠️ Nie udało się: {err}")
            await asyncio.sleep(0.6)
            await inter.followup.send(("✅ " if wlacz else "⏹️ ") + bot._opis(encja))

        @c.slash_command(name="wlacz", description="Włącz urządzenie (tylko domownicy)")
        async def wlacz(inter: nextcord.Interaction, encja: str = nextcord.SlashOption(description="Co włączyć", autocomplete=True)):
            await steruj(inter, encja, True)

        @c.slash_command(name="wylacz", description="Wyłącz urządzenie (tylko domownicy)")
        async def wylacz(inter: nextcord.Interaction, encja: str = nextcord.SlashOption(description="Co wyłączyć", autocomplete=True)):
            await steruj(inter, encja, False)

        async def podpowiedz(inter: nextcord.Interaction, encja: str):
            if not bot.wolno(inter.user.id):
                return await inter.response.send_autocomplete([])
            wynik = {}
            for e in bot._encje(encja):
                st = bot.hass.states.get(e)
                wynik[f"{(st.name if st else e)[:60]} ({e})"[:100]] = e[:100]
            await inter.response.send_autocomplete(wynik)

        for kom in (stan, wlacz, wylacz):
            kom.on_autocomplete("encja")(podpowiedz)
