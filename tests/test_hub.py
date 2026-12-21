"""De hub in een echte Home Assistant, met een nagebootste broker."""

import json
import time
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry, async_mock_service

from custom_components.zonneburen import protocol
from custom_components.zonneburen.const import DOMAIN

ADRES = "De Kreekrug 9"
DATA = {"server": "https://zonopzwaagdijk.nl", "adres": ADRES, "apparaat_id": "ha-0123456789abcdef",
        "mqtt_host": "zonopzwaagdijk.nl", "mqtt_poort": 8883, "mqtt_gebruiker": "huis-abc", "mqtt_wachtwoord": "geheim"}
BOILER = {"enabled": True, "name": "Boiler", "role": 0, "type": 6, "host": "switch.boiler", "watts": 2000, "wijk": True}


@pytest.fixture
async def hub(hass):
    hass.states.async_set("sensor.p1", "-1500", {"unit_of_measurement": "W"})
    hass.states.async_set("sensor.zon", "2.5", {"unit_of_measurement": "kW"})
    hass.states.async_set("switch.boiler", "off", {"friendly_name": "Boiler"})
    hass.states.async_set("sensor.temperatuur", "20", {"unit_of_measurement": "°C"})

    verbinding = MagicMock(verbonden=True, async_stop=AsyncMock())
    entry = MockConfigEntry(domain=DOMAIN, data=DATA, unique_id=ADRES.lower(),
                            options={"net": "sensor.p1", "zon": "sensor.zon", "bediening": True, "wijk_automatisch": True,
                                     "apparaten": [BOILER]})
    entry.add_to_hass(hass)
    with patch("custom_components.zonneburen.hub.Verbinding", return_value=verbinding):
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
    hub = entry.runtime_data
    hub.verstuurd = lambda blad: [json.loads(c.args[1]) for c in verbinding.publiceer.call_args_list
                                  if c.args[0] == protocol.huis_topic(ADRES, blad)]
    yield hub
    await hass.config_entries.async_unload(entry.entry_id)


def opdracht(actie, **velden):
    return json.dumps({"id": f"id-{actie}", "actie": actie, "ts": int(time.time()), **velden}).encode()


async def test_live_en_telemetrie_uit_de_sensoren(hass, hub):
    hub._tik()
    assert hub.live["grid"] == -1500 and hub.live["pv"] == 2500 and hub.live["load"] == 1000
    assert hub.verstuurd("hub/live")[-1]["grid"] == -1500
    info = hub.verstuurd("hub/info")[-1]
    assert info["fw"].startswith("ha-") and info["soort"] == "homeassistant" and info["apparaten"]["loads"][0]["name"] == "Boiler"

    hub._stuur_telemetrie()
    telemetrie = hub.verstuurd("telemetrie")[-1]
    assert telemetrie["hardware_token"] == ADRES
    assert telemetrie["teruglevering_watt"] == 1500 and telemetrie["verbruik_watt"] == 0


async def test_apparatenlijst_komt_direct_uit_home_assistant(hass, hub):
    hub._bij_bericht(protocol.huis_topic(ADRES, "hub/opdracht"), opdracht("gegevens", soort="ha"))
    await hass.async_block_till_done()
    antwoord = hub.verstuurd("hub/antwoord")[-1]
    entiteiten = [e["e"] for e in antwoord["data"]["entiteiten"]]
    assert antwoord["ok"] and "switch.boiler" in entiteiten and "sensor.p1" in entiteiten
    assert "sensor.temperatuur" not in entiteiten


async def test_webapp_schakelt_een_apparaat(hass, hub):
    aan = async_mock_service(hass, "homeassistant", "turn_on")
    hub._bij_bericht(protocol.huis_topic(ADRES, "hub/opdracht"), opdracht("modus", i=0, modus="on"))
    await hass.async_block_till_done()
    assert aan[0].data["entity_id"] == "switch.boiler"
    assert hub.verstuurd("hub/antwoord")[-1] == {"id": "id-modus", "van": hub.hub_id, "ok": True}


async def test_wijkcommando_zet_de_boiler_aan_en_bevestigt(hass, hub):
    aan = async_mock_service(hass, "homeassistant", "turn_on")
    hub._bij_bericht(protocol.TOPIC_SCHAKELEN, json.dumps({"adres": ADRES, "commando": "surplus_start"}).encode())
    await hass.async_block_till_done()
    assert hub.wijk_actief and aan[0].data["entity_id"] == "switch.boiler"
    assert hub.verstuurd("ack")[-1]["resultaat"] == "uitgevoerd"

    hub._bij_bericht(protocol.TOPIC_SCHAKELEN, json.dumps({"adres": "Ander huis", "commando": "surplus_stop"}).encode())
    await hass.async_block_till_done()
    assert hub.wijk_actief


async def test_instellingen_uit_de_webapp(hass, hub):
    hub._bij_bericht(protocol.huis_topic(ADRES, "hub/opdracht"), opdracht("gegevens", soort="instellingen"))
    await hass.async_block_till_done()
    instellingen = hub.verstuurd("hub/antwoord")[-1]["data"]
    assert instellingen["source"] == "ha" and instellingen["haEntGrid"] == "sensor.p1" and len(instellingen["loads"]) == 32

    instellingen["loads"][1] = {**BOILER, "name": "Lamp", "host": "light.keuken", "role": 4}
    hub._bij_bericht(protocol.huis_topic(ADRES, "hub/opdracht"),
                     opdracht("instellingen", waarden={"loads": instellingen["loads"], "pvPeakW": 4000}))
    await hass.async_block_till_done()
    assert hub.verstuurd("hub/antwoord")[-1]["ok"]
    assert hub.entry.options["apparaten"][1]["host"] == "light.keuken"
    assert hub.entry.options["overig"]["pvPeakW"] == 4000

    hub._bij_bericht(protocol.huis_topic(ADRES, "hub/opdracht"), opdracht("instellingen", waarden={"smHost": "192.168.1.5"}))
    await hass.async_block_till_done()
    assert not hub.verstuurd("hub/antwoord")[-1]["ok"]


async def test_meldt_een_tweede_hub_op_hetzelfde_adres(hass, hub):
    hub._tik()
    hub._stuur_telemetrie()
    eigen = hub.verbinding.publiceer.call_args_list[-1].args[1]
    hub._bij_bericht(protocol.huis_topic(ADRES, "telemetrie"), eigen.encode())
    assert hub.andere_hub is None

    hub._bij_bericht(protocol.huis_topic(ADRES, "telemetrie"),
                     json.dumps({"hardware_token": ADRES, "hub_id": "a4cb8fd53618"}).encode())
    await hass.async_block_till_done()
    assert hub.andere_hub == "a4cb8fd53618"
    assert "Zonneburen Link" in hub.logboek[0]["m"]


async def test_historie_uit_home_assistant(hass, hub):
    nu = time.time()
    uren = [(nu - 86400 * 3, {"net": 400, "pv": 2000})]
    vijf = [(nu - 3600, {"net": -800, "pv": 1500})]
    with patch("custom_components.zonneburen.hub.historie.lees", side_effect=[uren, vijf]):
        await hub.vul_historie_aan()
    assert max(d["pv"] for d in hub.dagen.dagen.values()) == 2.0
    assert hub.vakken[0]["grid"] == -800 and hub.vakken[0]["load"] == 700

    hub._bij_bericht(protocol.huis_topic(ADRES, "hub/opdracht"), opdracht("gegevens", soort="uren", n=48))
    await hass.async_block_till_done()
    assert hub.verstuurd("hub/antwoord")[-1]["data"]["pv"][0] == 1500


async def test_zonder_bediening_alleen_lezen(hass, hub):
    hass.config_entries.async_update_entry(hub.entry, options={**hub.entry.options, "bediening": False})
    hub._bij_bericht(protocol.huis_topic(ADRES, "hub/opdracht"), opdracht("modus", i=0, modus="on"))
    await hass.async_block_till_done()
    assert not hub.verstuurd("hub/antwoord")[-1]["ok"]


async def test_energieplan_instellen_vanuit_de_webapp(hass, hub):
    hub._bij_bericht(protocol.huis_topic(ADRES, "hub/opdracht"), opdracht("gegevens", soort="instellingen"))
    await hass.async_block_till_done()
    instellingen = hub.verstuurd("hub/antwoord")[-1]["data"]
    assert instellingen["emsEnabled"] is False and instellingen["haEntBatSet"] == "" and instellingen["bediening"] is True

    hub._bij_bericht(protocol.huis_topic(ADRES, "hub/opdracht"), opdracht("instellingen", waarden={
        "emsEnabled": True, "haEntBatSet": "number.batterij", "emsMaxLaadW": 2500, "mainFuseA": 25, "ruleWijkAuto": False}))
    await hass.async_block_till_done()
    assert hub.verstuurd("hub/antwoord")[-1]["ok"]
    assert hub.entry.options["ems_aan"] is True and hub.entry.options["ems_vermogen"] == "number.batterij"
    assert hub.entry.options["ems_max_laad_w"] == 2500 and hub.entry.options["wijk_automatisch"] is False

    # Bediening op afstand gaat alleen in Home Assistant zelf; onzin wordt geweigerd.
    for waarden in ({"bediening": False}, {"emsMaxLaadW": "veel"}, {"emsEnabled": "ja"}):
        hub._bij_bericht(protocol.huis_topic(ADRES, "hub/opdracht"), opdracht("instellingen", waarden=waarden))
        await hass.async_block_till_done()
        assert not hub.verstuurd("hub/antwoord")[-1]["ok"]
    assert hub.entry.options["bediening"] is True


async def test_instelbare_entiteiten_in_de_lijst(hass, hub):
    hass.states.async_set("number.batterij", "0", {"unit_of_measurement": "W", "friendly_name": "Batterij vermogen"})
    hub._bij_bericht(protocol.huis_topic(ADRES, "hub/opdracht"), opdracht("gegevens", soort="ha"))
    await hass.async_block_till_done()
    entiteiten = [e["e"] for e in hub.verstuurd("hub/antwoord")[-1]["data"]["entiteiten"]]
    assert "number.batterij" in entiteiten


def _plan_met(lasten, apparaten=()):
    import pathlib
    voorbeeld = json.loads((pathlib.Path(__file__).parent / "plan_voorbeeld.json").read_text(encoding="utf-8"))
    verschuiving = int(time.time()) // 900 * 900 - voorbeeld["t0"]
    for veld in ("gemaakt", "geldigTot", "t0"):
        voorbeeld[veld] += verschuiving
    t0 = voorbeeld["t0"]
    voorbeeld["lasten"] = [{**l, "van": t0 + l["van"], "tot": t0 + l["tot"]} for l in lasten]
    voorbeeld["apparaten"] = list(apparaten)
    return json.dumps(voorbeeld).encode()


async def test_energieplan_zet_de_boiler_aan_in_zijn_blok(hass, hub):
    aan = async_mock_service(hass, "homeassistant", "turn_on")
    hass.config_entries.async_update_entry(hub.entry, options={**hub.entry.options, "ems_aan": True})
    hub._tik()  # eerste tik: niets veranderen aan wat er nu staat
    hub._verwerk(protocol.huis_topic(ADRES, "hub/plan"),
                 _plan_met([{"id": "boiler", "stand": "aan", "maxW": 2000, "van": 0, "tot": 1800, "apparaat": 0, "actie": "aan"}],
                           [{"i": 0, "rust": "uit"}]))
    hub._tik()
    await hass.async_block_till_done()

    assert aan and aan[-1].data["entity_id"] == "switch.boiler"
    assert hub._gewenst(0, hub._apparaten()[0]) == (True, "Energieplan")


async def test_energieplan_houdt_de_auto_uit_tot_het_beste_moment(hass, hub):
    hass.config_entries.async_update_entry(hub.entry, options={**hub.entry.options, "ems_aan": True})
    hub._verwerk(protocol.huis_topic(ADRES, "hub/plan"),
                 _plan_met([{"id": "ev", "stand": "laden", "maxW": 3700, "van": 7200, "tot": 9000, "apparaat": 0, "actie": "aan"}],
                           [{"i": 0, "rust": "uit"}]))

    assert hub._gewenst(0, hub._apparaten()[0]) == (False, "Energieplan: wacht op het beste moment")
    # Handmatig gaat altijd voor.
    hub.standen[0] = 1
    assert hub._gewenst(0, hub._apparaten()[0]) == (True, "Handmatig aan")


async def test_zonder_energieplan_uitvoeren_volgt_het_apparaat_het_plan_niet(hass, hub):
    hub._verwerk(protocol.huis_topic(ADRES, "hub/plan"),
                 _plan_met([{"id": "boiler", "stand": "aan", "maxW": 2000, "van": 0, "tot": 1800, "apparaat": 0, "actie": "aan"}]))

    assert hub._gewenst(0, hub._apparaten()[0])[1] == "Uit"


async def test_webapp_zet_de_temperatuur_van_een_thermostaat(hass, hub):
    hass.states.async_set("climate.woonkamer", "heat", {"temperature": 20, "current_temperature": 19.5, "min_temp": 7,
                                                        "max_temp": 30, "target_temp_step": 0.5, "friendly_name": "Woonkamer"})
    thermostaat = {"enabled": True, "name": "Woonkamer", "role": 2, "type": 6, "host": "climate.woonkamer", "watts": 1500}
    hass.config_entries.async_update_entry(hub.entry, options={**hub.entry.options, "apparaten": [BOILER, thermostaat]})
    instellen = async_mock_service(hass, "climate", "set_temperature")

    regel = next(r for r in hub._apparaten_json()["loads"] if r["i"] == 1)
    assert (regel["doel"], regel["temp"], regel["tmin"], regel["tmax"], regel["tstap"]) == (20, 19.5, 7, 30, 0.5)

    hub._bij_bericht(protocol.huis_topic(ADRES, "hub/opdracht"), opdracht("temperatuur", i=1, waarde=21.5))
    await hass.async_block_till_done()
    assert instellen[-1].data == {"entity_id": "climate.woonkamer", "temperature": 21.5}
    assert hub.verstuurd("hub/antwoord")[-1] == {"id": "id-temperatuur", "van": hub.hub_id, "ok": True}

    hub._bij_bericht(protocol.huis_topic(ADRES, "hub/opdracht"), opdracht("temperatuur", i=1, waarde=45))
    await hass.async_block_till_done()
    assert not hub.verstuurd("hub/antwoord")[-1]["ok"]

    # Een gewone schakelaar heeft geen temperatuur.
    hub._bij_bericht(protocol.huis_topic(ADRES, "hub/opdracht"), opdracht("temperatuur", i=0, waarde=20))
    await hass.async_block_till_done()
    assert "geen instelbare temperatuur" in hub.verstuurd("hub/antwoord")[-1]["fout"]


async def test_live_stuurt_vermogen_per_apparaat_als_er_iemand_kijkt(hass, hub):
    hass.states.async_set("switch.boiler", "on", {"friendly_name": "Boiler"})
    hub._tik()
    assert "ap" not in hub.live
    hub._bij_bericht(protocol.huis_topic(ADRES, "hub/opdracht"), opdracht("kijk"))
    await hass.async_block_till_done()
    hub._tik()
    # Zonder vermogenssensor: niet live (alleen metingen), wel als schatting in de info.
    assert hub.live["ap"] == []
    regel = hub._apparaten_json()["loads"][0]
    assert regel["power"] == 2000 and regel["powerGeschat"]


async def test_info_meldt_of_apparaten_het_energieplan_volgen(hass, hub):
    assert hub.ems.info()["apparaten"] is False
    hass.config_entries.async_update_entry(hub.entry, options={**hub.entry.options, "ems_aan": True})
    assert hub.ems.info()["apparaten"] is True


async def test_info_meldt_of_het_huis_een_batterij_heeft(hass, hub):
    from custom_components.zonneburen import ems_core
    hub.ems.meting = None
    hub.ems.plan = None
    assert "batterij" not in hub.ems.info()
    hub.ems.plan = ems_core.Plan("p", 0, 0, 0, 900, [])
    assert hub.ems.info()["batterij"] is False
    hub.ems.plan = ems_core.Plan("p", 0, 0, 0, 900, [], max_laad_w=3000, max_ontlaad_w=3000)
    assert hub.ems.info()["batterij"] is True
    hub.ems.plan = ems_core.Plan("p", 0, 0, 0, 900, [])
    hub.ems.meting = ems_core.Meting(net_w=200, bat_w=None, soc=55)
    assert hub.ems.info()["batterij"] is True


async def test_webapp_kan_geen_slot_of_alarm_aanwijzen(hass, hub):
    assert "number" in hub._zet_instellingen({"haEntBatSet": "lock.voordeur"})
    assert "sensor" in hub._zet_instellingen({"haEntGrid": "alarm_control_panel.huis"})
    assert hub._zet_instellingen({"haEntGrid": "sensor.p1"}) is None


async def test_schakel_weigert_een_slot_ook_als_het_in_de_opties_staat(hass, hub):
    open_ = async_mock_service(hass, "homeassistant", "turn_on")
    assert await hub._schakel({"host": "lock.voordeur", "name": "Voordeur", "boostTemp": 0, "normalTemp": 0}, True) is False
    assert not open_


async def test_sensor_per_apparaat_met_zijn_volgende_blok(hass, hub):
    from homeassistant.helpers import entity_registry as er

    hub._verwerk(protocol.huis_topic(ADRES, "hub/plan"),
                 _plan_met([{"id": "boiler", "stand": "aanraden", "maxW": 2000, "van": 3600, "tot": 5400, "apparaat": 0,
                             "actie": "aan", "reden": "voorverwarmen"}], [{"i": 0, "rust": "uit"}]))
    await hass.async_block_till_done()

    register = er.async_get(hass)
    staat = hass.states.get(register.async_get_entity_id("sensor", DOMAIN, f"{hub.hub_id}_plan_apparaat_0"))
    assert staat is not None and staat.state.startswith("Voorverwarmen ")
    assert staat.attributes["blokken"][0]["naam"] == "Boiler"
    plan = hass.states.get(register.async_get_entity_id("sensor", DOMAIN, f"{hub.hub_id}_energieplan"))
    assert plan.attributes["apparaatblokken"][0]["naam"] == "Boiler"


async def test_kaarten_en_paneel_zonder_frontend_geen_fout(hass, hub):
    # In de tests draait geen frontend: dan registreert de integratie niets en gaat alles gewoon door.
    from custom_components.zonneburen import paneel

    await paneel.registreer(hass)
    assert not hass.data.get("zonneburen_frontend")


async def test_net_uit_afname_en_teruglevering_apart(hass, hub):
    """Een DSMR-meter: afname en teruglevering in twee sensoren, allebei positief."""
    hass.states.async_set("sensor.afname", "0.2", {"unit_of_measurement": "kW"})
    hass.states.async_set("sensor.terug", "1.7", {"unit_of_measurement": "kW"})
    hass.config_entries.async_update_entry(hub.entry, options={**hub.entry.options, "net": "sensor.afname", "net_terug": "sensor.terug"})
    assert hub.net_w() == -1500

    hass.states.async_set("sensor.terug", "unavailable")
    assert hub.net_w() is None


LAMP = {"enabled": True, "name": "Keukenlamp", "role": protocol.ROL_LICHT, "type": 6, "host": "light.keuken", "watts": 60, "wijk": True}


async def _met_lamp(hass, hub, **lamp):
    hass.states.async_set("light.keuken", "on", {"friendly_name": "Keukenlamp"})
    hass.config_entries.async_update_entry(hub.entry, options={**hub.entry.options, "apparaten": [BOILER, {**LAMP, **lamp}]})
    await hass.async_block_till_done()


async def test_een_lamp_koppelen_zet_hem_niet_uit(hass, hub):
    uit = async_mock_service(hass, "homeassistant", "turn_off")
    hub._zet_instellingen({"loads": [BOILER, LAMP]})
    await hass.async_block_till_done()
    hass.states.async_set("light.keuken", "on")
    hub._tik()
    await hass.async_block_till_done()
    assert not uit


async def test_lamp_doet_niet_mee_met_wijk_plan_of_noodstop(hass, hub):
    await _met_lamp(hass, hub)
    aan = async_mock_service(hass, "homeassistant", "turn_on")
    uit = async_mock_service(hass, "homeassistant", "turn_off")
    hub._bij_bericht(protocol.TOPIC_SCHAKELEN, json.dumps({"adres": ADRES, "commando": "surplus_start"}).encode())
    await hass.async_block_till_done()
    await hub._zet_noodstop(True)
    await hub._zet_noodstop(False)
    await hass.async_block_till_done()
    assert all(c.data["entity_id"] == "switch.boiler" for c in aan + uit)
    assert hub._gewenst(1, hub._apparaten()[1]) == (True, "Op verzoek")


async def test_lamp_schakelen_is_een_enkele_opdracht(hass, hub):
    await _met_lamp(hass, hub)
    aan = async_mock_service(hass, "homeassistant", "turn_on")
    hub._bij_bericht(protocol.huis_topic(ADRES, "hub/opdracht"), opdracht("modus", i=1, modus="on"))
    await hass.async_block_till_done()
    assert [c.data["entity_id"] for c in aan] == ["light.keuken"] and hub.standen[1] == 0

    # Daarna zet de bewoner hem met de muurschakelaar uit, en schakelt de boiler: de lamp blijft uit.
    hass.states.async_set("light.keuken", "off")
    hub._bij_bericht(protocol.huis_topic(ADRES, "hub/opdracht"), opdracht("modus", i=0, modus="on"))
    await hass.async_block_till_done()
    assert [c.data["entity_id"] for c in aan] == ["light.keuken", "switch.boiler"]


async def test_light_entiteit_telt_als_lamp_ook_met_een_andere_rol(hass, hub):
    await _met_lamp(hass, hub, role=protocol.ROL_ANDERS)
    uit = async_mock_service(hass, "homeassistant", "turn_off")
    await hub._zet_noodstop(True)
    await hass.async_block_till_done()
    assert all(c.data["entity_id"] != "light.keuken" for c in uit)


async def test_een_ander_apparaat_bedienen_zet_de_rest_niet_terug(hass, hub):
    hass.states.async_set("switch.tv", "on")
    tv = {**BOILER, "name": "Tv", "host": "switch.tv", "role": protocol.ROL_ANDERS}
    hass.config_entries.async_update_entry(hub.entry, options={**hub.entry.options, "apparaten": [BOILER, tv]})
    await hass.async_block_till_done()
    hub._zet_instellingen({"loads": [BOILER, tv]})
    await hass.async_block_till_done()
    uit = async_mock_service(hass, "homeassistant", "turn_off")
    async_mock_service(hass, "homeassistant", "turn_on")
    hub._bij_bericht(protocol.huis_topic(ADRES, "hub/opdracht"), opdracht("modus", i=0, modus="on"))
    await hass.async_block_till_done()
    assert not uit


async def test_schema_en_wijk_komen_in_de_sensoren(hass, hub):
    schema = {"v": 1, "planId": "p1", "gemaakt": int(time.time()), "geldigTot": int(time.time()) // 900 * 900 + 7200,
              "t0": int(time.time()) // 900 * 900, "stap": 900, "sturen": False,
              "kolommen": ["stand", "prijsIn", "prijsUit", "zonW", "verbruikW", "batW", "netW", "netDoelW", "socEind"],
              "s": [["netladen", 0.2, 0.1, 0, 500, -2000, 2500, 2500, 60]] * 8, "lasten": [], "verwacht": {"besparingBatterij": 0.9}}
    hub._verwerk(protocol.huis_topic(ADRES, "hub/planweergave"), json.dumps(schema).encode())
    hub._verwerk(protocol.TOPIC_WIJK_ATTRIBUTEN, json.dumps({"online": 2, "huizen": [{"adres": ADRES, "status": "deelt"}],
                                                             "buurtbatterij": {"procent": 42, "aantal": 3}, "gedeeld_nu_watt": 800}).encode())
    await hass.async_block_till_done()

    plan = next(s for s in hass.states.async_all("sensor") if s.attributes.get("zonneburen") == "energieplan")
    assert plan.state == "Goedkoop bijladen van het net"
    assert plan.attributes["advies"] is True and len(plan.attributes["schema"]) >= 7
    assert plan.attributes["kwartieren"][0][1] == "netladen"
    wijk = next(s for s in hass.states.async_all("sensor") if s.attributes.get("zonneburen") == "wijk")
    assert wijk.attributes["mijn_adres"] == ADRES and wijk.attributes["huizen"][0]["status"] == "deelt"
    bb = next(s for s in hass.states.async_all("sensor") if s.attributes.get("zonneburen") == "buurtbatterij")
    assert bb.state == "42" and bb.attributes["gedeeld_nu_watt"] == 800


async def test_net_valt_terug_op_de_reserve(hass, hub):
    """De netsensor (Deye) geeft geen waarde: dan de reserve (P1), en net_bron zegt dat."""
    hass.states.async_set("sensor.deye_net", "650", {"unit_of_measurement": "W"})
    hass.states.async_set("sensor.p1", "640", {"unit_of_measurement": "W"})
    hass.config_entries.async_update_entry(hub.entry, options={**hub.entry.options, "net": "sensor.deye_net", "net_reserve": "sensor.p1"})
    assert hub.net_w() == 650 and hub.net_bron == "net"

    hass.states.async_set("sensor.deye_net", "unavailable")
    assert hub.net_w() == 640 and hub.net_bron == "reserve"
    assert "reserve" in hub.ems.info()["waarschuwing"]

    hass.states.async_set("sensor.p1", "unavailable")
    assert hub.net_w() is None and hub.net_bron is None
