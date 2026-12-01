"""Helpop: Grażyna odpowiada na PV, po @wzmiance i w /zapytaj – pomoc dla ludzi z serwera, BEZ sterowania domem.

Sprawy dla administracji (kontakt z adminem, zgłoszenia, skargi, problemy z rangą/banem) – Claude dopisuje znacznik
[ADMIN], a bot przekazuje rozmowę właścicielowi na PV z oznaczeniem 🆘.
"""
from __future__ import annotations

import logging
import time

import nextcord

from homeassistant.util import dt as dt_util

from . import ai

_LOGGER = logging.getLogger(__name__)
HIST: dict[int, list[dict]] = {}
LIMIT: dict[int, list[float]] = {}
MAX_NA_10_MIN = 15
KOMENDY = ("/pomoc – co potrafię · /regulamin – zasady serwera · /odliczanie i /swieta – ile do świąt · /adwent – okienko kalendarza · "
           "/kartka – kartka świąteczna dla kogoś · /quiz, /sniezka, /bombka, /choinka, /mikolajki, /ranking – zabawy · "
           "/muzyka graj – muzyka na kanale głosowym · /dm – wiadomość prywatna przez bota · /rangi – świąteczne rangi")


def _serwer(bot, msg: nextcord.Message | None) -> nextcord.Guild | None:
    if msg is not None and msg.guild:
        return msg.guild
    if msg is not None:
        wsp = [g for g in bot.client.guilds if g.get_member(msg.author.id)]
        if wsp:
            return wsp[0]
    return next(iter(bot.client.guilds), None)


def _system(bot, g: nextcord.Guild | None) -> str:
    from . import weryfikacja as WF

    reg = WF.regulamin(bot, g.id) if g else WF.REGULAMIN
    nazwa = g.name if g else "Webdroonix"
    wer = bool(g and ((bot.dane["serwery"].get(str(g.id)) or {}).get("weryfikacja") or {}).get("wl"))
    return (
        f"Jesteś Grażyna – helpop i pomocnik serwera Discord „{nazwa}” (twórca: Webdroonix). Pomagasz członkom serwera: tłumaczysz zasady, "
        f"komendy bota, jak działa serwer, doradzasz i odpowiadasz na pytania (także ogólne i o Home Assistancie – teoretycznie). "
        f"Dziś {dt_util.now().strftime('%d.%m.%Y')}.\n"
        "BARDZO WAŻNE: NIE masz dostępu do żadnego domu, urządzeń ani Home Assistanta – niczego nie włączasz, nie wyłączasz i nie sprawdzasz. "
        "Jeśli ktoś o to prosi, powiedz krótko, że tego nie robisz. Nie podawaj żadnych informacji o właścicielu ani jego domu.\n"
        f"{'Na serwerze jest weryfikacja: nowa osoba widzi tylko #weryfikacja, klika „Akceptuję regulamin” i wybiera właściwą ikonkę. ' if wer else ''}"
        f"Komendy dla wszystkich: {KOMENDY}.\n"
        f"Regulamin serwera:\n{reg}\n"
        "Strona: https://webdroonix.github.io/ha-niezbednik/ · zaproszenie: https://discord.gg/45AjPntgNy\n"
        "Jeśli ktoś chce kontaktu z administracją, zgłasza problem, łamanie regulaminu, skargę na kogoś, sprawę bana/wyciszenia/rangi albo coś, "
        "czego nie umiesz załatwić – odpowiedz, że przekazujesz to administracji (odpiszą najszybciej jak się da), i NA SAMYM KOŃCU dopisz znacznik [ADMIN]. "
        "Nie obiecuj decyzji za administrację. Odpowiadaj po polsku, krótko (2–6 zdań), przyjaźnie, z emoji gdy pasuje."
    )


async def odpowiedz(bot, msg: nextcord.Message, tekst: str) -> str:
    uid = msg.author.id
    teraz = time.time()
    LIMIT[uid] = [t for t in LIMIT.get(uid, []) if teraz - t < 600] + [teraz]
    if len(LIMIT[uid]) > MAX_NA_10_MIN:
        return "⏳ Dużo pytań naraz – odpocznij chwilkę i napisz za kilka minut 🙂"
    g = _serwer(bot, msg)
    try:
        odp = await ai.czat(bot.hass, HIST.setdefault(uid, []), tekst, _system(bot, g), 900)
    except ai.BladAI as err:
        _LOGGER.warning("Helpop: %s", err)
        return "😕 Nie mogę teraz odpowiedzieć – spróbuj za chwilę albo napisz do administracji."
    import re

    slowa = re.search(r"\b(admin|administrac|moderat|zgło|zglos|skarg|obraża|obraza|wyzywa|hejt|spam|ban|wycisz|unban|odban|pomocy|kontakt)", tekst.lower())
    if "[ADMIN]" in odp or slowa:
        odp = odp.replace("[ADMIN]", "").strip()
        await do_admina(bot, msg, tekst, g)
    return odp[:1990]


async def do_admina(bot, msg: nextcord.Message, tekst: str, g: nextcord.Guild | None) -> None:
    gdzie = "PV z botem" if msg.guild is None else f"#{getattr(msg.channel, 'name', '?')} na {msg.guild.name}"
    e = nextcord.Embed(title="🆘 Helpop – sprawa dla administracji", color=0xE74C3C, description=tekst[:3500], timestamp=dt_util.utcnow())
    e.set_author(name=f"{msg.author.display_name} (@{msg.author})", icon_url=msg.author.display_avatar.url)
    e.add_field(name="Gdzie", value=gdzie)
    e.add_field(name="ID", value=str(msg.author.id))
    if msg.guild is not None:
        e.add_field(name="Wiadomość", value=f"[przejdź]({msg.jump_url})")
    e.set_footer(text="Odpowiesz w panelu → 📬 Skrzynka albo /dm")
    for wid in getattr(bot, "wlasciciele", set()):
        if wid == msg.author.id:
            continue
        try:
            u = bot.client.get_user(wid) or await bot.client.fetch_user(wid)
            await u.send(embed=e)
        except nextcord.HTTPException:
            pass
