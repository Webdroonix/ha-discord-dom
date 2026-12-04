"""Bot pilnuje regulaminu – każda reakcja cytuje złamany punkt (tekst brany z aktualnego regulaminu serwera).

Pkt 1 (szacunek): wiadomości z obraźliwymi słowami → Claude ocenia z kontekstem (przekleństwo-wykrzyknik ≠ obrażanie);
      przekleństwa same w sobie są dozwolone; bez AI reagujemy tylko na twarde wyzwiska/groźby.
Pkt 2 (podszywanie): nick udający administrację / bota / kogoś z administracji → bot zmienia nick i pisze PV.
Pkt 3 (cudze dane): numery telefonów, PESEL, adresy, e-maile, konta bankowe → usunięcie + przypomnienie.
Pkt 4 (spam): CAPSLOCK i ściana emotek → usunięcie; flood/pingi łapie ochrona.py.
Pkt 8 (scam): „darmowe nitro”, fałszywe linki Steam/Discord, pliki .exe/.scr/.bat… → usunięcie + 24 h wyciszenia.
Pkt 9 (kary): ostrzeżenie → przy kolejnych wyciszenie 10 min / 1 h / 24 h → wyrzucenie (od N ostrzeżeń w 30 dni).
(Pkt 6 – zaproszenia i pkt 7 – linki 18+ obsługuje straznik.py.)
"""
from __future__ import annotations

from datetime import timedelta
import json
import logging
import re
import time
import unicodedata

import nextcord

from homeassistant.util import dt as dt_util

from . import logi as LG

_LOGGER = logging.getLogger(__name__)
DOMYSLNE = {"wl": True, "ai": True, "dane": True, "caps": True, "scam": True, "nick": True, "kick_po": 7}

PRZEKLENSTWA = r"(kurw|chuj|huj|pierdol|jeb|pizd|ciul|kutas|g[oó]wn|zjeb|cip)"
# same przekleństwa (bez względu na to, jak wulgarne) NIE są łamaniem regulaminu – tylko wyzwiska do kogoś, rasizm i groźby
OBRAZLIWE = re.compile(
    r"(\bty\s+(\w+\s+)?\w*" + PRZEKLENSTWA + r"|\b(jeste[sś]|jeste[sś]cie|ale\s+z\s+ciebie)\s+(\w+\s+)?\w*" + PRZEKLENSTWA + r"|"
    r"debil|idiot|kretyn|cwel|peda[łl]|ciot[aoy]|szmat|dziwk|\bsuk[aio]\b|upo[sś]ledz|\bdown\b|mongo[łl]|czarnuch|\bmurzyn|cygan|"
    r"zdechn|zabij|nienawidz|retard|nigg|\bfag|\bkys\b|kill yourself|powie[sś] si[eę]|\bbrzydal|\bgrubas|\bpajac|\bdzban|\bdebi)", re.I)
TWARDE = re.compile(r"(czarnuch|nigg|\bcwel|\bkys\b|kill yourself|zabij si[eę]|powie[sś] si[eę]|zdechnij|\bpeda[łl]y?\b)", re.I)
SCAM = re.compile(
    r"(free\s*nitro|darmow\w*\s+nitro|nitro\s+(za\s+darmo|gift|giveaway)|steam\s*gift|airdrop|crypto\s+giveaway|"
    r"https?://(?!(?:www\.)?(?:discord\.(?:com|gg)|discordapp\.com|steamcommunity\.com|store\.steampowered\.com)\b)"
    r"[^\s/]*(disc[o0]r[dcl]|d1scord|dlscord|discrod|steamcom|stearn|steamcommunlty|nitro-?gift)[^\s/]*)", re.I)
ZLE_PLIKI = (".exe", ".scr", ".bat", ".cmd", ".msi", ".vbs", ".js", ".jar", ".apk", ".ps1", ".lnk", ".com", ".pif", ".hta")
TELEFON = re.compile(r"(?<![\d/=#.:-])(?:\+?48[ -]?)?[5-8]\d{2}[ -]?\d{3}[ -]?\d{3}(?![\d/])")
PESEL = re.compile(r"(?<!\d)\d{11}(?!\d)")
KONTO = re.compile(r"(?<!\d)(?:PL)?\d{2}(?:[ ]?\d{4}){6}(?!\d)")
EMAIL = re.compile(r"\b[\w.+-]+@[\w-]+\.[\w.]{2,}\b")
ADRES = re.compile(r"\b(?:ul\.?|ulica|os\.|osiedle|al\.|aleja)\s+[A-ZŁŚŻŹĆÓ][\wąęółśżźćń.-]+(?:\s+[A-ZŁŚŻŹĆÓ][\wąęółśżźćń-]+)?\s+\d+[a-zA-Z]?(?:\s*/\s*\d+)?", re.U)
LINK = re.compile(r"https?://\S+|<[@#&!:]\S+?>|\b\d{17,20}\b")
EMOJI = re.compile(r"<a?:\w+:\d+>|[\U0001F000-\U0001FAFF☀-➿]")
UDAJE = re.compile(r"\b(admin|administrac|moderat|\bmod\b|w[lł]a[sś]ciciel|owner|gra[zż]yna|discord\s*team)", re.I)
AI_LIMIT: dict[int, list[float]] = {}
CAPS: dict[tuple[int, int], list[float]] = {}


def ust(bot, gid: int) -> dict:
    return {**DOMYSLNE, **(bot.serwer(gid).get("zasady") or {})}


def punkty(bot, gid: int) -> dict[int, str]:
    from . import weryfikacja as WF

    return {int(n): re.sub(r"[*_`]", "", t).strip() for n, t in re.findall(r"\*\*(\d+)\.\*\*\s*(.+)", WF.regulamin(bot, gid))}


def _pkt(bot, gid: int, slowo: str, domyslny: int) -> tuple[int, str]:
    """Numer i treść punktu – szukamy słowa w aktualnym regulaminie (np. „spam”), żeby numery się zgadzały po edycji."""
    p = punkty(bot, gid)
    for n, t in p.items():
        if slowo in t.lower():
            return n, t
    return domyslny, p.get(domyslny, "")


def _zwolniony(bot, m) -> bool:
    p = getattr(m, "guild_permissions", None)
    return getattr(m, "bot", False) or bot.wolno(m.id) or bool(p and (p.administrator or p.manage_guild or p.manage_messages))


def _norm(t: str) -> str:
    t = unicodedata.normalize("NFKD", t or "").encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^a-z0-9]", "", t.translate(str.maketrans("013457@$", "oleastas")))


async def _usun(msg: nextcord.Message) -> None:
    try:
        await msg.delete()
    except nextcord.HTTPException:
        pass


async def _wycisz(m: nextcord.Member, czas: timedelta, powod: str) -> bool:
    try:
        await m.edit(timeout=dt_util.utcnow() + czas, reason=powod)
        return True
    except nextcord.HTTPException:
        return False


async def kara(bot, g: nextcord.Guild, m: nextcord.Member, nr: int, tekst_pkt: str, powod: str, waga: int = 1,
               kanal: nextcord.abc.Messageable | None = None, tresc: str = "") -> str:
    """Ostrzeżenie z cytatem punktu + stopniowanie kar. Zwraca opis kary."""
    from . import straznik as SZ

    u = ust(bot, g.id)
    w = await SZ.warn(bot, g, m, f"📜 Pkt {nr} regulaminu: {tekst_pkt[:150]} – {powod}", "Grażyna_Bot (regulamin)")
    n = w["ile"]
    opis = f"⚠️ ostrzeżenie ({n} w 30 dni)"
    if int(u["kick_po"] or 0) and n >= int(u["kick_po"]):
        try:
            await m.kick(reason=f"Regulamin: {n} ostrzeżeń w 30 dni")
            opis += " → 👢 wyrzucenie"
        except nextcord.HTTPException:
            opis += " → (nie mogę wyrzucić)"
    else:
        czas = timedelta(hours=24) if waga >= 3 or n >= 5 else timedelta(hours=1) if n == 4 else timedelta(minutes=10) if n == 2 else None
        if czas and (waga >= 3 or not w.get("kara")) and await _wycisz(m, czas, f"Regulamin pkt {nr}"):
            opis += f" → 🔇 wyciszenie {'24 h' if czas.days else '1 h' if czas.seconds == 3600 else '10 min'}"
        elif w.get("kara"):
            opis += f" → {w['kara']}"
    if kanal:
        e = nextcord.Embed(color=0xE67E22, description=f"📜 {m.mention}, to łamie **punkt {nr} regulaminu**:\n> {tekst_pkt[:200]}\n\n{opis}")
        try:
            await kanal.send(embed=e, delete_after=25)
        except nextcord.HTTPException:
            pass
    await LG.zapisz(bot, g, "regulamin", m, f"pkt {nr}: {powod} → {opis}", getattr(kanal, "name", "") or "", przed=tresc[:500])
    return opis


async def _ocen_ai(bot, g: nextcord.Guild, msg: nextcord.Message) -> dict | None:
    from . import ai

    teraz = time.time()
    lim = [t for t in AI_LIMIT.get(g.id, []) if teraz - t < 3600]
    if len(lim) >= 60:
        return None
    AI_LIMIT[g.id] = lim + [teraz]
    kontekst = []
    try:
        async for w in msg.channel.history(limit=5, before=msg):
            kontekst.insert(0, f"{w.author.display_name}: {w.clean_content[:200]}")
    except nextcord.HTTPException:
        pass
    reg = "\n".join(f"{n}. {t}" for n, t in punkty(bot, g.id).items())
    system = ("Jesteś uczciwym moderatorem polskiego serwera Discord. Oceniasz, czy OSTATNIA wiadomość łamie regulamin:\n" + reg +
              "\n\nZasady oceny: PRZEKLEŃSTWA SAME W SOBIE NIGDY nie łamią regulaminu – nawet bardzo wulgarne („kurwa, ale gra”, „ja pierdolę, znowu lag”, „zajebiste”, „chuj z tym”). "
              "Przyjacielskie docinki ze śmiechem z kontekstu NIE łamią. Łamie: obrażanie konkretnej osoby, wyzwiska, rasizm, homofobia, groźby, "
              "nękanie, życzenie komuś śmierci. Waga: 1 = lekkie, 2 = wyraźne obrażanie, 3 = rasizm/groźby/namawianie do samobójstwa. "
              'Odpowiedz WYŁĄCZNIE JSON: {"lamie": true|false, "punkt": nr, "powod": "krótko po polsku", "waga": 1|2|3}')
    pyt = ("Kontekst:\n" + "\n".join(kontekst) + f"\n\nOSTATNIA wiadomość – {msg.author.display_name}: {msg.clean_content[:800]}")
    try:
        odp = await ai.czat(bot.hass, [], pyt, system, 200)
    except ai.BladAI:
        return None
    m = re.search(r"\{.*\}", odp, re.S)
    try:
        return json.loads(m.group(0)) if m else None
    except ValueError:
        return None


async def sprawdz_nick(bot, m: nextcord.Member) -> None:
    g = m.guild
    if _zwolniony(bot, m) or not ust(bot, g.id)["nick"] or m.id == g.owner_id:
        return
    nick = m.display_name
    n = _norm(nick)
    podobny = None
    if len(n) >= 4:
        for a in g.members:
            if a.id != m.id and not a.bot and _zwolniony(bot, a) and _norm(a.display_name) == n:
                podobny = a.display_name
                break
    if not podobny and not UDAJE.search(nick) and not UDAJE.search(_norm(nick)):
        return
    if not g.me.guild_permissions.manage_nicknames or m.top_role >= g.me.top_role:
        return
    nr, t = _pkt(bot, g.id, "podszywaj", 2)
    nowy = (m.name if not UDAJE.search(m.name) else "Zmień nick")[:32]
    try:
        await m.edit(nick=nowy, reason=f"Regulamin pkt {nr}: podszywanie")
    except nextcord.HTTPException:
        return
    try:
        await m.send(f"📜 Na **{g.name}** zmieniłam Ci nick z „{nick}” na „{nowy}” – **punkt {nr} regulaminu**: {t}\n"
                     "Wybierz nick, który nie udaje administracji ani innych osób 🙂")
    except nextcord.HTTPException:
        pass
    await LG.zapisz(bot, g, "regulamin", m, f"pkt {nr}: nick „{nick}” " + (f"udawał „{podobny}”" if podobny else "udawał administrację") + f" → zmieniony na „{nowy}”")


def rejestruj(c: nextcord.Client, bot) -> None:
    async def _wiadomosc(msg: nextcord.Message) -> None:
        g, m = msg.guild, msg.author
        if not g or m.bot or not isinstance(m, nextcord.Member) or msg.type != nextcord.MessageType.default:
            return
        u = ust(bot, g.id)
        if not u["wl"] or _zwolniony(bot, m):
            return
        tekst = msg.content or ""
        bez_linkow = LINK.sub(" ", tekst)
        # pkt 8 – scam / niebezpieczne pliki
        if u["scam"]:
            plik = next((a.filename for a in msg.attachments if a.filename.lower().endswith(ZLE_PLIKI)), None)
            if SCAM.search(tekst) or plik:
                await _usun(msg)
                nr, t = _pkt(bot, g.id, "scam", 8)
                await _wycisz(m, timedelta(hours=24), f"Regulamin pkt {nr}: scam")
                try:
                    await m.send(f"🛑 Usunęłam Twoją wiadomość na **{g.name}** ({'plik ' + plik if plik else 'wygląda na scam'}) i wyciszyłam na 24 h – "
                                 f"**punkt {nr}**: {t}\nJeśli to nie Ty – ktoś mógł przejąć Twoje konto: zmień hasło i włącz 2FA w Discordzie.")
                except nextcord.HTTPException:
                    pass
                await LG.zapisz(bot, g, "regulamin", m, f"pkt {nr}: {'niebezpieczny plik ' + plik if plik else 'scam/fałszywy link'} → usunięte + 🔇 24 h",
                                msg.channel.name, przed=tekst[:500])
                return
        # pkt 3 – cudze dane
        if u["dane"]:
            co = next((n for r, n in ((PESEL, "PESEL"), (KONTO, "numer konta"), (TELEFON, "numer telefonu"), (ADRES, "adres"), (EMAIL, "e-mail"))
                       if r.search(bez_linkow)), None)
            if co:
                await _usun(msg)
                nr, t = _pkt(bot, g.id, "danych", 3)
                try:
                    await msg.channel.send(embed=nextcord.Embed(color=0xE67E22, description=f"🔒 {m.mention}, usunęłam wiadomość – był w niej **{co}**.\n"
                                           f"📜 **Punkt {nr}**: {t}\nSwoje dane wysyłaj tylko na PV, i to zaufanym osobom."), delete_after=25)
                except nextcord.HTTPException:
                    pass
                await LG.zapisz(bot, g, "regulamin", m, f"pkt {nr}: {co} w wiadomości → usunięta", msg.channel.name)
                return
        # pkt 4 – capslock / ściana emotek
        if u["caps"]:
            litery = [z for z in bez_linkow if z.isalpha()]
            caps = len(litery) >= 15 and sum(z.isupper() for z in litery) / len(litery) > 0.8
            emotki = len(EMOJI.findall(tekst)) >= 15
            if caps or emotki:
                await _usun(msg)
                klucz = (g.id, m.id)
                CAPS[klucz] = [t for t in CAPS.get(klucz, []) if time.time() - t < 600] + [time.time()]
                nr, t = _pkt(bot, g.id, "spam", 4)
                if len(CAPS[klucz]) >= 3:
                    CAPS.pop(klucz, None)
                    await kara(bot, g, m, nr, t, "capslock/emotki 3× w 10 min", 1, msg.channel, tekst)
                else:
                    try:
                        await msg.channel.send(embed=nextcord.Embed(color=0xF1C40F, description=f"🔡 {m.mention}, bez {'CAPSLOCKA' if caps else 'ściany emotek'} 🙂 "
                                               f"(**pkt {nr}**: {t})"), delete_after=15)
                    except nextcord.HTTPException:
                        pass
                return
        # pkt 1 – szacunek
        if OBRAZLIWE.search(bez_linkow):
            nr, t = _pkt(bot, g.id, "szanuj", 1)
            ocena = await _ocen_ai(bot, g, msg) if u["ai"] else None
            if ocena is None:
                if not TWARDE.search(bez_linkow):
                    return
                ocena = {"lamie": True, "punkt": nr, "powod": "wyzwisko/groźba", "waga": 2}
            if not ocena.get("lamie"):
                return
            nr_ai = int(ocena.get("punkt") or nr)
            pkt = punkty(bot, g.id)
            if nr_ai in pkt:
                nr, t = nr_ai, pkt[nr_ai]
            await _usun(msg)
            await kara(bot, g, m, nr, t, str(ocena.get("powod") or "obrażanie")[:200], int(ocena.get("waga") or 1), msg.channel, tekst)

    async def _wejscie(m: nextcord.Member) -> None:
        await sprawdz_nick(bot, m)

    async def _zmiana(przed: nextcord.Member, po: nextcord.Member) -> None:
        if przed.display_name != po.display_name:
            await sprawdz_nick(bot, po)

    c.add_listener(_wiadomosc, "on_message")
    c.add_listener(_wejscie, "on_member_join")
    c.add_listener(_zmiana, "on_member_update")
