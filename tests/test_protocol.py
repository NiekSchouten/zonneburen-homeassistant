"""Het protocol moet precies spreken wat de server en de webapp van de hub verwachten."""

import importlib.util
import json
import pathlib
import sys
from datetime import date

import pytest

# Rechtstreeks laden: dit bestand heeft geen Home Assistant nodig, de rest van de integratie wel.
_pad = pathlib.Path(__file__).parents[1] / "custom_components" / "zonneburen" / "protocol.py"
_spec = importlib.util.spec_from_file_location("protocol", _pad)
p = importlib.util.module_from_spec(_spec)
sys.modules["protocol"] = p
_spec.loader.exec_module(p)

ADRES = "De Kreekrug 9"


def test_telemetrie_heeft_de_velden_van_de_server():
    bericht = p.bouw_telemetrie(ADRES, "ha-0123456789abcdef", "ha-0.1.0", {"afname": 900, "terug": 0},
                                54.4, 0.123456, {p.ROL_BOILER: 2000, p.ROL_LICHT: 60}, False)
    assert bericht["hardware_token"] == ADRES
    assert bericht["hub_id"] == "ha-0123456789abcdef"
    assert bericht["netto_p1_watt"] == 900
    assert bericht["accu_soc"] == 54
    assert bericht["beursprijs"] == 0.1235
    assert bericht["p2p_meters"] == {"boiler_watt": 2000, "ev_laadpaal_watt": 0, "airco_watt": 0,
                                     "overige_stekkers_watt": 60, "totaal_actief_p2p_watt": 2060}
    assert bericht["statussen"]["ev_ingeplugd"] is None


def test_telemetrie_met_het_vermogen_per_apparaat():
    # Alles wat draait, niet alleen op wijkstroom: zo laat de server de apparaten uit het plan weg uit het basisverbruik.
    bericht = p.bouw_telemetrie(ADRES, "x", "v", {"afname": 3300, "terug": 0}, None, None, {}, False, [[0, 2300], [2, 0]])
    assert bericht["apparaten_w"] == [[0, 2300], [2, 0]]
    assert bericht["p2p_meters"]["totaal_actief_p2p_watt"] == 0      # de verrekening blijft alleen wijkstroom
    assert "apparaten_w" not in p.bouw_telemetrie(ADRES, "x", "v", {"afname": 0, "terug": 0}, None, None, {}, False)


def test_zonder_batterij_en_prijs_stuurt_hij_null():
    bericht = p.bouw_telemetrie(ADRES, "x", "v", {"afname": 0, "terug": 300}, None, None, {}, True)
    assert bericht["accu_soc"] is None and bericht["beursprijs"] is None
    assert bericht["netto_p1_watt"] == -300


@pytest.mark.parametrize("payload,verwacht", [
    ('{"adres": "de kreekrug 9 ", "commando": "surplus_start", "vraag_toestemming": false}', ("surplus_start", False)),
    ('{"adres": "De Kreekrug 9", "commando": "surplus_stop"}', ("surplus_stop", True)),
    ('{"adres": "De Kreekrug 11", "commando": "surplus_start"}', None),
    ('{"adres": "De Kreekrug 9"}', None),
    ("kapot", None),
    ("[]", None),
])
def test_alleen_commandos_voor_dit_huis(payload, verwacht):
    assert p.lees_commando(payload, ADRES) == verwacht


def test_opdracht_moet_vers_zijn():
    vers = json.dumps({"id": "abc", "actie": "kijk", "ts": 1000})
    assert p.lees_opdracht(vers, nu=1100)["actie"] == "kijk"
    assert p.lees_opdracht(vers, nu=1121) is None
    assert p.lees_opdracht('{"id": "abc", "actie": "kijk"}', nu=1000) is None


def test_alleen_lezen_mag_zonder_bediening():
    assert not p.vraagt_bediening("kijk")
    assert not p.vraagt_bediening("gegevens")
    assert p.vraagt_bediening("modus")
    assert p.vraagt_bediening("instellingen")


def test_antwoord_zoals_de_hub():
    assert json.loads(p.bouw_antwoord("abc", None, {"x": 1})) == {"id": "abc", "ok": True, "data": {"x": 1}}
    assert json.loads(p.bouw_antwoord("abc", "kapot", None)) == {"id": "abc", "ok": False, "fout": "kapot"}


def test_prijs_van_het_huidige_kwartier():
    bericht = {"t0": 1000, "span": 900, "p": [0.1, 0.2, None]}
    assert p.prijs_nu(bericht, 1000) == 0.1
    assert p.prijs_nu(bericht, 1900) == 0.2
    assert p.prijs_nu(bericht, 2800) is None
    assert p.prijs_nu(bericht, 999) is None
    assert p.prijs_nu(None, 1000) is None


@pytest.mark.parametrize("entiteit,eenheid,soort", [
    ("switch.boiler", None, 1), ("climate.woonkamer", "°C", 1), ("light.keuken", None, 1),
    ("sensor.p1", "W", 2), ("sensor.batterij", "%", 2), ("sensor.temp", "°C", 0), ("weather.thuis", None, 0),
    ("number.batterij_vermogen", "W", 3), ("select.batterij_stand", None, 3),
])
def test_entiteiten_zoals_op_de_hub(entiteit, eenheid, soort):
    assert p.entiteit_soort(entiteit, eenheid) == soort


def test_altijd_32_apparaatplekken():
    apparaten = p.normaliseer_apparaten([{"enabled": True, "name": "Boiler", "type": 6, "host": "switch.boiler", "watts": "veel"}])
    assert len(apparaten) == 32
    assert apparaten[0]["host"] == "switch.boiler" and apparaten[0]["watts"] == 2000
    assert not apparaten[1]["enabled"] and apparaten[1]["name"] == ""


def test_minuutgemiddelde_en_geen_valse_nul():
    m = p.MinuutGemiddelde()
    for w in (1000, -500, 400):
        m.voeg_toe(w, nu=10)
    assert m.neem(nu=60) == {"afname": 467, "terug": 167}
    assert m.neem(nu=100) == {"afname": 400, "terug": 0}  # vorige meting is nog vers
    assert m.neem(nu=200) is None


def test_dagtotalen_tellen_kwh_en_slaan_gaten_over():
    d = p.Dagtotalen()
    dag = date(2026, 11, 2)
    d.voeg_toe(dag, 0, pv=2000, load=500, net=-1500, bat=None)
    d.voeg_toe(dag, 3600, pv=2000, load=500, net=-1500, bat=None)   # een gat van een uur telt niet
    d.voeg_toe(dag, 3660, pv=3600, load=600, net=-3000, bat=-1000)
    vandaag = d.vandaag(dag)
    assert round(vandaag["pv"], 3) == 0.06 and round(vandaag["exp"], 3) == 0.05 and round(vandaag["chg"], 4) == 0.0167
    assert d.als_json(30)["days"][0]["date"] == 20261102


def test_andere_hub_op_hetzelfde_adres():
    esp = json.dumps({"hardware_token": ADRES, "hub_id": "a4cb8fd53618"})
    assert p.andere_hub(esp, ADRES, "ha-0123456789abcdef") == "a4cb8fd53618"
    assert p.andere_hub(esp, ADRES, "a4cb8fd53618") is None
    assert p.andere_hub(json.dumps({"hardware_token": ADRES}), ADRES, "ha-x") == "blueprint"
    assert p.andere_hub(json.dumps({"hardware_token": "Ander huis", "hub_id": "x"}), ADRES, "ha-x") is None


def test_dagen_uit_uurgemiddelden():
    uren = [(0.0, {"net": -1000, "pv": 3000}), (3600.0, {"net": 500, "pv": 0, "bat": 200}), (90000.0, {"pv": 1000})]
    dagen = p.uren_naar_dagen(uren, lambda t: "20261101" if t < 86400 else "20261102")
    assert dagen["20261101"] == {"pv": 3.0, "load": 2.7, "imp": 0.5, "exp": 1.0, "chg": 0.0, "dis": 0.2}
    assert dagen["20261102"]["pv"] == 1.0 and dagen["20261102"]["load"] == 0.0


def test_aanvullen_houdt_per_veld_het_hoogste():
    d = p.Dagtotalen()
    d.dagen["20261102"] = {"pv": 1.5, "load": 0.2, "imp": 0, "exp": 0, "chg": 0, "dis": 0}
    d.vul_aan({"20261102": {"pv": 1.0, "load": 4.0}, "20261101": {"pv": 9.0}})
    assert d.dagen["20261102"]["pv"] == 1.5 and d.dagen["20261102"]["load"] == 4.0
    assert d.dagen["20261101"]["pv"] == 9.0


def test_vakken_uit_vijf_minuten():
    vakken = p.vijf_minuten_naar_vakken([(600.0, {"net": 100.4, "pv": 900})])
    assert vakken == [{"t": 900, "pv": 900, "load": 1000, "grid": 100, "bat": None, "soc": None, "price": None}]


def test_apparaat_id_is_herkenbaar_en_vast():
    assert p.apparaat_id("abc") == p.apparaat_id("abc")
    assert p.apparaat_id("abc").startswith("ha-") and len(p.apparaat_id("abc")) == 19


def test_alleen_gewone_apparaten_uit_home_assistant():
    apparaten = p.normaliseer_apparaten([
        {"enabled": True, "name": "Voordeur", "type": 6, "host": "lock.voordeur"},
        {"enabled": True, "name": "Garage", "type": 6, "host": "cover.garagedeur", "powerEntity": "switch.iets"},
        {"enabled": True, "name": "Boiler", "type": 6, "host": "switch.boiler", "powerEntity": "sensor.boiler_vermogen"},
    ])
    assert apparaten[0]["host"] == "" and not apparaten[0]["enabled"]
    assert apparaten[1]["host"] == "" and apparaten[1]["powerEntity"] == ""
    assert apparaten[2]["host"] == "switch.boiler" and apparaten[2]["powerEntity"] == "sensor.boiler_vermogen"
    assert not p.mag_schakelen("alarm_control_panel.huis") and not p.mag_schakelen("script.alles_open")
    assert p.mag_schakelen("climate.woonkamer")


def _schema(**extra):
    return {"v": 1, "planId": "p1", "gemaakt": 1000, "geldigTot": 1000 + 2 * 900, "t0": 1000, "stap": 900, "sturen": False,
            "kolommen": ["stand", "prijsIn", "prijsUit", "zonW", "verbruikW", "batW", "netW", "netDoelW", "socEind", "voorspeld"],
            "s": [["netladen", 0.21, 0.08, 0, 600, -2500, 3100, 3100, 40.5, 0], ["zelfverbruik", 0.3, 0.17, 1200, 500, 0, -700, None, 40.5, 1]],
            "lasten": [{"naam": "Boiler", "stand": "aanraden", "van": 1000, "tot": 1900, "apparaat": 0}],
            "verwacht": {"besparingBatterij": 1.2, "besparingSturen": 0.4}, **extra}


def test_schema_wordt_rijen_met_begintijd():
    schema = p.lees_schema(json.dumps(_schema()).encode())
    assert schema["sturen"] is False and schema["plan_id"] == "p1"
    assert schema["rijen"][0] == [1000, "netladen", 0.21, 0.08, 0.0, 600.0, -2500.0, 3100.0, 3100.0, 40.5, False]
    assert schema["rijen"][1][0] == 1900 and schema["rijen"][1][8] is None and schema["rijen"][1][10] is True
    assert schema["lasten"] == [{"naam": "Boiler", "stand": "aanraden", "van": 1000, "tot": 1900, "i": 0}]
    assert schema["verwacht"]["besparingBatterij"] == 1.2


def test_schema_leeg_betekent_weg_en_kapot_wordt_genegeerd():
    assert p.lees_schema(b"") == {}
    assert p.lees_schema(b"geen json") is None
    assert p.lees_schema(json.dumps(_schema(stap=600)).encode()) is None
    assert p.lees_schema(json.dumps(_schema(s=[[42]])).encode()) is None


def test_schema_volgt_de_namen_van_de_kolommen():
    bericht = _schema(kolommen=["socEind", "stand"], s=[[55, "standby"]])
    rij = p.lees_schema(json.dumps(bericht).encode())["rijen"][0]
    assert rij[1] == "standby" and rij[9] == 55 and rij[2] is None


def test_wijk_neemt_alleen_bekende_velden_over():
    wijk = p.lees_wijk(json.dumps({"online": 3, "huizen": [{"adres": "A", "status": "deelt"}, "rommel"], "buurtbatterij": {"procent": 50},
                                   "geheim": "nee"}).encode())
    assert wijk == {"online": 3, "huizen": [{"adres": "A", "status": "deelt"}], "buurtbatterij": {"procent": 50}}


# ---------------------------------------------------------------- meerdere hubs per huis

def test_opdracht_met_aan_is_alleen_voor_die_hub():
    assert p.voor_mij({"id": "a", "actie": "modus"}, "ha-0123456789abcdef")
    assert p.voor_mij({"id": "a", "actie": "modus", "aan": "HA-0123456789ABCDEF"}, "ha-0123456789abcdef")
    assert not p.voor_mij({"id": "a", "actie": "modus", "aan": "zb-1020ba4df458"}, "ha-0123456789abcdef")
    assert p.voor_mij({"id": "a", "actie": "modus", "aan": ""}, "ha-0123456789abcdef")


def test_rollen_lezen():
    regelaar, hubs = p.lees_rollen(b'{"regelaar":"zb-1020ba4df458","meekijkers":["ha-0123456789abcdef"],"ts":1}')
    assert regelaar == "zb-1020ba4df458"
    assert hubs == {"zb-1020ba4df458", "ha-0123456789abcdef"}
    assert p.is_meekijker(regelaar, "ha-0123456789abcdef")
    assert not p.is_meekijker(regelaar, "zb-1020ba4df458")
    assert p.lees_rollen(b"") == ("", frozenset())
    assert not p.is_meekijker("", "ha-0123456789abcdef")
    assert p.lees_rollen(b"{kapot") is None
    assert p.lees_rollen(b'{"meekijkers":[]}') is None


def test_antwoord_zegt_van_welke_hub():
    assert json.loads(p.bouw_antwoord("x", None, None, "ha-0123456789abcdef"))["van"] == "ha-0123456789abcdef"
    assert "van" not in json.loads(p.bouw_antwoord("x", None, None))
