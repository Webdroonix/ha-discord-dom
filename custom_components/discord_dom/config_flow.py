"""Konfiguracja bota Discord z poziomu interfejsu."""
from __future__ import annotations

from typing import Any

import nextcord
import voluptuous as vol

from homeassistant.config_entries import ConfigFlow, ConfigFlowResult, OptionsFlow
from homeassistant.helpers import selector

from .const import CONF_AGENT, CONF_GODZINA, CONF_KANAL, CONF_SWIETA, CONF_TOKEN, CONF_UZYTKOWNICY, DOMAIN, DOMYSLNA_GODZINA


def _opcje(d: dict) -> vol.Schema:
    return vol.Schema({
        vol.Optional(CONF_KANAL, default=d.get(CONF_KANAL, "")): selector.TextSelector(),
        vol.Optional(CONF_UZYTKOWNICY, default=d.get(CONF_UZYTKOWNICY, "")): selector.TextSelector(),
        vol.Optional(CONF_SWIETA, default=d.get(CONF_SWIETA, True)): selector.BooleanSelector(),
        vol.Optional(CONF_GODZINA, default=d.get(CONF_GODZINA, DOMYSLNA_GODZINA)): selector.TimeSelector(),
        vol.Optional(CONF_AGENT, default=d.get(CONF_AGENT, "")): selector.ConversationAgentSelector(selector.ConversationAgentSelectorConfig(language="pl")),
    })


async def _sprawdz(token: str) -> tuple[int, str]:
    c = nextcord.Client()
    try:
        await c.login(token)
        info = await c.application_info()
        return info.id, info.name
    finally:
        await c.close()


class DiscordDomFlow(ConfigFlow, domain=DOMAIN):
    VERSION = 1

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        bledy = {}
        if user_input is not None:
            try:
                app_id, nazwa = await _sprawdz(user_input[CONF_TOKEN].strip())
            except nextcord.LoginFailure:
                bledy["base"] = "zly_token"
            except Exception:  # noqa: BLE001
                bledy["base"] = "brak_polaczenia"
            else:
                await self.async_set_unique_id(str(app_id))
                self._abort_if_unique_id_configured()
                user_input[CONF_TOKEN] = user_input[CONF_TOKEN].strip()
                if not user_input.get(CONF_AGENT):
                    user_input.pop(CONF_AGENT, None)
                return self.async_create_entry(title=nazwa, data=user_input)
        schemat = vol.Schema({vol.Required(CONF_TOKEN): selector.TextSelector(selector.TextSelectorConfig(type=selector.TextSelectorType.PASSWORD))}).extend(_opcje({}).schema)
        return self.async_show_form(step_id="user", data_schema=schemat, errors=bledy)

    @staticmethod
    def async_get_options_flow(entry):
        return DiscordDomOpcje()


class DiscordDomOpcje(OptionsFlow):
    async def async_step_init(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        if user_input is not None:
            return self.async_create_entry(data=user_input)
        teraz = {**self.config_entry.data, **self.config_entry.options}
        teraz.pop(CONF_TOKEN, None)
        return self.async_show_form(step_id="init", data_schema=_opcje(teraz))
