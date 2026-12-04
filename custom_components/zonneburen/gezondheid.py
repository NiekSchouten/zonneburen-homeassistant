"""Gezondheidscheck: elke minuut kijken of alles doet wat het moet, zonder iets te sturen.

Alles hier is passief: we kijken naar metingen en standen, nooit een proef-opdracht. Elke afwijking is één
controle met een korte zin in eenvoudig Nederlands en, waar dat kan, een actie die de bewoner zelf kan geven.
De regels staan in pure functies (zonder Home Assistant), zodat ze los te testen zijn.
"""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass, field

FOUT, LET_OP = "fout", "let_op"

# Hoe lang een verdacht beeld moet aanhouden voordat we het melden (in minuten, één meting per minuut).
TEKEN_MINUTEN = 10
VOLGT_MINUTEN = 10


@dataclass
class Controle:
    id: str
    ernst: str
    tekst: str
    actie: str | None = None     # een opdracht die de webapp als knop kan tonen, bijvoorbeeld "herstel_stroom"
    actie_tekst: str | None = None

    def als_dict(self) -> dict:
        uit = {"id": self.id, "ernst": self.ernst, "tekst": self.tekst}
        if self.actie:
            uit.update(actie=self.actie, actieTekst=self.actie_tekst or "Herstellen")
        return uit


@dataclass
class Minuut:
    """Eén meting per minuut. Vermogens in W (net: + is afname, bat: + is ontladen), soc in %."""
    net: float | None = None
    zon: float | None = None
    bat: float | None = None
    soc: float | None = None
    stand: str | None = None      # de stand die de uitvoerder nu toepast (netladen, zelfverbruik ...)
    sturen: bool = False


@dataclass
class Geheugen:
    minuten: deque = field(default_factory=lambda: deque(maxlen=30))


def net_teken_verdacht(minuten: list[Minuut]) -> bool:
    """Meer teruglevering dan zon plus ontladen kan niet. Houdt dat tien minuten aan, dan staat het teken
    van de netsensor waarschijnlijk andersom."""
    laatste = minuten[-TEKEN_MINUTEN:]
    if len(laatste) < TEKEN_MINUTEN:
        return False
    onmogelijk = 0
    for m in laatste:
        if m.net is None:
            return False
        bron = max(m.zon or 0, 0) + max(m.bat or 0, 0)
        if m.net < -(bron + 500):
            onmogelijk += 1
    return onmogelijk >= TEKEN_MINUTEN - 1


def bat_teken_verdacht(minuten: list[Minuut]) -> bool:
    """De lading stijgt terwijl de batterij volgens de sensor ontlaadt (of andersom): dan staat het teken
    van de batterijsensor waarschijnlijk andersom."""
    laatste = [m for m in minuten[-TEKEN_MINUTEN:] if m.bat is not None and m.soc is not None]
    if len(laatste) < TEKEN_MINUTEN:
        return False
    gemiddeld = sum(m.bat for m in laatste) / len(laatste)
    stijging = laatste[-1].soc - laatste[0].soc
    return (gemiddeld > 300 and stijging >= 1) or (gemiddeld < -300 and stijging <= -1)


def volgt_netladen_niet(minuten: list[Minuut], max_soc: float) -> bool:
    """Het plan laat al tien minuten van het net laden, maar de batterij laadt niet (en is niet vol)."""
    laatste = minuten[-VOLGT_MINUTEN:]
    if len(laatste) < VOLGT_MINUTEN or not all(m.sturen and m.stand == "netladen" for m in laatste):
        return False
    if any(m.bat is None for m in laatste) or (laatste[-1].soc is not None and laatste[-1].soc >= max_soc - 2):
        return False
    return all(m.bat > -100 for m in laatste)


def controleer(minuten: list[Minuut], *, net_ok: bool, net_reserve: bool = False, deye: dict | None = None, apparaten: list[dict] | None = None,
               prijs_nu: bool = True, max_soc: float = 90) -> list[Controle]:
    """Alle controles van nu. deye: {"laad_a": .., "ontlaad_a": .., "tou_aan": bool|None, "tijden_ok": bool|None,
    "sturen": bool}. apparaten: [{"naam": .., "bereikbaar": bool, "meting": bool|None}] (meting None = geen sensor)."""
    uit: list[Controle] = []
    if not net_ok:
        uit.append(Controle("net", FOUT, "Je slimme meter geeft geen waarde. Zonder netmeting kan Zonneburen niet sturen."))
    elif net_reserve:
        uit.append(Controle("net_reserve", LET_OP, "Je netsensor geeft geen waarde. Zonneburen meet het net nu met de reserve; "
                                                   "het plan en de sturing lopen door. Kijk of de meter weer verbinding heeft."))
    elif net_teken_verdacht(minuten):
        uit.append(Controle("net_teken", LET_OP, "Je netsensor meldt meer teruglevering dan je zon en batterij kunnen leveren. "
                                                 "Waarschijnlijk staat het teken andersom: zet 'Omdraaien' bij de netsensor."))
    if bat_teken_verdacht(minuten):
        uit.append(Controle("bat_teken", LET_OP, "De lading van je batterij stijgt terwijl de sensor ontladen meldt (of andersom). "
                                                 "Waarschijnlijk staat het teken van de batterijsensor andersom."))
    if volgt_netladen_niet(minuten, max_soc):
        uit.append(Controle("bat_volgt", FOUT, "Het plan laadt je batterij al 10 minuten van het net, maar hij laadt niet. "
                                               "Kijk of de omvormer opdrachten aanneemt."))
    if deye:
        for sleutel, wat in (("laad_a", "laden"), ("ontlaad_a", "ontladen")):
            if deye.get(sleutel) == 0:
                stroom = "laadstroom" if wat == "laden" else "ontlaadstroom"
                uit.append(Controle(f"deye_{sleutel}", FOUT, f"Je batterij kan niet {wat}: de {stroom} staat op 0 A.",
                                    "herstel_stroom", "Herstellen"))
        if deye.get("sturen") and deye.get("tou_aan") is False:
            uit.append(Controle("deye_tou", LET_OP, "Het tijdprogramma (Time of Use) van je omvormer staat uit; Zonneburen zet het "
                                                    "bij de volgende stand weer aan."))
        if deye.get("sturen") and deye.get("tijden_ok") is False:
            uit.append(Controle("deye_tijden", LET_OP, "De tijden van de tijdprogramma's zijn veranderd; Zonneburen zet ze terug."))
    for a in apparaten or []:
        if not a.get("bereikbaar"):
            uit.append(Controle(f"apparaat_{a['i']}", LET_OP, f"{a['naam']} is niet bereikbaar in Home Assistant."))
        elif a.get("meting") is False:
            uit.append(Controle(f"meting_{a['i']}", LET_OP, f"De vermogenssensor van {a['naam']} geeft geen waarde."))
    if not prijs_nu:
        uit.append(Controle("prijs", LET_OP, "Er is geen stroomprijs voor nu. Het plan rekent dan met een verwachting."))
    return uit
