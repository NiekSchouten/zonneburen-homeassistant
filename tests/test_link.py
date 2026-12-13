"""Een Zonneburen Link op het netwerk: vanzelf gevonden, alleen uitlezen, met het wachtwoord als dat nodig is."""

from ipaddress import ip_address
from unittest.mock import patch

from homeassistant import config_entries
from homeassistant.const import EntityCategory
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.service_info.zeroconf import ZeroconfServiceInfo
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.zonneburen.const import DOMAIN
from custom_components.zonneburen.link import LinkFout

LEES = "custom_components.zonneburen.link.lees"

GEVONDEN = ZeroconfServiceInfo(
    ip_address=ip_address("192.168.1.50"), ip_addresses=[ip_address("192.168.1.50")], port=80,
    hostname="zonneburen-hub.local.", type="_zbhub._tcp.local.", name="zonneburen-hub._zbhub._tcp.local.",
    properties={"id": "a1b2c3d4e5f6", "naam": "Meterkast", "fw": "2.14.0", "api": "1"},
)

# Eén fase, geen gasmeter: alleen wat er is, wordt een sensor
DATA = {"valid": True, "meter": True, "grid": 450, "grid_l1": 450, "v_l1": 231.2, "a_l1": 2.1,
        "imp_total": 12345.6, "exp_total": 2345.6, "pv": 1200}


async def test_gevonden_link_toevoegen(hass):
    with patch(LEES, return_value=DATA):
        resultaat = await hass.config_entries.flow.async_init(DOMAIN, context={"source": config_entries.SOURCE_ZEROCONF}, data=GEVONDEN)
        assert resultaat["type"] is FlowResultType.FORM
        assert resultaat["step_id"] == "link_bevestigen"
        assert resultaat["description_placeholders"]["naam"] == "Meterkast"
        resultaat = await hass.config_entries.flow.async_configure(resultaat["flow_id"], {})
        await hass.async_block_till_done()

    assert resultaat["type"] is FlowResultType.CREATE_ENTRY
    assert resultaat["title"] == "Meterkast"
    assert resultaat["data"] == {"soort": "link", "link_adres": "192.168.1.50", "link_id": "a1b2c3d4e5f6", "link_naam": "Meterkast"}

    # Alleen de meter, en alleen wat de Link meet: geen L2/L3, geen gas, geen zon
    staten = {s.entity_id: s for s in hass.states.async_all("sensor")}
    assert len(staten) == 6
    net = next(s for s in staten.values() if s.attributes.get("unit_of_measurement") == "W" and s.state == "450")
    assert net.attributes["device_class"] == "power"
    afname = next(s for s in staten.values() if s.state == "12345.6")
    assert afname.attributes["state_class"] == "total_increasing"
    assert afname.attributes["bron"] == "slimme meter"


async def test_dezelfde_link_opnieuw_gevonden_werkt_alleen_het_adres_bij(hass):
    entry = MockConfigEntry(domain=DOMAIN, unique_id="link_a1b2c3d4e5f6", version=1, minor_version=3,
                            data={"soort": "link", "link_adres": "192.168.1.20", "link_id": "a1b2c3d4e5f6", "link_naam": "Meterkast"})
    entry.add_to_hass(hass)
    with patch(LEES, return_value=DATA):
        resultaat = await hass.config_entries.flow.async_init(DOMAIN, context={"source": config_entries.SOURCE_ZEROCONF}, data=GEVONDEN)
    assert resultaat["type"] is FlowResultType.ABORT
    assert resultaat["reason"] == "already_configured"
    assert entry.data["link_adres"] == "192.168.1.50"


async def test_meetwaarden_achter_het_wachtwoord(hass):
    async def lees(_hass, _adres, wachtwoord, _pad="/api/data"):
        if wachtwoord != "geheim":
            raise LinkFout("wachtwoord")
        return DATA

    with patch(LEES, side_effect=lees):
        resultaat = await hass.config_entries.flow.async_init(DOMAIN, context={"source": config_entries.SOURCE_ZEROCONF}, data=GEVONDEN)
        resultaat = await hass.config_entries.flow.async_configure(resultaat["flow_id"], {})
        assert resultaat["step_id"] == "link_wachtwoord"
        resultaat = await hass.config_entries.flow.async_configure(resultaat["flow_id"], {"link_wachtwoord": "fout"})
        assert resultaat["errors"] == {"base": "link_wachtwoord"}
        resultaat = await hass.config_entries.flow.async_configure(resultaat["flow_id"], {"link_wachtwoord": "geheim"})
        await hass.async_block_till_done()
    assert resultaat["type"] is FlowResultType.CREATE_ENTRY
    assert resultaat["data"]["link_wachtwoord"] == "geheim"


async def test_met_de_hand_toevoegen(hass):
    async def lees(_hass, _adres, _wachtwoord, pad="/api/data"):
        return {"id": "a1b2c3d4e5f6", "name": "Kelder", "fw": "2.14.0"} if pad == "/api/status" else DATA

    with patch(LEES, side_effect=lees):
        resultaat = await hass.config_entries.flow.async_init(DOMAIN, context={"source": config_entries.SOURCE_USER})
        assert resultaat["type"] is FlowResultType.MENU
        resultaat = await hass.config_entries.flow.async_configure(resultaat["flow_id"], {"next_step_id": "link"})
        resultaat = await hass.config_entries.flow.async_configure(resultaat["flow_id"], {"link_adres": "http://192.168.1.50/"})
        await hass.async_block_till_done()
    assert resultaat["type"] is FlowResultType.CREATE_ENTRY
    assert resultaat["title"] == "Kelder"
    assert resultaat["data"]["link_adres"] == "192.168.1.50"


async def test_niet_bereikbaar_bij_met_de_hand_toevoegen(hass):
    with patch(LEES, side_effect=LinkFout("niet_bereikbaar")):
        resultaat = await hass.config_entries.flow.async_init(DOMAIN, context={"source": config_entries.SOURCE_USER})
        resultaat = await hass.config_entries.flow.async_configure(resultaat["flow_id"], {"next_step_id": "link"})
        resultaat = await hass.config_entries.flow.async_configure(resultaat["flow_id"], {"link_adres": "192.168.1.99"})
    assert resultaat["type"] is FlowResultType.FORM
    assert resultaat["errors"] == {"base": "link_niet_bereikbaar"}


async def test_geen_instellingenmenu_en_geen_hub_voor_een_link(hass):
    entry = MockConfigEntry(domain=DOMAIN, unique_id="link_a1b2c3d4e5f6", version=1, minor_version=3,
                            data={"soort": "link", "link_adres": "192.168.1.50", "link_id": "a1b2c3d4e5f6", "link_naam": "Meterkast"})
    entry.add_to_hass(hass)
    with patch(LEES, return_value=DATA):
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
    assert entry.state is config_entries.ConfigEntryState.LOADED
    assert not entry.supports_options
    with patch(LEES, return_value=DATA):
        assert await hass.config_entries.async_unload(entry.entry_id)
    assert entry.state is config_entries.ConfigEntryState.NOT_LOADED


async def test_later_gemeten_waarden_komen_erbij(hass):
    entry = MockConfigEntry(domain=DOMAIN, unique_id="link_a1b2c3d4e5f6", version=1, minor_version=3,
                            data={"soort": "link", "link_adres": "192.168.1.50", "link_id": "a1b2c3d4e5f6", "link_naam": "Meterkast"})
    entry.add_to_hass(hass)
    with patch(LEES, return_value={"valid": True, "grid": 100}):
        await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
    assert len(hass.states.async_all("sensor")) == 1
    with patch(LEES, return_value={"valid": True, "grid": 100, "gas_total": 1234.567}):
        await entry.runtime_data.async_refresh()
        await hass.async_block_till_done()
    assert len(hass.states.async_all("sensor")) == 2


async def test_de_rest_van_de_slimme_meter_uit_de_status(hass):
    """Tarief, standen per tarief, water, capaciteitstarief en storingen: alleen wat de meter meldt, zonder serienummer."""
    p1 = {"type": "dsmr", "ok": True, "age": 1, "meter": "E0000000000000000", "tariff": 2,
          "t1_imp": 6000.123, "t2_imp": 6345.477, "t1_exp": 1000.5, "t2_exp": 1345.1,
          "failures": 4, "longFailures": 1, "sags": 2, "swells": 0}

    async def lees(hass, adres, wachtwoord, pad="/api/data"):
        return {"fw": "2.26.1", "p1": dict(p1)} if pad == "/api/status" else DATA

    entry = MockConfigEntry(domain=DOMAIN, unique_id="link_a1b2c3d4e5f6", version=1, minor_version=3,
                            data={"soort": "link", "link_adres": "192.168.1.50", "link_id": "a1b2c3d4e5f6", "link_naam": "Meterkast"})
    entry.add_to_hass(hass)
    with patch(LEES, side_effect=lees):
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()

    register = er.async_get(hass)

    def sensor(sleutel):
        entity_id = register.async_get_entity_id("sensor", DOMAIN, f"link_a1b2c3d4e5f6_{sleutel}")
        return entity_id and hass.states.get(entity_id)

    toestanden = {s.entity_id: s for s in hass.states.async_all("sensor")}
    assert sensor("tariff").state == "normaal"
    assert sensor("t1_imp").state == "6000.123"
    assert sensor("t2_exp").attributes["device_class"] == "energy"
    assert sensor("longFailures").state == "1"
    assert register.async_get(sensor("sags").entity_id).entity_category is EntityCategory.DIAGNOSTIC
    assert not sensor("water")          # geen watermeter
    assert not sensor("maandpiek")      # geen capaciteitstarief
    assert len(toestanden) == len([k for k in DATA if k not in ("valid", "meter", "pv")]) + 9
    assert "E0000000000000000" not in str([s.as_dict() for s in toestanden.values()])

    # Stuurt de meter geen verse telegrammen meer, dan zijn de meterwaarden niet beschikbaar
    p1["ok"] = False
    coordinator = entry.runtime_data
    coordinator._meter_tijd = 0
    with patch(LEES, side_effect=lees):
        await coordinator.async_refresh()
        await hass.async_block_till_done()
    assert sensor("tariff").state == "unavailable"
    assert sensor("grid").state == "450"
