"""Czujnik połączenia bota z Discordem."""
from __future__ import annotations

from homeassistant.components.binary_sensor import BinarySensorDeviceClass, BinarySensorEntity
from homeassistant.helpers.device_registry import DeviceEntryType, DeviceInfo
from homeassistant.helpers.dispatcher import async_dispatcher_connect

from .bot import SYGNAL
from .const import DOMAIN


async def async_setup_entry(hass, entry, async_add_entities):
    async_add_entities([Polaczenie(entry)])


class Polaczenie(BinarySensorEntity):
    _attr_has_entity_name = True
    _attr_translation_key = "polaczenie"
    _attr_device_class = BinarySensorDeviceClass.CONNECTIVITY
    _attr_should_poll = False

    def __init__(self, entry) -> None:
        self._bot = entry.runtime_data
        self._attr_unique_id = f"{entry.entry_id}_polaczenie"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, entry.entry_id)}, name=entry.title, manufacturer="Discord", model="Bot domowy", entry_type=DeviceEntryType.SERVICE
        )

    async def async_added_to_hass(self) -> None:
        self.async_on_remove(async_dispatcher_connect(self.hass, SYGNAL, self.async_write_ha_state))

    @property
    def is_on(self) -> bool:
        return self._bot.polaczony

    @property
    def extra_state_attributes(self):
        return {"bot": self._bot.nazwa, "zaproszenie": self._bot.zaproszenie, "domownicy": len(self._bot.uzytkownicy),
                "serwery": self._bot.ile_serwerow}
