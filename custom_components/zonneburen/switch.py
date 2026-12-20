"""Het energieplan uitvoeren aan of uit, en de uitleg in gewone taal, vanuit Home Assistant zelf."""

from __future__ import annotations

from homeassistant.components.switch import SwitchEntity
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from . import ZonneburenConfigEntry
from .const import CONF_EMS_AAN
from .entiteit import ZonneburenEntiteit


async def async_setup_entry(hass: HomeAssistant, entry: ZonneburenConfigEntry, voeg_toe: AddEntitiesCallback) -> None:
    voeg_toe([EnergieplanUitvoeren(entry.runtime_data), UitlegInGewoneTaal(entry.runtime_data)])


class EnergieplanUitvoeren(ZonneburenEntiteit, SwitchEntity):
    _attr_icon = "mdi:battery-sync"

    def __init__(self, hub) -> None:
        super().__init__(hub, "energieplan_uitvoeren")

    @property
    def is_on(self) -> bool:
        return bool(self.hub.opties.get(CONF_EMS_AAN))

    async def async_turn_on(self, **_kwargs) -> None:
        self._zet(True)

    async def async_turn_off(self, **_kwargs) -> None:
        self._zet(False)

    def _zet(self, aan: bool) -> None:
        self.hass.config_entries.async_update_entry(self.hub.entry, options={**self.hub.opties, CONF_EMS_AAN: aan})
        self.hub._log(0, "Energieplan uitvoeren " + ("aangezet" if aan else "uitgezet") + " in Home Assistant")
        self.hub._bijgewerkt()


class UitlegInGewoneTaal(ZonneburenEntiteit, SwitchEntity):
    """Het plan uitgelegd en vragen beantwoord door een taalmodel, op de server van de wijk. Zelfde keuze als
    "Uitleg in gewone taal" in de webapp: aan of uit hier zet hem ook daar."""

    _attr_icon = "mdi:chat-processing-outline"

    def __init__(self, hub) -> None:
        super().__init__(hub, "uitleg_gewone_taal")

    @property
    def is_on(self) -> bool:
        return bool(self.hub.taal.aan)

    @property
    def extra_state_attributes(self) -> dict:
        uit = {"vragen_over_vandaag": self.hub.taal.over}
        if self.hub.taal.wijk_reden:
            uit["reden"] = self.hub.taal.wijk_reden
        return uit

    async def async_turn_on(self, **_kwargs) -> None:
        await self._zet(True)

    async def async_turn_off(self, **_kwargs) -> None:
        await self._zet(False)

    async def _zet(self, aan: bool) -> None:
        from .taal import TaalFout

        try:
            await self.hub.taal.zet(aan)
        except TaalFout as fout:
            raise HomeAssistantError(str(fout)) from fout
