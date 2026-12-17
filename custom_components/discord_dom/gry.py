"""Gry na serwerze: /wisielec, /kolko (kółko i krzyżyk – z kimś albo z Grażyną), /slowko (słówko dnia jak Wordle), /gry ranking.

Wygrane dają monety 🪙 (ekonomia.py) i punkty w rankingu gier (serwer["gry"]["wyniki"][uid] = {"wis", "kk", "sl"}).
Wisielec: zgadujesz, pisząc na kanale pojedynczą literę albo całe hasło. Słówko: `/slowko zgadnij` – podpowiedzi widzisz tylko Ty.
"""
from __future__ import annotations

import asyncio
import hashlib
import logging
import random
import re
import time

import nextcord

from homeassistant.util import dt as dt_util

from . import ekonomia as EK

_LOGGER = logging.getLogger(__name__)
KOLOR = 0x8B5CF6
SERWER = [nextcord.InteractionContextType.guild]
NAGRODA = {"wis": 40, "kk": 25, "kk_bot": 15}

HASLA = {
    "Święta": ["choinka", "bombka", "prezent", "kolęda", "opłatek", "pierniki", "sanki", "bałwan", "śnieżynka", "mikołaj", "renifer",
               "wigilia", "barszcz", "uszka", "makowiec", "jemioła", "łańcuch", "gwiazdka", "sylwester", "fajerwerki", "karp", "pasterka"],
    "Dom i technika": ["termostat", "czujnik", "żarówka", "przekaźnik", "router", "automatyzacja", "odkurzacz", "lodówka", "pralka",
                       "zmywarka", "głośnik", "kamera", "gniazdko", "zasilacz", "akumulator", "klawiatura", "monitor", "drukarka", "serwer"],
    "Gry i internet": ["discord", "streamer", "minecraft", "emotka", "subskrypcja", "konsola", "ranking", "poziom",
                       "nagroda", "turniej", "drużyna", "awatar", "moderator", "klawiatura"],
    "Różne": ["parasol", "księżyc", "planeta", "orbita", "kometa", "pszczoła", "żyrafa", "wiewiórka", "hulajnoga", "rower",
              "czekolada", "pomarańcza", "truskawka", "naleśnik", "pierogi", "kanapka", "herbata", "kawiarnia", "biblioteka", "zegarek"],
}
# słówko dnia – 5 liter
SLOWKA = """anioł barwa bajka blask burza chleb cisza córka droga dzwon fotel gwizd hotel kabel kamyk karta klucz kolor koszt kotek
krowa kubek lampa lasek mapka miska morze motyl nocka obraz orzeł pałac panel piłka pióro pizza plaża pokój ptaki rower rybka sanki
serce sklep szafa szron śnieg tęcza torba trawa wafel wózek zamek zegar zimno żabka życie drzwi babka balon bułka dynia farba grzyb
kasza ogród osioł jeleń kajak kanał koral lotos pasek pirat robot rondo wieża zebra hamak góral burak kozak kreda ławka marka masło
mleko owies palma pasta perła pieśń pomoc radio rzeka sauna skarb szkło wanna wazon wiatr wydma złoto""".split()
SLOWKA = sorted({w for w in SLOWKA if len(w) == 5 and w.isalpha()})
LITERY = set("aąbcćdeęfghijklłmnńoóprsśtuwyzźżqvx")


def wyniki(bot, gid: int) -> dict:
    return bot.serwer(gid).setdefault("gry", {}).setdefault("wyniki", {})


def punkt(bot, gid: int, uid: int, gra: str, monety: int) -> int:
    w = wyniki(bot, gid).setdefault(str(uid), {})
    w[gra] = w.get(gra, 0) + 1
    return EK.dodaj(bot, gid, uid, monety)


# ---------------------------------------------------------------- wisielec
WISIELEC: dict[int, dict] = {}  # kanał → gra
RYSUNEK = ["", "  ┃\n  ┃\n  ┃\n━━┻━━", " ┏━━━┓\n ┃\n ┃\n ┃\n━┻━━", " ┏━━━┓\n ┃   😮\n ┃\n ┃\n━┻━━",
           " ┏━━━┓\n ┃   😮\n ┃   ┃\n ┃\n━┻━━", " ┏━━━┓\n ┃   😮\n ┃  ╱┃╲\n ┃\n━┻━━", " ┏━━━┓\n ┃   😵\n ┃  ╱┃╲\n ┃  ╱ ╲\n━┻━━"]
ZYCIA = 6


def _wis_embed(g: dict, koniec: str = "") -> nextcord.Embed:
    haslo = " ".join(ch.upper() if ch in g["trafione"] or not ch.isalpha() else "＿" for ch in g["haslo"])
    bledy = len(g["pudla"])
    e = nextcord.Embed(title=f"🪢 Wisielec · {g['kat']}", color=0xE74C3C if koniec == "przegrana" else (0x2ECC71 if koniec else KOLOR),
                       description=f"```\n{RYSUNEK[bledy]}\n```\n# {haslo}")
    e.add_field(name="Pudła", value=" ".join(sorted(x.upper() for x in g["pudla"])) or "–")
    e.add_field(name="Życia", value="❤️" * (ZYCIA - bledy) + "🖤" * bledy)
    e.set_footer(text="Pisz na kanale jedną literę albo całe hasło" if not koniec else "Nowa gra: /wisielec")
    return e


async def _wis_ruch(bot, msg: nextcord.Message) -> bool:
    g = WISIELEC.get(msg.channel.id)
    if not g:
        return False
    t = msg.content.strip().lower()
    if not t or " " in t and t != g["haslo"]:
        return False
    if time.time() - g["start"] > 1800:
        WISIELEC.pop(msg.channel.id, None)
        return False
    wygrana = False
    if len(t) == 1 and t in LITERY:
        if t in g["trafione"] or t in g["pudla"]:
            await msg.add_reaction("🔁")
            return True
        if t in g["haslo"]:
            g["trafione"].add(t)
            await msg.add_reaction("✅")
            wygrana = all(ch in g["trafione"] or not ch.isalpha() for ch in g["haslo"])
        else:
            g["pudla"].add(t)
            await msg.add_reaction("❌")
    elif len(t) == len(g["haslo"]) and t.replace(" ", "").isalpha():
        if t == g["haslo"]:
            g["trafione"] |= set(g["haslo"])
            wygrana = True
        else:
            g["pudla"].add(t[:12])
            await msg.add_reaction("❌")
    else:
        return False
    koniec = "wygrana" if wygrana else ("przegrana" if len(g["pudla"]) >= ZYCIA else "")
    try:
        await g["msg"].edit(embed=_wis_embed(g, koniec))
    except nextcord.HTTPException:
        pass
    if koniec:
        WISIELEC.pop(msg.channel.id, None)
        if wygrana:
            stan = punkt(bot, msg.guild.id, msg.author.id, "wis", NAGRODA["wis"])
            await msg.reply(f"🎉 Brawo {msg.author.mention}! Hasło: **{g['haslo'].upper()}** · +{NAGRODA['wis']} {EK.M} (masz {stan})",
                            allowed_mentions=nextcord.AllowedMentions.none())
        else:
            await msg.channel.send(f"💀 Koniec żyć! Hasło to **{g['haslo'].upper()}**. Spróbujcie jeszcze raz: `/wisielec`")
    return True


# ---------------------------------------------------------------- kółko i krzyżyk
LINIE = [(0, 1, 2), (3, 4, 5), (6, 7, 8), (0, 3, 6), (1, 4, 7), (2, 5, 8), (0, 4, 8), (2, 4, 6)]


def _kto_wygral(p: list) -> str | None:
    for a, b, c in LINIE:
        if p[a] and p[a] == p[b] == p[c]:
            return p[a]
    return "remis" if all(p) else None


def _minimax(p: list, ja: str, ty: str, tura: str) -> tuple[int, int | None]:
    w = _kto_wygral(p)
    if w == ja:
        return 1, None
    if w == ty:
        return -1, None
    if w == "remis":
        return 0, None
    najl = (-2, None) if tura == ja else (2, None)
    for i in range(9):
        if p[i]:
            continue
        p[i] = tura
        wynik, _ = _minimax(p, ja, ty, ty if tura == ja else ja)
        p[i] = ""
        if (tura == ja and wynik > najl[0]) or (tura != ja and wynik < najl[0]):
            najl = (wynik, i)
    return najl


class Kolko(nextcord.ui.View):
    def __init__(self, bot, gracz_x: nextcord.Member, gracz_o: nextcord.Member):
        super().__init__(timeout=600, auto_defer=False)
        self.bot, self.x, self.o = bot, gracz_x, gracz_o
        self.p = [""] * 9
        self.tura = "X"
        self.z_botem = gracz_o.id == bot.client.user.id
        for i in range(9):
            b = nextcord.ui.Button(label="​", style=nextcord.ButtonStyle.secondary, row=i // 3, custom_id=f"kk_{i}_{random.random()}")
            b.callback = self._klik(i)
            self.add_item(b)

    def tekst(self, koniec: str | None = None) -> str:
        if koniec == "remis":
            return f"🤝 Remis! {self.x.mention} ❌ vs {self.o.mention} ⭕"
        if koniec:
            zw = self.x if koniec == "X" else self.o
            return f"🏆 Wygrywa {zw.mention} {'❌' if koniec == 'X' else '⭕'}!"
        kto = self.x if self.tura == "X" else self.o
        return f"❌ {self.x.mention} vs ⭕ {self.o.mention}\nRuch: {kto.mention} {'❌' if self.tura == 'X' else '⭕'}"

    def _odswiez(self, koniec: bool = False) -> None:
        for i, b in enumerate(self.children):
            v = self.p[i]
            b.label = "❌" if v == "X" else ("⭕" if v == "O" else "​")
            b.style = nextcord.ButtonStyle.danger if v == "X" else (nextcord.ButtonStyle.primary if v == "O" else nextcord.ButtonStyle.secondary)
            b.disabled = koniec or bool(v)

    def _klik(self, i: int):
        async def cb(inter: nextcord.Interaction):
            gracz = self.x if self.tura == "X" else self.o
            if inter.user.id != gracz.id:
                return await inter.response.send_message("⏳ To nie Twój ruch (albo nie grasz w tę partię).", ephemeral=True)
            if self.p[i]:
                return await inter.response.defer()
            self.p[i] = self.tura
            w = _kto_wygral(self.p)
            if not w:
                self.tura = "O" if self.tura == "X" else "X"
                if self.z_botem and self.tura == "O":
                    # Grażyna gra dobrze, ale czasem (25%) się „zagapi”
                    wolne = [k for k in range(9) if not self.p[k]]
                    ruch = random.choice(wolne) if random.random() < 0.25 else _minimax(self.p, "O", "X", "O")[1]
                    self.p[ruch if ruch is not None else wolne[0]] = "O"
                    w = _kto_wygral(self.p)
                    self.tura = "X"
            self._odswiez(bool(w))
            await inter.response.edit_message(content=self.tekst(w), view=self)
            if w:
                self.stop()
                if w in ("X", "O"):
                    zw = self.x if w == "X" else self.o
                    if not zw.bot:
                        ile = NAGRODA["kk_bot"] if self.z_botem else NAGRODA["kk"]
                        punkt(self.bot, inter.guild.id, zw.id, "kk", ile)
                        await inter.followup.send(f"+{ile} {EK.M} dla {zw.mention}", allowed_mentions=nextcord.AllowedMentions.none())
        return cb


# ---------------------------------------------------------------- słówko dnia
def slowko_dnia(gid: int) -> str:
    d = dt_util.now().date().isoformat()
    return SLOWKA[int(hashlib.sha256(f"{gid}{d}".encode()).hexdigest(), 16) % len(SLOWKA)]


def ocen(proba: str, cel: str) -> str:
    wynik = ["⬛"] * 5
    reszta = list(cel)
    for i in range(5):
        if proba[i] == cel[i]:
            wynik[i] = "🟩"
            reszta[i] = None
    for i in range(5):
        if wynik[i] == "⬛" and proba[i] in reszta:
            wynik[i] = "🟨"
            reszta[reszta.index(proba[i])] = None
    return "".join(wynik)


def rejestruj(c: nextcord.Client, bot) -> None:
    async def _msg(msg: nextcord.Message) -> None:
        if msg.guild and not msg.author.bot and msg.channel.id in WISIELEC:
            try:
                await _wis_ruch(bot, msg)
            except nextcord.HTTPException:
                _LOGGER.debug("Wisielec", exc_info=True)

    c.add_listener(_msg, "on_message")

    @c.slash_command(name="wisielec", description="Wisielec na kanale – zgadujcie razem, pisząc litery 🪢", contexts=SERWER)
    async def wisielec(inter: nextcord.Interaction,
                       kategoria: str = nextcord.SlashOption(description="Kategoria haseł", required=False, default=None,
                                                             choices=list(HASLA.keys()))):
        if inter.channel.id in WISIELEC and time.time() - WISIELEC[inter.channel.id]["start"] < 1800:
            return await inter.response.send_message("🪢 Na tym kanale już trwa gra – zgadujcie!", ephemeral=True)
        kat = kategoria or random.choice(list(HASLA.keys()))
        g = {"haslo": random.choice(HASLA[kat]), "kat": kat, "trafione": set(), "pudla": set(), "start": time.time()}
        await inter.response.send_message(embed=_wis_embed(g))
        g["msg"] = await inter.original_message()
        WISIELEC[inter.channel.id] = g

    @c.slash_command(name="kolko", description="Kółko i krzyżyk – z kimś albo z Grażyną ❌⭕", contexts=SERWER)
    async def kolko(inter: nextcord.Interaction,
                    kto: nextcord.Member = nextcord.SlashOption(name="przeciwnik", description="Z kim grasz (puste = z Grażyną)", required=False, default=None)):
        przeciwnik = kto or inter.guild.me
        if przeciwnik.id == inter.user.id or (przeciwnik.bot and przeciwnik.id != c.user.id):
            return await inter.response.send_message("🙃 Wybierz kogoś innego (albo zagraj ze mną).", ephemeral=True)
        v = Kolko(bot, inter.user, przeciwnik)
        await inter.response.send_message(v.tekst(), view=v, allowed_mentions=nextcord.AllowedMentions(users=[przeciwnik] if not przeciwnik.bot else []))

    @c.slash_command(name="slowko", description="Słówko dnia – zgadnij 5-literowe słowo w 6 próbach 🟩🟨", contexts=SERWER)
    async def slowko(inter: nextcord.Interaction):
        pass

    @slowko.subcommand(name="zgadnij", description="Twoja próba (5 liter)")
    async def sl_zgadnij(inter: nextcord.Interaction, slowo: str = nextcord.SlashOption(name="slowo", description="5 liter", min_length=5, max_length=5)):
        s = slowo.strip().lower()
        if len(s) != 5 or not all(ch in LITERY for ch in s):
            return await inter.response.send_message("✏️ Dokładnie 5 liter (polskie znaki mile widziane).", ephemeral=True)
        dzis = dt_util.now().date().isoformat()
        stan = bot.serwer(inter.guild.id).setdefault("gry", {}).setdefault("slowko", {})
        if stan.get("dzien") != dzis:
            stan.clear()
            stan["dzien"] = dzis
        moje = stan.setdefault(str(inter.user.id), {"proby": [], "koniec": False})
        if moje["koniec"]:
            return await inter.response.send_message("✅ Dzisiejsze słówko już rozwiązane (albo próby się skończyły) – nowe jutro!", ephemeral=True)
        cel = slowko_dnia(inter.guild.id)
        moje["proby"].append(s)
        plansza = "\n".join(f"{ocen(p, cel)}  `{p.upper()}`" for p in moje["proby"])
        trafione = s == cel
        if trafione or len(moje["proby"]) >= 6:
            moje["koniec"] = True
        bot.store.async_delay_save(lambda: bot.dane, 15)
        if trafione:
            n = len(moje["proby"])
            ile = max(20, 110 - 15 * n)
            punkt(bot, inter.guild.id, inter.user.id, "sl", ile)
            await inter.response.send_message(f"{plansza}\n🎉 Zgadłeś/aś w {n}/6! +{ile} {EK.M}", ephemeral=True)
            kratki = "\n".join(ocen(p, cel) for p in moje["proby"])
            await inter.followup.send(f"🟩 **{inter.user.display_name}** rozwiązał(a) słówko dnia w **{n}/6**!\n{kratki}",
                                      allowed_mentions=nextcord.AllowedMentions.none())
        elif moje["koniec"]:
            await inter.response.send_message(f"{plansza}\n💀 Koniec prób – dzisiejsze słowo to **{cel.upper()}**. Jutro nowe!", ephemeral=True)
        else:
            await inter.response.send_message(f"{plansza}\nZostało prób: **{6 - len(moje['proby'])}** · 🟩 dobre miejsce · 🟨 jest, ale gdzie indziej", ephemeral=True)

    @slowko.subcommand(name="zasady", description="Jak grać w słówko dnia")
    async def sl_zasady(inter: nextcord.Interaction):
        await inter.response.send_message(
            "🟩🟨 **Słówko dnia** – codziennie nowe 5-literowe słowo (to samo dla całego serwera).\n"
            "Wpisz `/slowko zgadnij` i dowolne 5 liter. 🟩 = dobra litera w dobrym miejscu, 🟨 = jest w słowie, ale gdzie indziej, ⬛ = nie ma.\n"
            f"Masz 6 prób; im szybciej zgadniesz, tym więcej {EK.M}. Podpowiedzi widzisz tylko Ty.", ephemeral=True)

    @c.slash_command(name="gry", description="Gry na serwerze", contexts=SERWER)
    async def gry(inter: nextcord.Interaction):
        pass

    @gry.subcommand(name="ranking", description="Kto wygrywa najwięcej gier")
    async def gry_ranking(inter: nextcord.Interaction):
        w = wyniki(bot, inter.guild.id)
        lista = []
        for uid, x in w.items():
            m = inter.guild.get_member(int(uid))
            if m:
                lista.append((sum(x.values()), m.display_name, x))
        lista.sort(key=lambda t: -t[0])
        if not lista:
            return await inter.response.send_message("🎮 Nikt jeszcze nic nie wygrał – `/wisielec`, `/kolko`, `/slowko zgadnij`!", ephemeral=True)
        med = ["🥇", "🥈", "🥉"]
        opis = "\n".join(f"{med[i] if i < 3 else f'`{i + 1}.`'} **{n}** – {s} wygr. (🪢 {x.get('wis', 0)} · ❌⭕ {x.get('kk', 0)} · 🟩 {x.get('sl', 0)})"
                         for i, (s, n, x) in enumerate(lista[:10]))
        await inter.response.send_message(embed=nextcord.Embed(title=f"🎮 Ranking gier – {inter.guild.name}", description=opis, color=KOLOR))
