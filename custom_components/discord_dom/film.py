"""/film – „Watch Together” (oficjalna aktywność Discorda): wspólne oglądanie YouTube na kanale głosowym.

Discord nie pozwala botom udostępniać ekranu/wideo – aktywność Watch Together robi to legalnie, zsynchronizowane dla wszystkich.
"""
from __future__ import annotations

import nextcord

WATCH_TOGETHER = 880218394199220334


async def seans(kanal: nextcord.VoiceChannel, kto: str) -> str:
    inv = await kanal.create_invite(max_age=6 * 3600, max_uses=0, target_type=nextcord.InviteTarget.embedded_application,
                                    target_application_id=WATCH_TOGETHER, reason=f"Seans – {kto}")
    return inv.url


def embed(kanal: nextcord.VoiceChannel, url: str, film: str = "", kto: str = "") -> tuple[nextcord.Embed, nextcord.ui.View]:
    e = nextcord.Embed(title="🎬 Seans na kanale " + kanal.name, color=0xFF0000,
                       description=("Kliknij **Dołącz do oglądania** – YouTube otworzy się w Discordzie, wszyscy oglądają razem i to samo. "
                                    "Każdy może dodawać filmy do kolejki 🍿") + (f"\n\n▶️ Na start: {film}\n*(wklej ten link w okienku Watch Together)*" if film else ""))
    if kto:
        e.set_footer(text=f"Zaprasza: {kto}")
    v = nextcord.ui.View()
    v.add_item(nextcord.ui.Button(label="Dołącz do oglądania", url=url, emoji="🍿"))
    return e, v


def rejestruj(c: nextcord.Client, bot) -> None:
    @c.slash_command(name="film", description="Wspólne oglądanie YouTube na kanale głosowym (Watch Together) 🎬", contexts=[nextcord.InteractionContextType.guild])
    async def film_cmd(inter: nextcord.Interaction,
                       link: str = nextcord.SlashOption(description="Link do filmu YouTube (opcjonalnie)", required=False, default=""),
                       kanal: nextcord.VoiceChannel = nextcord.SlashOption(description="Kanał głosowy (puste = ten, na którym jesteś)", required=False, default=None)):
        kanal = kanal or getattr(getattr(inter.user, "voice", None), "channel", None)
        if not isinstance(kanal, nextcord.VoiceChannel):
            return await inter.response.send_message("🎧 Wejdź na kanał głosowy albo wybierz go w opcji `kanal`.", ephemeral=True)
        try:
            url = await seans(kanal, inter.user.display_name)
        except nextcord.HTTPException as err:
            return await inter.response.send_message(f"⚠️ Nie mogę uruchomić seansu: {err.text or err}", ephemeral=True)
        e, v = embed(kanal, url, link.strip() if link.strip().startswith("http") else "", inter.user.display_name)
        await inter.response.send_message(embed=e, view=v)
