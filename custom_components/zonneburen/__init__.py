"""Zonneburen: Home Assistant als hub van je huis in de energiewijk."""

from __future__ import annotations

from homeassistant.config_entries import ConfigEntry, ConfigEntryState
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant, ServiceCall, ServiceResponse, SupportsResponse
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers import config_validation as cv
import voluptuous as vol

import logging

from . import paneel
from homeassistant.helpers import entity_registry as er

from . import herkennen
from .const import CONF_EMS_PROFIEL, CONF_EMS_VERMOGEN, CONF_SOORT, DOMAIN, PROFIEL_DEYE, PROFIEL_VERMOGEN, SOORT_LINK
from .hub import ZonneburenHub

PLATFORMS = [Platform.BINARY_SENSOR, Platform.BUTTON, Platform.DATETIME, Platform.SENSOR, Platform.SWITCH, Platform.TEXT]
LINK_PLATFORMS = [Platform.SENSOR]

type ZonneburenConfigEntry = ConfigEntry[ZonneburenHub]


_LOGGER = logging.getLogger(__name__)

# Getallen die een batterij nooit sturen; zo'n keuze uit een oudere versie werkte niet en halen we weg.
_GEEN_BATTERIJVERMOGEN = ("zero_export", "export_limit", "peak_shaving", "max_export", "max_import", "pv_power", "generator", "smartload")


async def async_migrate_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """1.1 naar 1.2: het sturingsprofiel. Wie een vermogen had, houdt dat; een teruglevergrens vervalt."""
    if entry.version > 1:
        return False
    if entry.minor_version < 2:
        opties = dict(entry.options)
        vermogen = opties.get(CONF_EMS_VERMOGEN) or ""
        if any(woord in vermogen for woord in _GEEN_BATTERIJVERMOGEN):
            _LOGGER.warning("Zonneburen: %s stuurt geen batterij en is weggehaald. Kies bij Configureren > Thuisbatterij opnieuw.", vermogen)
            opties[CONF_EMS_VERMOGEN] = None
        elif vermogen and not opties.get(CONF_EMS_PROFIEL):
            opties[CONF_EMS_PROFIEL] = PROFIEL_VERMOGEN
        hass.config_entries.async_update_entry(entry, options=opties, minor_version=2)
    if entry.minor_version < 3:
        # 1.2 naar 1.3: wie een Deye via een eigen hulpje (input_number.zonneburen_accu_vermogen) of de
        # teruglevergrens stuurde, krijgt het Deye-profiel als de omvormer gevonden wordt.
        opties = dict(entry.options)
        vermogen = opties.get(CONF_EMS_VERMOGEN) or ""
        hulpje = vermogen == "input_number.zonneburen_accu_vermogen" or any(w in vermogen for w in _GEEN_BATTERIJVERMOGEN)
        if opties.get(CONF_EMS_PROFIEL) != PROFIEL_DEYE and (hulpje or (opties.get("ems_aan") and not vermogen)):
            register = er.async_get(hass)
            entiteiten = [herkennen.Entiteit(e.entity_id, platform=e.platform, apparaat=e.device_id) for e in register.entities.values()]
            if deye := herkennen.zoek_deye(entiteiten):
                from .config_flow import deye_opties

                opties.update(deye_opties(deye), **{CONF_EMS_PROFIEL: PROFIEL_DEYE, CONF_EMS_VERMOGEN: None})
                _LOGGER.warning("Zonneburen: de omvormer %s wordt voortaan gestuurd via zijn tijdprogramma's (profiel Deye/Sunsynk). "
                                "Zet een eigen automatisering voor de tijdprogramma's uit.", deye.tou)
        hass.config_entries.async_update_entry(entry, options=opties, minor_version=3)
    return True


CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)
DIENST_VRAAG = "vraag_aan_plan"


async def async_setup(hass: HomeAssistant, _config: dict) -> bool:
    """De dienst om het energieplan iets te vragen, met het antwoord terug (voor automatiseringen en scripts)."""

    async def vraag(call: ServiceCall) -> ServiceResponse:
        from .taal import TaalFout

        hubs = [e for e in hass.config_entries.async_entries(DOMAIN) if e.state is ConfigEntryState.LOADED and not is_link(e)]
        if gekozen := call.data.get("config_entry_id"):
            hubs = [e for e in hubs if e.entry_id == gekozen]
        if not hubs:
            raise ServiceValidationError("Geen Zonneburen-hub gevonden in Home Assistant.")
        try:
            return await hubs[0].runtime_data.taal.stel(call.data["vraag"])
        except TaalFout as fout:
            raise ServiceValidationError(str(fout)) from fout

    hass.services.async_register(DOMAIN, DIENST_VRAAG, vraag, schema=vol.Schema({
        vol.Required("vraag"): vol.All(cv.string, vol.Length(min=1, max=500)),
        vol.Optional("config_entry_id"): cv.string,
    }), supports_response=SupportsResponse.ONLY)
    return True


def is_link(entry: ConfigEntry) -> bool:
    return entry.data.get(CONF_SOORT) == SOORT_LINK


async def async_setup_entry(hass: HomeAssistant, entry: ZonneburenConfigEntry) -> bool:
    if is_link(entry):
        from .link import LinkCoordinator

        coordinator = LinkCoordinator(hass, entry)
        await coordinator.async_config_entry_first_refresh()
        entry.runtime_data = coordinator  # type: ignore[assignment]
        await hass.config_entries.async_forward_entry_setups(entry, LINK_PLATFORMS)
        return True
    hub = ZonneburenHub(hass, entry)
    await hub.async_start()
    entry.runtime_data = hub
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    await paneel.registreer(hass)
    return True


async def async_unload_entry(hass: HomeAssistant, entry: ZonneburenConfigEntry) -> bool:
    if is_link(entry):
        return await hass.config_entries.async_unload_platforms(entry, LINK_PLATFORMS)
    if gelukt := await hass.config_entries.async_unload_platforms(entry, PLATFORMS):
        await entry.runtime_data.async_stop()
        andere = [e for e in hass.config_entries.async_entries(DOMAIN) if e.entry_id != entry.entry_id and e.state is ConfigEntryState.LOADED and not is_link(e)]
        if not andere:
            paneel.verwijder(hass)
    return gelukt
