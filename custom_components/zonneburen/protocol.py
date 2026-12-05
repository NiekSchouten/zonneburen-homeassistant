"""Het Zonneburen-protocol: dezelfde berichten als de Zonneburen Link.

Bewust zonder Home Assistant, zodat dit los te testen is. De vorm volgt zb_protocol.cpp in de
firmware en de ZonneburenIncomingDto van de server; wijkt hij af, dan ziet de webapp de integratie
niet meer als hub.
"""

from __future__ import annotations

import hashlib
import json
import time
from dataclasses import dataclass, field
from datetime import date

TOPIC_SCHAKELEN = "zonneburen/schakelen"
TOPIC_NOODSTOP = "zonneburen/noodstop"
TOPIC_WEEKRAPPORT = "zonneburen/weekrapport"
TOPIC_WIJK_STATUS = "zonneburen/wijk/status"
TOPIC_PRIJZEN = "zonneburen/wijk/prijzen"
# De wijk-sensor van de server: de huizen die zichtbaar willen zijn, de ranglijst en de buurtbatterij.
TOPIC_WIJK_ATTRIBUTEN = "zonneburen/wijk/attributen"
HUIS = "zonneburen/huis/"
STATUS = "zonneburen/status/"

# Een opdracht van de webapp is 2 minuten geldig, net als op de hub.
MAX_OPDRACHT_LEEFTIJD = 120
MAX_APPARATEN = 32

ROL_BOILER, ROL_LAADPAAL, ROL_AIRCO, ROL_ANDERS, ROL_LICHT = 0, 1, 2, 3, 4
SOORT_HOME_ASSISTANT = 6

STUURBARE_DOMEINEN = ("switch", "light", "input_boolean", "fan", "climate", "water_heater")
# Om een batterij mee te sturen voor het energieplan: een vermogen of een stand.
INSTELBARE_DOMEINEN = ("number", "input_number", "select", "input_select")


def huis_topic(adres: str, blad: str) -> str:
    return f"{HUIS}{adres}/{blad}"


def status_topic(adres: str) -> str:
    return f"{STATUS}{adres}"


def zelfde_adres(a: str | None, b: str | None) -> bool:
    """Hoofdletterongevoelig, spaties rond de waarde tellen niet (zoals zbTokenEquals)."""
    return a is not None and b is not None and a.strip().lower() == b.strip().lower()


def apparaat_id(instantie: str) -> str:
    """Vast per Home Assistant, en voor de server herkenbaar als software-hub."""
    return "ha-" + hashlib.sha256(instantie.encode()).hexdigest()[:16]


def bouw_telemetrie(adres: str, hub_id: str, versie: str, meting: dict, soc: float | None,
                    prijs: float | None, apparaten_w: dict[int, int], eigen_zon: bool,
                    per_apparaat: list[list[int]] | None = None) -> dict:
    boiler = apparaten_w.get(ROL_BOILER, 0)
    laadpaal = apparaten_w.get(ROL_LAADPAAL, 0)
    airco = apparaten_w.get(ROL_AIRCO, 0)
    overig = apparaten_w.get(ROL_ANDERS, 0) + apparaten_w.get(ROL_LICHT, 0)
    uit = {
        "blueprint_versie": versie,
        "hub_id": hub_id,
        "hardware_token": adres,
        "verbruik_watt": meting["afname"],
        "teruglevering_watt": meting["terug"],
        "netto_p1_watt": meting["afname"] - meting["terug"],
        "accu_soc": round(soc) if soc is not None else None,
        "beursprijs": round(prijs, 4) if prijs is not None else None,
        "p2p_meters": {
            "boiler_watt": boiler,
            "ev_laadpaal_watt": laadpaal,
            "airco_watt": airco,
            "overige_stekkers_watt": overig,
            "totaal_actief_p2p_watt": boiler + laadpaal + airco + overig,
        },
        "statussen": {"ev_ingeplugd": None, "eigen_zon_prioriteit": eigen_zon},
    }
    # Het vermogen van elk apparaat, ook buiten de wijkstroom: zo laat de server de apparaten uit het
    # energieplan weg uit het basisverbruik, anders tellen ze in de verwachting dubbel.
    if per_apparaat is not None:
        uit["apparaten_w"] = per_apparaat
    return uit


def bouw_status(adres: str, online: bool) -> str:
    return json.dumps({"adres": adres, "online": online})


def bouw_ack(adres: str, commando: str, resultaat: str, tijdstip: str) -> str:
    return json.dumps({"adres": adres, "commando": commando, "resultaat": resultaat, "tijdstip": tijdstip})


def bouw_antwoord(opdracht_id: str, fout: str | None, data: dict | None, van: str | None = None) -> str:
    antwoord: dict = {"id": opdracht_id, "ok": fout is None}
    if van:
        antwoord["van"] = van
    if fout:
        antwoord["fout"] = fout
    if data is not None:
        antwoord["data"] = data
    return json.dumps(antwoord, ensure_ascii=False)


def lees_json(payload: bytes | str) -> dict | None:
    try:
        waarde = json.loads(payload)
    except (ValueError, UnicodeDecodeError):
        return None
    return waarde if isinstance(waarde, dict) else None


def lees_commando(payload: bytes | str, adres: str) -> tuple[str, bool] | None:
    """Eén gedeeld topic voor de hele wijk: alleen berichten voor ons adres tellen."""
    bericht = lees_json(payload)
    if not bericht or not zelfde_adres(bericht.get("adres"), adres):
        return None
    commando = bericht.get("commando")
    if not isinstance(commando, str) or not commando:
        return None
    vraag = bericht.get("vraag_toestemming")
    return commando, vraag if isinstance(vraag, bool) else True


def andere_hub(payload: bytes | str, adres: str, eigen_hub_id: str) -> str | None:
    """Het hub_id van een andere zender op ons adres, of None. Zonder hub_id is het een oude blueprint."""
    bericht = lees_json(payload)
    if not bericht or not zelfde_adres(bericht.get("hardware_token"), adres):
        return None
    hub_id = bericht.get("hub_id")
    if hub_id == eigen_hub_id:
        return None
    return hub_id if isinstance(hub_id, str) and hub_id else "blueprint"


# Het schema voor de kaarten (hub/planweergave): per kwartier wat de webapp in de tabel laat zien.
SCHEMA_KOLOMMEN = ("stand", "prijsIn", "prijsUit", "zonW", "verbruikW", "batW", "netW", "netDoelW", "socEind", "voorspeld")
MAX_SCHEMA = 300


def _getal_of_none(waarde) -> float | None:
    return float(waarde) if isinstance(waarde, (int, float)) and not isinstance(waarde, bool) else None


def lees_schema(payload: bytes | str) -> dict | None:
    """Een leeg bericht betekent: geen plan meer ({}). Een kapot bericht: None, dan blijft het oude staan.
    Rijen worden [begin, stand, prijsIn, prijsUit, zonW, verbruikW, batW, netW, netDoelW, socEind, voorspeld]."""
    if not payload:
        return {}
    bericht = lees_json(payload)
    if not bericht or bericht.get("v") != 1:
        return None
    t0, stap = bericht.get("t0"), bericht.get("stap")
    kolommen, rijen = bericht.get("kolommen"), bericht.get("s")
    if not isinstance(t0, int) or stap != 900 or not isinstance(kolommen, list) or not isinstance(rijen, list) or len(rijen) > MAX_SCHEMA:
        return None
    plek = {naam: kolommen.index(naam) for naam in SCHEMA_KOLOMMEN if naam in kolommen}
    if "stand" not in plek:
        return None
    uit = []
    for i, rij in enumerate(rijen):
        if not isinstance(rij, list):
            return None
        waarde = lambda naam: rij[plek[naam]] if naam in plek and plek[naam] < len(rij) else None  # noqa: E731
        stand = waarde("stand")
        if not isinstance(stand, str):
            return None
        uit.append([t0 + i * stap, stand[:20]] + [_getal_of_none(waarde(k)) for k in SCHEMA_KOLOMMEN[1:9]]
                   + [bool(waarde("voorspeld"))])
    lasten = []
    for last in bericht.get("lasten") or []:
        if isinstance(last, dict) and isinstance(last.get("van"), int) and isinstance(last.get("tot"), int):
            blok = {"naam": str(last.get("naam") or "Apparaat")[:24], "stand": str(last.get("stand") or "")[:20],
                    "van": last["van"], "tot": last["tot"]}
            if isinstance(last.get("apparaat"), int) and not isinstance(last.get("apparaat"), bool):
                blok["i"] = last["apparaat"]
            lasten.append(blok)
    verwacht = bericht.get("verwacht") if isinstance(bericht.get("verwacht"), dict) else {}
    geldig_tot = bericht.get("geldigTot")
    return {
        "plan_id": str(bericht.get("planId") or "")[:40], "gemaakt": bericht.get("gemaakt"),
        "geldig_tot": geldig_tot if isinstance(geldig_tot, int) else t0 + len(uit) * stap,
        "sturen": bool(bericht.get("sturen")), "bron": str(bericht.get("bron") or "")[:20],
        "rijen": uit, "lasten": lasten[:48],
        "verwacht": {k: v for k, v in verwacht.items() if isinstance(v, (int, float)) and not isinstance(v, bool)},
    }


def lees_wijk(payload: bytes | str) -> dict | None:
    """De attributen van de wijk-sensor van de server, beperkt tot wat de kaarten gebruiken."""
    bericht = lees_json(payload)
    if not bericht:
        return None
    uit = {k: bericht[k] for k in ("noodstop", "beursprijs", "online", "totaal", "gedeeld_nu_watt") if k in bericht}
    huizen = bericht.get("huizen")
    if isinstance(huizen, list):
        uit["huizen"] = [h for h in huizen if isinstance(h, dict) and isinstance(h.get("adres"), str)][:200]
    for sleutel in ("ranglijst", "buurtbatterij"):
        if isinstance(bericht.get(sleutel), dict):
            uit[sleutel] = bericht[sleutel]
    return uit


def lees_weekrapport(payload: bytes | str, adres: str) -> dict | None:
    bericht = lees_json(payload)
    if not bericht or not zelfde_adres(bericht.get("adres"), adres):
        return None
    return {
        "gedeeld_kwh": float(bericht.get("gedeeld_kwh") or 0),
        "plek": int(bericht.get("plek") or 0),
        "huizen": int(bericht.get("totaal_huizen") or 0),
        "bespaard_euro": float(bericht.get("wijk_bespaard_euro") or 0),
    }


def voor_mij(opdracht: dict, eigen_id: str) -> bool:
    """Meerdere hubs in één huis: een opdracht met "aan" is alleen voor die hub. Zonder "aan" voor iedereen."""
    aan = opdracht.get("aan")
    return not isinstance(aan, str) or not aan or aan.lower() == eigen_id.lower()


def lees_rollen(payload: bytes | str) -> tuple[str, frozenset[str]] | None:
    """hub/rollen (retained): (regelaar, alle hubs van het huis). Leeg = geen rollen: dan regelt deze hub.
    None bij een kapot bericht (dan blijft de vorige stand)."""
    if not payload:
        return "", frozenset()
    bericht = lees_json(payload)
    if bericht is None:
        return None
    regelaar = bericht.get("regelaar")
    if not isinstance(regelaar, str):
        return None
    meekijkers = [m for m in bericht.get("meekijkers") or [] if isinstance(m, str)]
    return regelaar, frozenset([regelaar, *meekijkers]) if regelaar else frozenset(meekijkers)


def is_meekijker(regelaar: str, eigen_id: str) -> bool:
    return bool(regelaar) and regelaar.lower() != eigen_id.lower()


def lees_opdracht(payload: bytes | str, nu: float | None = None) -> dict | None:
    """Zonder id, actie of verse tijd voert de hub niets uit: zo blijft niets ergens hangen."""
    opdracht = lees_json(payload)
    if not opdracht:
        return None
    ts = opdracht.get("ts")
    if not isinstance(opdracht.get("id"), str) or not isinstance(opdracht.get("actie"), str) or not isinstance(ts, (int, float)):
        return None
    if abs((nu if nu is not None else time.time()) - ts) > MAX_OPDRACHT_LEEFTIJD:
        return None
    return opdracht


def vraagt_bediening(actie: str) -> bool:
    return actie not in ("kijk", "gegevens", "zoek")


def prijs_nu(bericht: dict | None, nu: float) -> float | None:
    """zonneburen/wijk/prijzen: {t0, span, p: [...]} in EUR/kWh."""
    if not bericht:
        return None
    try:
        index = int((nu - bericht["t0"]) // bericht["span"])
        prijzen = bericht["p"]
    except (KeyError, TypeError, ZeroDivisionError):
        return None
    return float(prijzen[index]) if 0 <= index < len(prijzen) and prijzen[index] is not None else None


def entiteit_soort(entity_id: str, eenheid: str | None) -> int:
    """1 = stuurbaar, 2 = vermogens- of procentsensor, 3 = instelbaar (number, select), 0 = niet bruikbaar.

    1 en 2 zoals zbHaEntityKind op de hub; 3 kent alleen de integratie, voor het energieplan."""
    domein = entity_id.split(".", 1)[0]
    if domein in STUURBARE_DOMEINEN:
        return 1
    if domein in INSTELBARE_DOMEINEN:
        return 3
    return 2 if domein == "sensor" and eenheid in ("W", "kW", "%") else 0


def mag_schakelen(entity_id: str | None) -> bool:
    """Alleen gewone apparaten. Nooit een slot, garagedeur, alarm, camera of script: ook niet als de
    webapp of de server zou worden overgenomen."""
    return bool(entity_id) and entity_id.split(".", 1)[0] in STUURBARE_DOMEINEN


def is_domein(entity_id: str | None, *domeinen: str) -> bool:
    return bool(entity_id) and entity_id.split(".", 1)[0] in domeinen


def leeg_apparaat() -> dict:
    return {
        "enabled": False, "name": "", "role": ROL_ANDERS, "type": 0, "host": "", "powerEntity": "",
        "boostTemp": 0, "normalTemp": 0, "watts": 2000, "cascade": True, "wijk": True, "normalOn": False,
    }


def normaliseer_apparaten(apparaten: list | None) -> list[dict]:
    """Altijd 32 plekken, zoals op de hub: de webapp zoekt de eerste lege plek."""
    uit = []
    for i in range(MAX_APPARATEN):
        bron = apparaten[i] if apparaten and i < len(apparaten) and isinstance(apparaten[i], dict) else {}
        apparaat = leeg_apparaat()
        for sleutel, standaard in apparaat.items():
            waarde = bron.get(sleutel, standaard)
            if isinstance(standaard, bool):
                apparaat[sleutel] = bool(waarde)
            elif isinstance(standaard, (int, float)) and not isinstance(waarde, bool) and isinstance(waarde, (int, float)):
                apparaat[sleutel] = type(standaard)(waarde)
            elif isinstance(standaard, str) and isinstance(waarde, str):
                apparaat[sleutel] = waarde[:64]
        # Een apparaat uit Home Assistant mag alleen een gewone schakelaar, lamp, thermostaat of boiler zijn,
        # en de vermogenssensor alleen een sensor. Al het andere wordt leeggemaakt.
        if apparaat["type"] == SOORT_HOME_ASSISTANT and apparaat["host"] and not mag_schakelen(apparaat["host"]):
            apparaat.update(host="", enabled=False)
        if apparaat["powerEntity"] and not is_domein(apparaat["powerEntity"], "sensor"):
            apparaat["powerEntity"] = ""
        uit.append(apparaat)
    return uit


@dataclass
class MinuutGemiddelde:
    """Net per minuut, zoals de hub: de server rekent elke rij als precies één minuut."""

    som_net: float = 0
    som_afname: float = 0
    som_terug: float = 0
    aantal: int = 0
    laatste: float | None = None
    laatste_op: float = 0

    def voeg_toe(self, net_w: float, nu: float) -> None:
        self.som_net += net_w
        self.som_afname += max(net_w, 0)
        self.som_terug += max(-net_w, 0)
        self.aantal += 1
        self.laatste, self.laatste_op = net_w, nu

    def neem(self, nu: float) -> dict | None:
        """Liever geen rij dan een valse nul; een meting tot 3 minuten oud mag nog mee."""
        if self.aantal:
            afname, terug = round(self.som_afname / self.aantal), round(self.som_terug / self.aantal)
        elif self.laatste is not None and nu - self.laatste_op < 180:
            afname, terug = round(max(self.laatste, 0)), round(max(-self.laatste, 0))
        else:
            return None
        self.som_net = self.som_afname = self.som_terug = 0
        self.aantal = 0
        return {"afname": afname, "terug": terug}


VELDEN = ("pv", "load", "imp", "exp", "chg", "dis")


def _met_verbruik(w: dict[str, float]) -> dict[str, float]:
    """Zonder eigen verbruikssensor volgt het verbruik uit de energiebalans."""
    if w.get("load") is None and w.get("net") is not None:
        w = {**w, "load": max(w["net"] + (w.get("pv") or 0) + (w.get("bat") or 0), 0)}
    return w


def uren_naar_dagen(uren: list[tuple[float, dict[str, float]]], dag_van) -> dict[str, dict[str, float]]:
    """kWh per dag uit gemiddelde vermogens per uur, uit de statistieken van Home Assistant.

    Afname en teruglevering worden per uur gesplitst: wisselt het net binnen een uur van richting,
    dan valt een klein deel weg. Meer laten uurgemiddelden niet toe.
    """
    dagen: dict[str, dict[str, float]] = {}
    for start, gemiddeld in uren:
        w = _met_verbruik(gemiddeld)
        totaal = dagen.setdefault(dag_van(start), dict.fromkeys(VELDEN, 0.0))
        net, bat = w.get("net"), w.get("bat")
        for veld, watt in (("pv", w.get("pv")), ("load", w.get("load")), ("imp", net), ("exp", -net if net is not None else None),
                           ("chg", -bat if bat is not None else None), ("dis", bat)):
            if watt is not None and watt > 0:
                totaal[veld] += watt / 1000
    return dagen


def vijf_minuten_naar_vakken(rijen: list[tuple[float, dict[str, float]]]) -> list[dict]:
    """Zelfde vorm als de eigen vakken: het tijdstip is het einde van het vak."""
    vakken = []
    for start, gemiddeld in rijen:
        w = _met_verbruik(gemiddeld)
        vakken.append({"t": int(start) + 300, "pv": _heel(w.get("pv")), "load": _heel(w.get("load")), "grid": _heel(w.get("net")),
                       "bat": _heel(w.get("bat")), "soc": _heel(w.get("soc")), "price": None})
    return vakken


def _heel(waarde: float | None) -> int | None:
    return None if waarde is None else round(waarde)


@dataclass
class Dagtotalen:
    """kWh per dag uit vermogens, zoals de historie van de hub (400 dagen)."""

    dagen: dict[str, dict[str, float]] = field(default_factory=dict)
    vorige: float | None = None

    MAX_DAGEN = 400
    MAX_GAT = 120  # langer stil: dat stuk niet meetellen in plaats van gokken

    def voeg_toe(self, dag: date, nu: float, pv: float | None, load: float | None, net: float | None, bat: float | None) -> None:
        stap = 0 if self.vorige is None or nu - self.vorige > self.MAX_GAT else nu - self.vorige
        self.vorige = nu
        sleutel = dag.strftime("%Y%m%d")
        totaal = self.dagen.setdefault(sleutel, dict.fromkeys(VELDEN, 0.0))
        uur = stap / 3600
        for veld, watt in (("pv", pv), ("load", load), ("imp", net), ("exp", -net if net is not None else None),
                           ("chg", -bat if bat is not None else None), ("dis", bat)):
            if watt is not None and watt > 0:
                totaal[veld] += watt * uur / 1000
        while len(self.dagen) > self.MAX_DAGEN:
            del self.dagen[min(self.dagen)]

    def vul_aan(self, dagen: dict[str, dict[str, float]]) -> None:
        """Per veld het hoogste: de eigen telling van vandaag is nog niet af, de recorder loopt een uur achter."""
        for sleutel, waarden in dagen.items():
            totaal = self.dagen.setdefault(sleutel, dict.fromkeys(VELDEN, 0.0))
            for veld in VELDEN:
                totaal[veld] = max(totaal[veld], waarden.get(veld, 0.0))
        while len(self.dagen) > self.MAX_DAGEN:
            del self.dagen[min(self.dagen)]

    def vandaag(self, dag: date) -> dict[str, float]:
        return self.dagen.get(dag.strftime("%Y%m%d"), dict.fromkeys(VELDEN, 0.0))

    def als_json(self, aantal: int) -> dict:
        return {"days": [
            {"date": int(sleutel), **{veld: round(waarde[veld], 1) for veld in VELDEN}, "gas": 0, "cost": 0, "rev": 0}
            for sleutel, waarde in sorted(self.dagen.items())[-aantal:]
        ]}
