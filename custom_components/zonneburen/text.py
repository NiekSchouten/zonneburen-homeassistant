"""Een vraag over het energieplan typen, in Home Assistant zelf. Het antwoord komt in de sensor Antwoord."""

from __future__ import annotations

from homeassistant.components.text import TextEntity
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from . import ZonneburenConfigEntry
from .entiteit import ZonneburenEntiteit
from .taal import TaalFout


async def async_setup_entry(hass: HomeAssistant, entry: ZonneburenConfigEntry, voeg_toe: AddEntitiesCallback) -> None:
    voeg_toe([VraagAanPlan(entry.runtime_data)])


class VraagAanPlan(ZonneburenEntiteit, TextEntity):
    _attr_icon = "mdi:chat-question"
    _attr_native_max = 255

    def __init__(self, hub) -> None:
        super().__init__(hub, "plan_vraag")

    @property
    def native_value(self) -> str:
        return self.hub.taal.vraag or ""

    async def async_set_value(self, value: str) -> None:
        try:
            await self.hub.taal.stel(value)
        except TaalFout as fout:
            raise HomeAssistantError(str(fout)) from fout
