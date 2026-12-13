"""Een Zonneburen Link op het netwerk: Home Assistant vindt hem vanzelf en leest zijn slimme meter uit.

De Link meldt zich als _zbhub._tcp. Deze koppeling leest alleen (GET /api/data elke 5 seconden, en de rest van de
slimme meter uit GET /api/status elke 30 seconden): de Link blijft zelf meten, sturen en plannen. Staan de meetwaarden op de Link achter het beheerwachtwoord, dan vraagt
Home Assistant dat wachtwoord (gebruiker admin).
"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass
from datetime import timedelta
import logging
import time

import aiohttp
from homeassistant.components.sensor import SensorDeviceClass, SensorEntity, SensorStateClass
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import (
    EntityCategory, UnitOfElectricCurrent, UnitOfElectricPotential, UnitOfEnergy, UnitOfPower, UnitOfVolume,
)
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import ConfigEntryAuthFailed
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity, DataUpdateCoordinator, UpdateFailed

from .const import CONF_LINK_ADRES, CONF_LINK_ID, CONF_LINK_NAAM, CONF_LINK_WACHTWOORD, DOMAIN

_LOGGER = logging.getLogger(__name__)

INTERVAL = timedelta(seconds=5)
TIMEOUT = 8
METER_INTERVAL = 30   # seconden: tarief, standen per tarief en storingen veranderen langzaam


class LinkFout(Exception):
    """Niet bereikbaar (reden "niet_bereikbaar") of wachtwoord nodig/fout (reden "wachtwoord")."""

    def __init__(self, reden: str) -> None:
        super().__init__(reden)
        self.reden = reden


async def lees(hass: HomeAssistant, adres: str, wachtwoord: str | None, pad: str = "/api/data") -> dict:
    """Eén keer uitlezen. Ook gebruikt bij het toevoegen, om adres en wachtwoord te controleren."""
    auth = aiohttp.BasicAuth("admin", wachtwoord) if wachtwoord else None
    try:
        async with asyncio.timeout(TIMEOUT):
            antwoord = await async_get_clientsession(hass).get(f"http://{adres}{pad}", auth=auth)
            if antwoord.status == 401:
                raise LinkFout("wachtwoord")
            antwoord.raise_for_status()
            return await antwoord.json(content_type=None)
    except LinkFout:
        raise
    except (aiohttp.ClientError, TimeoutError, ValueError) as fout:
        raise LinkFout("niet_bereikbaar") from fout


class LinkCoordinator(DataUpdateCoordinator[dict]):
    def __init__(self, hass: HomeAssistant, entry: ConfigEntry) -> None:
        super().__init__(hass, _LOGGER, name=f"Zonneburen Link {entry.data[CONF_LINK_ADRES]}", update_interval=INTERVAL,
                         config_entry=entry)
        self.entry = entry
        self.firmware: str | None = None
        self.meter: dict = {}       # het blok "p1" uit /api/status
        self._meter_tijd = 0.0

    async def _async_setup(self) -> None:
        try:
            status = await lees(self.hass, self.entry.data[CONF_LINK_ADRES], self.entry.data.get(CONF_LINK_WACHTWOORD), "/api/status")
            self.firmware = status.get("fw")
            self._meter_bewaar(status)
        except LinkFout:
            pass   # alleen voor de apparaatinfo; de metingen bepalen of het werkt

    def _meter_bewaar(self, status: dict) -> None:
        p1 = status.get("p1")
        self.meter = p1 if isinstance(p1, dict) else {}
        self.meter.pop("meter", None)   # het serienummer van de meter hoort niet in Home Assistant
        self._meter_tijd = time.monotonic()

    async def _async_update_data(self) -> dict:
        adres, wachtwoord = self.entry.data[CONF_LINK_ADRES], self.entry.data.get(CONF_LINK_WACHTWOORD)
        try:
            data = await lees(self.hass, adres, wachtwoord)
        except LinkFout as fout:
            if fout.reden == "wachtwoord":
                raise ConfigEntryAuthFailed("De Link vraagt het beheerwachtwoord") from fout
            raise UpdateFailed(f"Zonneburen Link op {adres} niet bereikbaar") from fout
        if time.monotonic() - self._meter_tijd >= METER_INTERVAL:
            try:
                self._meter_bewaar(await lees(self.hass, adres, wachtwoord, "/api/status"))
            except LinkFout:
                self._meter_tijd = time.monotonic()   # volgende keer opnieuw; de metingen hierboven gaan voor
        return data


@dataclass(frozen=True)
class Meting:
    sleutel: str   # veld in /api/data (of in het blok p1 van /api/status), ook de translation_key (link_<sleutel>)
    eenheid: str | None
    soort: SensorDeviceClass | None
    toestand: SensorStateClass | None = SensorStateClass.MEASUREMENT
    decimalen: int | None = None
    meter: bool = False       # uit het blok p1 van /api/status
    diagnose: bool = False


W, V, A = UnitOfPower.WATT, UnitOfElectricPotential.VOLT, UnitOfElectricCurrent.AMPERE
METINGEN = (
    Meting("grid", W, SensorDeviceClass.POWER),
    Meting("grid_l1", W, SensorDeviceClass.POWER),
    Meting("grid_l2", W, SensorDeviceClass.POWER),
    Meting("grid_l3", W, SensorDeviceClass.POWER),
    Meting("v_l1", V, SensorDeviceClass.VOLTAGE, decimalen=1),
    Meting("v_l2", V, SensorDeviceClass.VOLTAGE, decimalen=1),
    Meting("v_l3", V, SensorDeviceClass.VOLTAGE, decimalen=1),
    Meting("a_l1", A, SensorDeviceClass.CURRENT, decimalen=1),
    Meting("a_l2", A, SensorDeviceClass.CURRENT, decimalen=1),
    Meting("a_l3", A, SensorDeviceClass.CURRENT, decimalen=1),
    Meting("imp_total", UnitOfEnergy.KILO_WATT_HOUR, SensorDeviceClass.ENERGY, SensorStateClass.TOTAL_INCREASING),
    Meting("exp_total", UnitOfEnergy.KILO_WATT_HOUR, SensorDeviceClass.ENERGY, SensorStateClass.TOTAL_INCREASING),
    Meting("gas_total", UnitOfVolume.CUBIC_METERS, SensorDeviceClass.GAS, SensorStateClass.TOTAL_INCREASING, decimalen=3),
)

# Wat de Link nog meer van de slimme meter leest (/api/status, blok p1). Tarief 1 is dal, 2 normaal (zoals in de webapp).
KWH = UnitOfEnergy.KILO_WATT_HOUR
TARIEVEN = {1: "dal", 2: "normaal"}
METER_METINGEN = (
    Meting("tariff", None, SensorDeviceClass.ENUM, None, meter=True),
    Meting("t1_imp", KWH, SensorDeviceClass.ENERGY, SensorStateClass.TOTAL_INCREASING, decimalen=3, meter=True),
    Meting("t2_imp", KWH, SensorDeviceClass.ENERGY, SensorStateClass.TOTAL_INCREASING, decimalen=3, meter=True),
    Meting("t1_exp", KWH, SensorDeviceClass.ENERGY, SensorStateClass.TOTAL_INCREASING, decimalen=3, meter=True),
    Meting("t2_exp", KWH, SensorDeviceClass.ENERGY, SensorStateClass.TOTAL_INCREASING, decimalen=3, meter=True),
    Meting("water", UnitOfVolume.CUBIC_METERS, SensorDeviceClass.WATER, SensorStateClass.TOTAL_INCREASING, decimalen=3, meter=True),
    # Capaciteitstarief (België): het gemiddelde van dit kwartier en het hoogste kwartier van de maand
    Meting("kwartier", W, SensorDeviceClass.POWER, meter=True),
    Meting("maandpiek", W, SensorDeviceClass.POWER, meter=True),
    Meting("failures", None, None, SensorStateClass.TOTAL_INCREASING, meter=True, diagnose=True),
    Meting("longFailures", None, None, SensorStateClass.TOTAL_INCREASING, meter=True, diagnose=True),
    Meting("sags", None, None, SensorStateClass.TOTAL_INCREASING, meter=True, diagnose=True),
    Meting("swells", None, None, SensorStateClass.TOTAL_INCREASING, meter=True, diagnose=True),
)


async def async_setup_sensoren(entry: ConfigEntry, voeg_toe: AddEntitiesCallback) -> None:
    """Alleen wat de Link meet (geen L2/L3 bij één fase, geen gas zonder gasmeter); later gemeten komt erbij."""
    coordinator: LinkCoordinator = entry.runtime_data
    bekend: set[str] = set()

    @callback
    def nieuwe() -> None:
        data = coordinator.data or {}
        meter = coordinator.meter
        nieuw = [m for m in METINGEN if m.sleutel not in bekend and data.get(m.sleutel) is not None]
        nieuw += [m for m in METER_METINGEN if m.sleutel not in bekend and meter.get(m.sleutel) is not None]
        if nieuw:
            bekend.update(m.sleutel for m in nieuw)
            voeg_toe([LinkSensor(coordinator, m) for m in nieuw])

    nieuwe()
    entry.async_on_unload(coordinator.async_add_listener(nieuwe))


class LinkSensor(CoordinatorEntity[LinkCoordinator], SensorEntity):
    _attr_has_entity_name = True

    def __init__(self, coordinator: LinkCoordinator, meting: Meting) -> None:
        super().__init__(coordinator)
        self.meting = meting
        data = coordinator.entry.data
        self._attr_translation_key = f"link_{meting.sleutel.lower()}"
        self._attr_unique_id = f"link_{data[CONF_LINK_ID]}_{meting.sleutel}"
        self._attr_native_unit_of_measurement = meting.eenheid
        self._attr_device_class = meting.soort
        self._attr_state_class = meting.toestand
        if meting.decimalen is not None:
            self._attr_suggested_display_precision = meting.decimalen
        if meting.soort is SensorDeviceClass.ENUM:
            self._attr_options = list(TARIEVEN.values())
        if meting.diagnose:
            self._attr_entity_category = EntityCategory.DIAGNOSTIC
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, f"link_{data[CONF_LINK_ID]}")}, name=data.get(CONF_LINK_NAAM) or "Zonneburen Link",
            manufacturer="Zonneburen", model="Zonneburen Link", sw_version=coordinator.firmware,
            configuration_url=f"http://{data[CONF_LINK_ADRES]}/",
        )

    def _waarde(self):
        if self.meting.meter:
            return self.coordinator.meter.get(self.meting.sleutel)
        return (self.coordinator.data or {}).get(self.meting.sleutel)

    @property
    def available(self) -> bool:
        if not super().available or self._waarde() is None:
            return False
        if self.meting.meter:
            return bool(self.coordinator.meter.get("ok"))   # de meter stuurt nog verse telegrammen
        return (self.coordinator.data or {}).get("valid", True)

    @property
    def native_value(self) -> float | str | None:
        waarde = self._waarde()
        if self.meting.soort is SensorDeviceClass.ENUM:
            return TARIEVEN.get(waarde)
        return waarde

    @property
    def extra_state_attributes(self) -> dict | None:
        if self.meting.meter:
            return None   # komt altijd van de slimme meter
        # Net en fasen komen van de slimme meter als die er is, anders van de omvormer
        return {"bron": "slimme meter" if (self.coordinator.data or {}).get("meter") else "omvormer"}
