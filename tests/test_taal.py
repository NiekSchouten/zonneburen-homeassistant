"""Het energieplan in gewone taal en vragen erover, via het taalmodel op de server (nagebootst)."""

import asyncio
import json
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from homeassistant.exceptions import HomeAssistantError
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.zonneburen import protocol
from custom_components.zonneburen.const import DOMAIN

ADRES = "De Kreekrug 9"
DATA = {"server": "https://zonopzwaagdijk.nl", "adres": ADRES, "apparaat_id": "ha-0123456789abcdef",
        "mqtt_host": "zonopzwaagdijk.nl", "mqtt_poort": 8883, "mqtt_gebruiker": "huis-abc", "mqtt_wachtwoord": "geheim"}


@pytest.fixture
async def hub(hass):
    hass.states.async_set("sensor.p1", "300", {"unit_of_measurement": "W"})
    verbinding = MagicMock(verbonden=True, async_stop=AsyncMock())
    entry = MockConfigEntry(domain=DOMAIN, data=DATA, unique_id=ADRES.lower(), options={"net": "sensor.p1", "bediening": True})
    entry.add_to_hass(hass)
    with patch("custom_components.zonneburen.hub.Verbinding", return_value=verbinding):
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
    hub = entry.runtime_data
    hub.verzoeken = lambda: [json.loads(c.args[1]) for c in verbinding.publiceer.call_args_list
                             if c.args[0] == protocol.huis_topic(ADRES, "hub/taal")]
    yield hub
    await hass.config_entries.async_unload(entry.entry_id)


async def antwoord_van_server(hass, hub, **velden):
    """Wacht op het volgende verzoek van de integratie en antwoord zoals de server (HubTaalService)."""
    beantwoord = hub.__dict__.setdefault("beantwoord", set())
    open_ = []
    for _ in range(200):
        await asyncio.sleep(0)
        if open_ := [v for v in hub.verzoeken() if v["id"] not in beantwoord]:
            break
    assert open_, "de integratie vroeg niets"
    verzoek = open_[0]
    beantwoord.add(verzoek["id"])
    hub._verwerk(protocol.huis_topic(ADRES, "hub/taalantwoord"), json.dumps({"id": verzoek["id"], **velden}).encode())
    # Niet op alle taken wachten: de schakelaar wacht daarna zelf nog op de uitleg.
    for _ in range(20):
        await asyncio.sleep(0)
    return verzoek


def staat(hass, unique_id):
    from homeassistant.helpers import entity_registry as er

    entity_id = er.async_get(hass).async_get_entity_id(unique_id.split(":")[0], DOMAIN, unique_id.split(":")[1])
    return hass.states.get(entity_id)


async def test_vraag_via_het_tekstveld_komt_in_de_sensor(hass, hub):
    taak = hass.async_create_task(hub.taal.stel("Waarom laadt hij vannacht?"))
    verzoek = await antwoord_van_server(hass, hub, ok=True, aan=True, tekst="Om 02:00 is stroom het goedkoopst.", over=19)
    await taak
    assert verzoek["soort"] == "vraag" and verzoek["vraag"] == "Waarom laadt hij vannacht?" and verzoek["eerder"] == []
    antwoord = staat(hass, f"sensor:{hub.hub_id}_plan_antwoord")
    assert antwoord.state == "Om 02:00 is stroom het goedkoopst."
    assert antwoord.attributes["vraag"] == "Waarom laadt hij vannacht?" and antwoord.attributes["vragen_over_vandaag"] == 19

    # De volgende vraag krijgt het gesprek mee.
    taak = hass.async_create_task(hub.taal.stel("En morgen?"))
    verzoek = await antwoord_van_server(hass, hub, ok=True, aan=True, tekst="Morgen is er veel zon.", over=18)
    await taak
    assert [b["b"] for b in verzoek["eerder"]] == [True, False]


async def test_geen_antwoord_geeft_de_reden(hass, hub):
    taak = hass.async_create_task(hub.taal.stel("Hoe laat is het?"))
    await antwoord_van_server(hass, hub, ok=False, aan=True, reden="Je hebt vandaag al 20 vragen gesteld. Morgen kan het weer.")
    with pytest.raises(Exception, match="20 vragen"):
        await taak
    assert "20 vragen" in staat(hass, f"sensor:{hub.hub_id}_plan_antwoord").state


async def test_lege_vraag_en_zonder_verbinding(hass, hub):
    from custom_components.zonneburen.taal import TaalFout

    with pytest.raises(TaalFout):
        await hub.taal.stel("   ")
    hub.verbinding.verbonden = False
    with pytest.raises(TaalFout, match="Geen verbinding"):
        await hub.taal.stel("Waarom?")


async def test_dienst_geeft_het_antwoord_terug(hass, hub):
    taak = hass.async_create_task(hass.services.async_call(DOMAIN, "vraag_aan_plan", {"vraag": "Wat doet de batterij nu?"},
                                                           blocking=True, return_response=True))
    await antwoord_van_server(hass, hub, ok=True, aan=True, tekst="Hij laadt met zon.", over=10)
    assert await taak == {"antwoord": "Hij laadt met zon.", "over": 10}


async def test_schakelaar_zet_de_uitleg_aan_en_haalt_een_uitleg(hass, hub):
    schakelaar = staat(hass, f"switch:{hub.hub_id}_uitleg_gewone_taal")
    taak = hass.async_create_task(hass.services.async_call("switch", "turn_on", {"entity_id": schakelaar.entity_id}, blocking=True))
    verzoek = await antwoord_van_server(hass, hub, ok=True, aan=True, over=20)
    assert verzoek["soort"] == "aan"
    await antwoord_van_server(hass, hub, ok=True, aan=True, tekst="Vannacht laadt de batterij goedkoop bij.",
                              vast="Je batterij laadt om 02:00.", over=20)
    await taak
    assert staat(hass, f"switch:{hub.hub_id}_uitleg_gewone_taal").state == "on"
    uitleg = staat(hass, f"sensor:{hub.hub_id}_plan_uitleg")
    assert uitleg.state == "Vannacht laadt de batterij goedkoop bij." and uitleg.attributes["door_taalmodel"]


async def test_uitleg_uit_toont_de_vaste_zin(hass, hub):
    taak = hass.async_create_task(hub.taal.leg_uit())
    await antwoord_van_server(hass, hub, ok=False, aan=False, vast="Je batterij laadt om 02:00.",
                              reden="Zet ‘Uitleg in gewone taal’ aan om een uitleg door het taalmodel te krijgen.")
    await taak
    uitleg = staat(hass, f"sensor:{hub.hub_id}_plan_uitleg")
    assert uitleg.state == "Je batterij laadt om 02:00." and not uitleg.attributes["door_taalmodel"]
    assert "Uitleg in gewone taal" in uitleg.attributes["reden"]


async def test_lang_antwoord_past_in_de_toestand(hass, hub):
    taak = hass.async_create_task(hub.taal.stel("Leg alles uit"))
    await antwoord_van_server(hass, hub, ok=True, aan=True, tekst="x" * 600, over=5)
    await taak
    antwoord = staat(hass, f"sensor:{hub.hub_id}_plan_antwoord")
    assert len(antwoord.state) <= 255 and len(antwoord.attributes["antwoord"]) == 600


async def test_tekstveld_geeft_een_fout_bij_geen_antwoord(hass, hub):
    veld = staat(hass, f"text:{hub.hub_id}_plan_vraag")
    taak = hass.async_create_task(hass.services.async_call("text", "set_value", {"entity_id": veld.entity_id, "value": "Waarom?"},
                                                           blocking=True))
    await antwoord_van_server(hass, hub, ok=False, aan=False, reden="Zet eerst ‘Uitleg in gewone taal door een taalmodel’ aan.")
    with pytest.raises(HomeAssistantError):
        await taak
