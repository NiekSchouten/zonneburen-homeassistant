"""De gezondheidscheck, zonder Home Assistant."""

from custom_components.zonneburen import gezondheid as g


def ids(controles):
    return {c.id for c in controles}


def test_alles_in_orde_geeft_niets():
    minuten = [g.Minuut(net=500, zon=2000, bat=-300, soc=50 + i * 0.1) for i in range(15)]
    assert g.controleer(minuten, net_ok=True) == []


def test_meer_teruglevering_dan_zon_en_batterij_is_een_omgedraaid_teken():
    # 's Avonds geen zon, de batterij levert 300 W, maar de netsensor meldt 1500 W teruglevering.
    minuten = [g.Minuut(net=-1500, zon=0, bat=300, soc=40) for _ in range(10)]
    assert "net_teken" in ids(g.controleer(minuten, net_ok=True))
    # Korter dan tien minuten: nog niet.
    assert "net_teken" not in ids(g.controleer(minuten[:5], net_ok=True))


def test_stijgende_lading_bij_ontladen_is_een_omgedraaid_batterijteken():
    minuten = [g.Minuut(net=0, zon=0, bat=2000, soc=40 + i * 0.3) for i in range(10)]
    assert "bat_teken" in ids(g.controleer(minuten, net_ok=True))


def test_batterij_volgt_netladen_niet():
    minuten = [g.Minuut(net=300, bat=0, soc=30, stand="netladen", sturen=True) for _ in range(10)]
    assert "bat_volgt" in ids(g.controleer(minuten, net_ok=True))
    vol = [g.Minuut(net=300, bat=0, soc=89, stand="netladen", sturen=True) for _ in range(10)]
    assert "bat_volgt" not in ids(g.controleer(vol, net_ok=True, max_soc=90))


def test_laadstroom_op_nul_is_een_fout_met_een_knop():
    uit = g.controleer([], net_ok=True, deye={"laad_a": 0, "ontlaad_a": 200, "sturen": True, "tou_aan": True, "tijden_ok": True})
    (c,) = uit
    assert c.ernst == g.FOUT and c.actie == "herstel_stroom" and "laadstroom staat op 0 A" in c.tekst
    assert c.als_dict()["actieTekst"] == "Herstellen"


def test_apparaten_prijs_en_netsensor():
    uit = g.controleer([], net_ok=False, apparaten=[{"i": 2, "naam": "Boiler", "bereikbaar": False},
                                                    {"i": 3, "naam": "Auto", "bereikbaar": True, "meting": False}],
                       prijs_nu=False)
    assert ids(uit) == {"net", "apparaat_2", "meting_3", "prijs"}


def test_net_van_de_reserve_is_een_let_op():
    minuten = [g.Minuut(net=500, zon=0, bat=200, soc=60) for _ in range(5)]
    controles = g.controleer(minuten, net_ok=True, net_reserve=True)
    assert "net_reserve" in ids(controles)
    assert all(c.ernst == g.LET_OP for c in controles if c.id == "net_reserve")
