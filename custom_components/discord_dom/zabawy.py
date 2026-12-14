"""Świąteczne zabawy: Mikołajki (losowanie prezentów), śnieżki, quiz, wspólna choinka, ranking."""
from __future__ import annotations

import logging
import random
import time

import nextcord

from homeassistant.util import dt as dt_util

_LOGGER = logging.getLogger(__name__)
ZIELONY = 0x2E7D32
CZERWONY = 0xC0392B
KANAL_ZABAW = "❄️┃zabawy"

PYTANIA = [
    ("Ile potraw tradycyjnie stoi na wigilijnym stole?", ["7", "10", "12", "24"], 2),
    ("Na co czekamy, zanim zasiądziemy do wieczerzy wigilijnej?", ["Na Mikołaja", "Na pierwszą gwiazdkę", "Na północ", "Na kolędników"], 1),
    ("Jak nazywa się renifer Mikołaja z czerwonym nosem?", ["Kometek", "Rudolf", "Błyskawiczny", "Tancerz"], 1),
    ("Co łamiemy przy wigilijnym stole?", ["Chleb", "Opłatek", "Piernik", "Makowiec"], 1),
    ("Jak nazywa się msza odprawiana o północy w Wigilię?", ["Roraty", "Pasterka", "Nieszpory", "Gorzkie żale"], 1),
    ("Którego dnia obchodzimy Mikołajki?", ["4 grudnia", "6 grudnia", "8 grudnia", "13 grudnia"], 1),
    ("Dla kogo zostawia się dodatkowe nakrycie przy stole wigilijnym?", ["Dla Mikołaja", "Dla zbłąkanego wędrowca", "Dla kota", "Dla sąsiada"], 1),
    ("Kto napisał „Opowieść wigilijną”?", ["Charles Dickens", "Hans Christian Andersen", "Bracia Grimm", "Adam Mickiewicz"], 0),
    ("Jak nazywają się poranne msze w adwencie?", ["Pasterki", "Roraty", "Godzinki", "Majówki"], 1),
    ("Co według tradycji kładzie się pod obrusem wigilijnym?", ["Monetę", "Sianko", "Liść laurowy", "Opłatek"], 1),
    ("Którą rybę najczęściej jemy w Polsce w Wigilię?", ["Łososia", "Karpia", "Dorsza", "Pstrąga"], 1),
    ("Z jakiego kraju pochodzi zwyczaj ubierania choinki?", ["Z Polski", "Z Niemiec", "Z Francji", "Z Włoch"], 1),
    ("Ile niedziel ma adwent?", ["2", "3", "4", "5"], 2),
    ("Która kolęda powstała w Austrii w 1818 roku?", ["Bóg się rodzi", "Cicha noc", "Dzisiaj w Betlejem", "Lulajże, Jezuniu"], 1),
    ("Kto przynosi prezenty w Wigilię na Śląsku?", ["Dzieciątko", "Gwiazdor", "Aniołek", "Dziadek Mróz"], 0),
    ("Kto przynosi prezenty w Wielkopolsce?", ["Gwiazdor", "Aniołek", "Dzieciątko", "Babuszka"], 0),
    ("Który dzień jest najkrótszy w roku?", ["1 grudnia", "21 grudnia", "24 grudnia", "1 stycznia"], 1),
    ("Co oznaczają litery K+M+B pisane kredą na drzwiach?", ["Imiona Trzech Króli", "Kolęda, Modlitwa, Błogosławieństwo", "Kolejne miesiące", "Kraków, Malbork, Bydgoszcz"], 0),
    ("Jak nazywa się zupa wigilijna z buraków z uszkami?", ["Żurek", "Barszcz czerwony", "Kapuśniak", "Rosół"], 1),
    ("Co Home Assistant może zrobić z choinką na gniazdku smart?", ["Podlać ją", "Włączyć lampki o zachodzie słońca", "Ubrać ją", "Kupić nową"], 1),
    ("W jakim mieście w Polsce jest słynny jarmark bożonarodzeniowy na Rynku Głównym?", ["Gdańsk", "Kraków", "Poznań", "Wrocław"], 1),
    ("Jak po polsku mówi się na Świętego Mikołaja w Rosji?", ["Dziadek Mróz", "Gwiazdor", "Aniołek", "Pan Zima"], 0),
    ("Ile reniferów (bez Rudolfa) ciągnie sanie Mikołaja?", ["6", "8", "9", "12"], 1),
    ("Kiedy kończy się okres świąteczny według tradycji?", ["1 stycznia", "6 stycznia", "2 lutego", "14 lutego"], 2),
    ("Co pieczemy z pierników na święta?", ["Chatkę", "Rogale", "Pączki", "Faworki"], 0),
]

SNIEZKI_TRAF = [
    "🎯 {a} trafia {b} prosto w czapkę! ❄️",
    "💥 Bum! {a} rzuca śnieżką i {b} wygląda jak bałwan ☃️",
    "🎯 {a} trafia {b} w plecy – zdrada! ❄️",
    "❄️ {a} wrzuca {b} śnieg za kołnierz. Brrr! 🥶",
    "🎯 Strzał roku! {a} trafia {b} z drugiego końca podwórka ⛄",
]
SNIEZKI_PUDLO = [
    "💨 {a} rzuca… i trafia w choinkę. {b} się śmieje 🎄",
    "🙈 {a} pudłuje, a {b} odpowiada kontratakiem! (bez punktów)",
    "🐕 Śnieżkę {a} złapał w locie pies sąsiada. {b} bezpieczny/a.",
    "💨 {b} robi unik jak ninja. {a} – pudło!",
    "☀️ Śnieżka {a} roztopiła się w locie. {b} ma szczęście.",
]
BOMBKI = ["🔴", "🟡", "🔵", "🟣", "🟠", "⭐", "🎁", "🔔", "🍬", "❄️", "🕯️", "🦌"]


def _g(bot, gid: int) -> dict:
    d = bot.serwer(gid)
    d.setdefault("punkty", {})
    d.setdefault("choinka", [])
    d.setdefault("zyczenia", {})
    return d


def _dodaj_punkty(bot, gid: int, uid: int, ile: int) -> int:
    p = _g(bot, gid)["punkty"]
    p[str(uid)] = p.get(str(uid), 0) + ile
    return p[str(uid)]


# ---------------------------------------------------------------- quiz
def nowy_quiz(bot) -> tuple[nextcord.Embed, nextcord.ui.View]:
    nr = random.randrange(len(PYTANIA))
    pyt, odp, _ = PYTANIA[nr]
    qid = f"{int(time.time() * 1000) % 10**10}"
    bot.quizy[qid] = {"nr": nr, "odp": set(), "pierwszy": None}
    if len(bot.quizy) > 60:
        for k in list(bot.quizy)[:-60]:
            bot.quizy.pop(k, None)
    e = nextcord.Embed(title="🧠 Świąteczny quiz", description=f"**{pyt}**\n\nPierwsza dobra odpowiedź: **+3 pkt**, każda kolejna: **+1 pkt**.", color=ZIELONY)
    e.set_footer(text="Jedna próba na osobę · /ranking")
    v = nextcord.ui.View(timeout=None, auto_defer=False)
    for i, o in enumerate(odp):
        v.add_item(nextcord.ui.Button(label=o[:80], style=nextcord.ButtonStyle.secondary, custom_id=f"dd_quiz:{qid}:{i}", row=i // 2))
    return e, v


async def _odpowiedz_quiz(bot, inter: nextcord.Interaction, qid: str, i: int) -> None:
    q = bot.quizy.get(qid)
    if q is None:
        await inter.response.send_message("⌛ Ten quiz już się zakończył – zagraj w nowy: `/quiz`.", ephemeral=True)
        return
    if inter.user.id in q["odp"]:
        await inter.response.send_message("Już odpowiadałeś/aś na to pytanie 🙂", ephemeral=True)
        return
    q["odp"].add(inter.user.id)
    pyt, odp, ok = PYTANIA[q["nr"]]
    if i != ok:
        await inter.response.send_message(f"❌ Niestety! Poprawna odpowiedź to **{odp[ok]}**.", ephemeral=True)
        return
    if inter.guild is None:
        await inter.response.send_message("✅ Dobrze!", ephemeral=True)
        return
    if q["pierwszy"] is None:
        q["pierwszy"] = inter.user.id
        suma = _dodaj_punkty(bot, inter.guild.id, inter.user.id, 3)
        await bot.zapisz()
        e = inter.message.embeds[0] if inter.message and inter.message.embeds else None
        if e:
            e.add_field(name="🏆 Pierwszy/a", value=f"{inter.user.mention} – {odp[ok]}", inline=False)
            await inter.response.edit_message(embed=e)
            await inter.followup.send(f"✅ Brawo, pierwsza dobra odpowiedź! **+3 pkt** (razem {suma})", ephemeral=True)
        else:
            await inter.response.send_message(f"✅ Brawo! **+3 pkt** (razem {suma})", ephemeral=True)
    else:
        suma = _dodaj_punkty(bot, inter.guild.id, inter.user.id, 1)
        await bot.zapisz()
        await inter.response.send_message(f"✅ Dobrze! **+1 pkt** (razem {suma})", ephemeral=True)


# ---------------------------------------------------------------- choinka
def rysuj_choinke(bombki: list[dict]) -> str:
    ozdoby = [b["e"] for b in bombki[-25:]]
    miejsca = dict(zip(random.Random(len(bombki)).sample(range(25), len(ozdoby)), ozdoby))
    wiersze = ["　" * 4 + "⭐"]
    k = 0
    for n in (1, 3, 5, 7, 9):
        rzad = "".join(miejsca.get(k + i, "🟩") for i in range(n))
        k += n
        wiersze.append("　" * ((9 - n) // 2) + rzad)
    wiersze.append("　" * 4 + "🟫")
    return "\n".join(wiersze)


def embed_choinki(bot, g: nextcord.Guild) -> nextcord.Embed:
    lst = _g(bot, g.id)["choinka"]
    e = nextcord.Embed(title=f"🎄 Wspólna choinka serwera {g.name}", description=rysuj_choinke(lst), color=ZIELONY)
    if lst:
        ost = [f"{b['e']} <@{b['u']}>" + (f": {b['t']}" if b.get("t") else "") for b in lst[-5:]]
        e.add_field(name=f"Bombek: {len(lst)} · ostatnio powieszone", value="\n".join(reversed(ost))[:1024], inline=False)
    else:
        e.add_field(name="Pusto!", value="Powieś pierwszą bombkę: `/bombka`", inline=False)
    e.set_footer(text="Jedna bombka na osobę dziennie · +1 pkt")
    return e


# ---------------------------------------------------------------- Mikołajki
def embed_mikolajek(g: nextcord.Guild, m: dict) -> nextcord.Embed:
    e = nextcord.Embed(
        title="🎁 Mikołajki – losowanie prezentów",
        color=CZERWONY,
        description=(
            "Każdy kupuje **jeden prezent** dla wylosowanej osoby – i nikt nie wie, kto jest czyim Mikołajem 🤫\n\n"
            "Kliknij **🎁 Dołączam**, a potem wpisz `/mikolajki zyczenia`, żeby Twój Mikołaj wiedział, co lubisz."
        ),
    )
    if m.get("budzet"):
        e.add_field(name="💰 Budżet", value=m["budzet"])
    if m.get("termin"):
        e.add_field(name="📅 Wręczenie", value=m["termin"])
    lista = ", ".join(f"<@{u}>" for u in m["uczestnicy"]) or "na razie nikt"
    e.add_field(name=f"👥 Uczestnicy ({len(m['uczestnicy'])})", value=lista[:1024], inline=False)
    if m.get("pary"):
        e.add_field(name="✅ Wylosowane!", value="Każdy dostał prywatną wiadomość od bota. Przypomnienie: `/mikolajki moj`", inline=False)
    e.set_footer(text=f"Organizator: {m.get('org_nazwa', '?')}")
    return e


def widok_mikolajek(zamkniete: bool = False) -> nextcord.ui.View:
    v = nextcord.ui.View(timeout=None, auto_defer=False)
    v.add_item(nextcord.ui.Button(label="Dołączam", emoji="🎁", style=nextcord.ButtonStyle.success, custom_id="dd_mik:tak", disabled=zamkniete))
    v.add_item(nextcord.ui.Button(label="Rezygnuję", style=nextcord.ButtonStyle.secondary, custom_id="dd_mik:nie", disabled=zamkniete))
    return v


def wylosuj_pary(uczestnicy: list[int]) -> dict[str, int]:
    """Jeden cykl – nikt nie losuje siebie, a każdy dostaje i daje dokładnie jeden prezent."""
    u = list(uczestnicy)
    random.shuffle(u)
    return {str(u[i]): u[(i + 1) % len(u)] for i in range(len(u))}


async def _klik_mikolajki(bot, inter: nextcord.Interaction, akcja: str) -> None:
    if inter.guild is None:
        return
    m = _g(bot, inter.guild.id).get("mikolajki")
    if not m:
        await inter.response.send_message("Te Mikołajki już się zakończyły.", ephemeral=True)
        return
    if m.get("pary"):
        await inter.response.send_message("Losowanie już się odbyło – zapisy zamknięte 🎁", ephemeral=True)
        return
    uid = inter.user.id
    if akcja == "tak":
        if uid in m["uczestnicy"]:
            await inter.response.send_message("Już jesteś na liście 🎅", ephemeral=True)
            return
        m["uczestnicy"].append(uid)
    else:
        if uid not in m["uczestnicy"]:
            await inter.response.send_message("Nie było Cię na liście.", ephemeral=True)
            return
        m["uczestnicy"].remove(uid)
    await bot.zapisz()
    await inter.response.edit_message(embed=embed_mikolajek(inter.guild, m), view=widok_mikolajek())


async def obsluz_przycisk(bot, inter: nextcord.Interaction) -> None:
    if inter.type != nextcord.InteractionType.component:
        return
    cid = (inter.data or {}).get("custom_id", "")
    if not cid.startswith("dd_"):
        return
    try:
        if cid.startswith("dd_quiz:"):
            _, qid, i = cid.split(":")
            await _odpowiedz_quiz(bot, inter, qid, int(i))
        elif cid.startswith("dd_mik:"):
            await _klik_mikolajki(bot, inter, cid.split(":")[1])
    except Exception:  # noqa: BLE001
        _LOGGER.exception("Błąd obsługi przycisku %s", cid)


async def quiz_dnia(bot, gildie=None) -> None:
    """W sezonie świątecznym – codzienny quiz na kanale ❄️┃zabawy (jeśli istnieje); zapamiętuje, gdzie doszedł."""
    dzis = bot._dzis().isoformat()
    for g in (gildie if gildie is not None else bot.client.guilds):
        ch = nextcord.utils.get(g.text_channels, name=KANAL_ZABAW)
        if ch and ch.permissions_for(g.me).send_messages:
            e, v = nowy_quiz(bot)
            e.title = "🧠 Quiz dnia"
            try:
                await ch.send(embed=e, view=v)
            except nextcord.HTTPException:
                _LOGGER.debug("Nie mogę wysłać quizu na %s", ch)
                continue
            bot.dane.setdefault("quiz_serwery", {})[str(g.id)] = dzis
    await bot.zapisz()


# ---------------------------------------------------------------- komendy
def rejestruj(c: nextcord.Client, bot) -> None:
    from .serwer import _moze

    bot.quizy = {}
    bot.cooldown = {}
    tylko_serwer = [nextcord.InteractionContextType.guild]

    async def _na_interakcje(inter: nextcord.Interaction):
        await obsluz_przycisk(bot, inter)

    c.add_listener(_na_interakcje, "on_interaction")

    @c.slash_command(name="quiz", description="Świąteczne pytanie z odpowiedziami – zdobywaj punkty", contexts=tylko_serwer)
    async def quiz_cmd(inter: nextcord.Interaction):
        e, v = nowy_quiz(bot)
        await inter.response.send_message(embed=e, view=v)

    @c.slash_command(name="sniezka", description="Rzuć śnieżką w kogoś ❄️", contexts=tylko_serwer)
    async def sniezka_cmd(inter: nextcord.Interaction, osoba: nextcord.Member = nextcord.SlashOption(description="W kogo rzucasz?")):
        teraz = time.monotonic()
        ost = bot.cooldown.get(inter.user.id, 0)
        if teraz - ost < 20:
            await inter.response.send_message(f"🧤 Lepisz nową śnieżkę… jeszcze {int(20 - (teraz - ost)) + 1} s", ephemeral=True)
            return
        bot.cooldown[inter.user.id] = teraz
        a, b = inter.user.mention, osoba.mention
        if osoba.id == inter.user.id:
            await inter.response.send_message(f"🙃 {a} rzuca śnieżkę w górę… i dostaje nią w głowę. Bez punktów!")
            return
        if osoba.bot:
            await inter.response.send_message(f"🤖 {b} ma osłonę przeciwśnieżną. {a} – pudło!")
            return
        if random.random() < 0.6:
            suma = _dodaj_punkty(bot, inter.guild.id, inter.user.id, 1)
            await bot.zapisz()
            await inter.response.send_message(random.choice(SNIEZKI_TRAF).format(a=a, b=b) + f"\n*+1 pkt dla {inter.user.display_name} (razem {suma})*")
        else:
            await inter.response.send_message(random.choice(SNIEZKI_PUDLO).format(a=a, b=b))

    @c.slash_command(name="bombka", description="Powieś bombkę na wspólnej choince serwera 🎄", contexts=tylko_serwer)
    async def bombka_cmd(
        inter: nextcord.Interaction,
        ozdoba: str = nextcord.SlashOption(description="Jaka ozdoba?", required=False, choices={b: b for b in BOMBKI}),
        zyczenie: str = nextcord.SlashOption(description="Krótkie życzenie (opcjonalnie)", required=False, max_length=80),
    ):
        d = _g(bot, inter.guild.id)
        dzis = dt_util.now().date().isoformat()
        if any(b["u"] == inter.user.id and b.get("d") == dzis for b in d["choinka"]):
            await inter.response.send_message("Dziś już powiesiłeś/aś bombkę – wróć jutro 🎄 Zobacz choinkę: `/choinka`", ephemeral=True)
            return
        d["choinka"].append({"u": inter.user.id, "e": ozdoba or random.choice(BOMBKI), "t": (zyczenie or "").strip(), "d": dzis})
        d["choinka"] = d["choinka"][-300:]
        _dodaj_punkty(bot, inter.guild.id, inter.user.id, 1)
        await bot.zapisz()
        await inter.response.send_message(embed=embed_choinki(bot, inter.guild))

    @c.slash_command(name="choinka", description="Pokaż wspólną choinkę serwera", contexts=tylko_serwer)
    async def choinka_cmd(inter: nextcord.Interaction):
        await inter.response.send_message(embed=embed_choinki(bot, inter.guild))

    @c.slash_command(name="ranking", description="Ranking punktów: quiz, śnieżki, bombki", contexts=tylko_serwer)
    async def ranking_cmd(inter: nextcord.Interaction):
        p = _g(bot, inter.guild.id)["punkty"]
        top = sorted(p.items(), key=lambda kv: kv[1], reverse=True)[:10]
        medale = ["🥇", "🥈", "🥉"] + ["🎄"] * 7
        opis = "\n".join(f"{medale[i]} <@{uid}> – **{pkt}** pkt" for i, (uid, pkt) in enumerate(top)) or "Jeszcze nikt nie ma punktów. `/quiz`, `/sniezka`, `/bombka`!"
        e = nextcord.Embed(title="🏆 Świąteczny ranking", description=opis, color=ZIELONY)
        e.set_footer(text="Quiz: +3 / +1 · Trafiona śnieżka: +1 · Bombka: +1")
        await inter.response.send_message(embed=e)

    @c.slash_command(name="ranking_reset", description="Wyzeruj ranking (domownicy/admin)", contexts=tylko_serwer)
    async def ranking_reset_cmd(inter: nextcord.Interaction, potwierdzam: bool = nextcord.SlashOption(description="Na pewno?")):
        if not _moze(bot, inter) or not potwierdzam:
            await inter.response.send_message("⛔ Tylko domownicy albo admin – i trzeba potwierdzić.", ephemeral=True)
            return
        _g(bot, inter.guild.id)["punkty"] = {}
        await bot.zapisz()
        await inter.response.send_message("🧹 Ranking wyzerowany. Gramy od nowa!")

    # --- Mikołajki
    @c.slash_command(name="mikolajki", description="Losowanie prezentów (Secret Santa)", contexts=tylko_serwer)
    async def mikolajki(inter: nextcord.Interaction):
        pass

    @mikolajki.subcommand(name="start", description="Ogłoś zapisy na Mikołajki")
    async def mik_start(
        inter: nextcord.Interaction,
        budzet: str = nextcord.SlashOption(description="np. do 50 zł", required=False, max_length=40),
        termin: str = nextcord.SlashOption(description="np. 24.12 przy choince", required=False, max_length=60),
    ):
        d = _g(bot, inter.guild.id)
        if d.get("mikolajki") and not d["mikolajki"].get("pary") and not _moze(bot, inter) and d["mikolajki"].get("org") != inter.user.id:
            await inter.response.send_message("Zapisy już trwają – kliknij 🎁 pod ogłoszeniem.", ephemeral=True)
            return
        d["mikolajki"] = {"org": inter.user.id, "org_nazwa": inter.user.display_name, "budzet": budzet, "termin": termin, "uczestnicy": [inter.user.id], "pary": {}}
        await bot.zapisz()
        await inter.response.send_message(embed=embed_mikolajek(inter.guild, d["mikolajki"]), view=widok_mikolajek())
        msg = await inter.original_message()
        d["mikolajki"]["msg"], d["mikolajki"]["kanal"] = msg.id, msg.channel.id
        await bot.zapisz()

    @mikolajki.subcommand(name="losuj", description="Zamknij zapisy i wylosuj pary (organizator/admin)")
    async def mik_losuj(inter: nextcord.Interaction):
        d = _g(bot, inter.guild.id)
        m = d.get("mikolajki")
        if not m:
            await inter.response.send_message("Najpierw `/mikolajki start`.", ephemeral=True)
            return
        if m.get("org") != inter.user.id and not _moze(bot, inter):
            await inter.response.send_message("⛔ Losuje organizator albo admin.", ephemeral=True)
            return
        if m.get("pary"):
            await inter.response.send_message("Losowanie już było. Nowe: `/mikolajki start`.", ephemeral=True)
            return
        if len(m["uczestnicy"]) < 3:
            await inter.response.send_message("Potrzeba co najmniej 3 osób, żeby była niespodzianka 🎁", ephemeral=True)
            return
        await inter.response.defer(ephemeral=True)
        m["pary"] = wylosuj_pary(m["uczestnicy"])
        await bot.zapisz()
        nieudane = []
        for dajacy, biorca in m["pary"].items():
            try:
                u = inter.guild.get_member(int(dajacy)) or await bot.client.fetch_user(int(dajacy))
                b = inter.guild.get_member(biorca) or await bot.client.fetch_user(biorca)
                e = nextcord.Embed(title="🎅 Jesteś Mikołajem!", color=CZERWONY, description=f"Na serwerze **{inter.guild.name}** kupujesz prezent dla: **{b.display_name}** 🎁\n\nNikomu nie mów! 🤫")
                if d["zyczenia"].get(str(biorca)):
                    e.add_field(name="📝 Lista życzeń", value=d["zyczenia"][str(biorca)][:1024], inline=False)
                if m.get("budzet"):
                    e.add_field(name="💰 Budżet", value=m["budzet"])
                if m.get("termin"):
                    e.add_field(name="📅 Wręczenie", value=m["termin"])
                await u.send(embed=e)
            except (nextcord.HTTPException, AttributeError):
                nieudane.append(f"<@{dajacy}>")
        try:
            ch = bot.client.get_channel(m.get("kanal")) or await bot.client.fetch_channel(m["kanal"])
            msg = await ch.fetch_message(m["msg"])
            await msg.edit(embed=embed_mikolajek(inter.guild, m), view=widok_mikolajek(zamkniete=True))
            await ch.send(f"🎁 **Wylosowane!** {len(m['pary'])} Mikołajów dostało prywatne wiadomości. Kto nie dostał – `/mikolajki moj`.")
        except (nextcord.HTTPException, KeyError, TypeError):
            pass
        txt = f"✅ Wylosowano {len(m['pary'])} par."
        if nieudane:
            txt += "\n⚠️ Nie mogłem wysłać prywatnej wiadomości do: " + ", ".join(nieudane) + " – niech wpiszą `/mikolajki moj`."
        await inter.followup.send(txt, ephemeral=True)

    @mikolajki.subcommand(name="moj", description="Komu kupujesz prezent? (widzisz tylko Ty)")
    async def mik_moj(inter: nextcord.Interaction):
        d = _g(bot, inter.guild.id)
        m = d.get("mikolajki") or {}
        biorca = (m.get("pary") or {}).get(str(inter.user.id))
        if not biorca:
            await inter.response.send_message("Nie masz jeszcze wylosowanej osoby 🎅", ephemeral=True)
            return
        txt = f"🎁 Kupujesz prezent dla <@{biorca}>."
        if d["zyczenia"].get(str(biorca)):
            txt += f"\n📝 Lista życzeń: {d['zyczenia'][str(biorca)]}"
        await inter.response.send_message(txt, ephemeral=True)

    @mikolajki.subcommand(name="zyczenia", description="Napisz, co chciałbyś/chciałabyś dostać")
    async def mik_zyczenia(inter: nextcord.Interaction, tekst: str = nextcord.SlashOption(description="np. skarpetki w renifery, książka fantasy", max_length=300)):
        _g(bot, inter.guild.id)["zyczenia"][str(inter.user.id)] = tekst.strip()
        await bot.zapisz()
        await inter.response.send_message("📝 Zapisane! Twój Mikołaj to zobaczy.", ephemeral=True)
