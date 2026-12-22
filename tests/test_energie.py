import sys
from datetime import datetime
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import energie as e  # noqa: E402

VOORBEELD = Path(__file__).resolve().parent.parent / "voorbeeld"


def test_lees_getal_nl_en_en():
    assert e.lees_getal("1.234,5") == 1234.5
    assert e.lees_getal("1,234.5") == 1234.5
    assert e.lees_getal("12,3 kWh") == 12.3
    assert e.lees_getal("") is None


def test_lees_datum():
    assert e.lees_datum("05-12-2026") == datetime(2026, 12, 5)
    assert e.lees_datum("2026-12-05T10:00:00+01:00") == datetime(2026, 12, 5, 10)
    assert e.lees_datum("onzin") is None


def test_kolommen_herkennen():
    assert e.soort_kolom("Gas m³") == e.GAS
    assert e.soort_kolom("Export T1 kWh") == e.TERUG
    assert e.soort_kolom("teruglevering (kWh)") == e.TERUG
    assert e.soort_kolom("Levering normaal") == e.STROOM
    assert e.soort_kolom("Kosten stroom") is None


def test_standen_verdeeld_over_maanden():
    # 31 m3 tussen 16 jan en 16 feb: 16 dagen in jan, 15 in feb
    punten = [(datetime(2026, 1, 16), 100.0), (datetime(2026, 2, 16), 131.0)]
    verbruik, dekking = e.standen_per_maand(punten)
    assert verbruik["2026-01"] == pytest.approx(16)
    assert verbruik["2026-02"] == pytest.approx(15)
    assert dekking["2026-01"] == pytest.approx(16)


def test_meterwissel_wordt_genegeerd():
    punten = [(datetime(2026, 1, 1), 500.0), (datetime(2026, 1, 10), 10.0), (datetime(2026, 1, 20), 30.0)]
    verbruik, _ = e.standen_per_maand(punten)
    assert verbruik["2026-01"] == pytest.approx(20)


def test_voorbeeld_meterstanden():
    reeksen = e.lees_csv(VOORBEELD / "meterstanden.csv")
    assert e.kies_modus(reeksen) == "standen"
    maanden = e.bereken(reeksen, e.lees_tarieven(None))
    assert [m.maand for m in maanden][0] == "2026-01"
    totaal_gas = sum(m.gas_m3 for m in maanden)
    assert totaal_gas == pytest.approx(5170.2 - 4210.5)


def test_voorbeeld_p1_verbruik():
    reeksen = e.lees_csv(VOORBEELD / "p1_verbruik_per_dag.csv")
    assert e.kies_modus(reeksen) == "verbruik"
    maanden = {m.maand: m for m in e.bereken(reeksen, e.lees_tarieven(None))}
    assert maanden["2026-11"].gas_m3 == pytest.approx(7.8 + 8.4 + 9.1)
    assert maanden["2026-11"].stroom_kwh == pytest.approx(4.1 + 5.3 + 3.9 + 5.8 + 4.4 + 6.1)
    assert maanden["2026-11"].dagen == pytest.approx(3)


def test_kosten():
    tarief = e.Tarief(0.27, 1.40, vaste_kosten_per_maand=60, vermindering_energiebelasting_per_jaar=0)
    reeksen = [e.Reeks("gas", e.GAS, [(datetime(2026, 4, d), 2.0) for d in range(1, 31)])]
    (april,) = e.bereken(reeksen, [tarief], "verbruik")
    assert april.kosten_gas == pytest.approx(60 * 1.40)
    assert april.vast == pytest.approx(60)


def test_main_schrijft_csv(tmp_path):
    uit = tmp_path / "uit.csv"
    assert e.main([str(VOORBEELD / "meterstanden.csv"), "--uitvoer", str(uit)]) == 0
    assert uit.read_text(encoding="utf-8").startswith("maand;gas_m3")


def test_engie_lang_formaat():
    assert e.lees_datum("4-12-2026, 23:00:00") == datetime(2026, 12, 4, 23)
    reeksen = e.lees_csv(VOORBEELD / "engie_export.csv")
    assert {r.naam: r.soort for r in reeksen} == {"Gas": e.GAS, "Elektriciteit": e.STROOM, "Teruglevering": e.TERUG} | {
        "Elektriciteit dal": e.STROOM, "Teruglevering dal": e.TERUG,
    }
    maanden = {m.maand: m for m in e.bereken(reeksen, e.lees_tarieven(None))}
    assert maanden["2026-12"].gas_m3 == pytest.approx(0.795)
    assert maanden["2026-11"].terug_kwh == pytest.approx(1.204)


PERIODES = """
vermindering_energiebelasting_per_jaar = 0

[[periode]]
van = 2026-01-01
tot_en_met = 2026-12-31
salderen = true
stroom_per_kwh = 0.30
stroom_dal_per_kwh = 0.20
gas_per_m3 = 1.00
vaste_kosten_per_maand = 31

[[periode]]
van = 2027-01-01
stroom_per_kwh = 0.40
teruglevering_per_kwh = 0.10
terugleverkosten_per_kwh = 0.04
gas_per_m3 = 2.00
vaste_kosten_per_maand = 62
"""


def tarieven_uit(tmp_path, tekst):
    pad = tmp_path / "tarieven.toml"
    pad.write_text(tekst, encoding="utf-8")
    return e.lees_tarieven(pad)


def test_periode_per_uur_rond_jaarwisseling(tmp_path):
    tarieven = tarieven_uit(tmp_path, PERIODES)
    uren = [datetime(2026, 12, 31, 22), datetime(2026, 12, 31, 23), datetime(2027, 1, 1, 0), datetime(2027, 1, 1, 1)]
    reeksen = [
        e.Reeks("stroom", e.STROOM, [(t, 1.0) for t in uren]),
        e.Reeks("stroom dal", e.STROOM, [(t, 1.0) for t in uren], dal=True),
        e.Reeks("terug", e.TERUG, [(t, 1.0) for t in uren]),
    ]
    dec, jan = e.bereken(reeksen, tarieven, "verbruik")
    assert dec.kosten_stroom == pytest.approx(2 * (0.30 + 0.20 - 0.30))  # gesaldeerd
    assert jan.kosten_stroom == pytest.approx(2 * (0.40 + 0.40 - (0.10 - 0.04)))
    assert dec.vast == pytest.approx(31 * (2 / 24) / 31)
    assert jan.vast == pytest.approx(62 * (2 / 24) / 31)


@pytest.mark.parametrize("modus", ["standen", "verbruik"])
def test_tariefwissel_midden_in_maand(tmp_path, modus):
    tarieven = tarieven_uit(tmp_path, PERIODES.replace("2026-12-31", "2027-01-10").replace("van = 2027-01-01", "van = 2027-01-11"))
    if modus == "standen":
        punten = [(datetime(2027, 1, 1), 1000.0), (datetime(2027, 2, 1), 1031.0)]
    else:
        punten = [(datetime(2027, 1, d), 1.0) for d in range(1, 32)]
    (jan,) = e.bereken([e.Reeks("gas", e.GAS, punten)], tarieven, modus)
    assert jan.gas_m3 == pytest.approx(31)
    assert jan.kosten_gas == pytest.approx(10 * 1.00 + 21 * 2.00)
    assert jan.vast == pytest.approx(10 * 1 + 21 * 2)
    assert jan.dagen == pytest.approx(31)


def test_oud_plat_formaat_werkt_nog(tmp_path):
    (tarief,) = tarieven_uit(tmp_path, "stroom_per_kwh = 0.31\nteruglevering_per_kwh = 0.05\n")
    assert (tarief.stroomprijs(dal=True), tarief.terugleverprijs(dal=False)) == (0.31, 0.05)
    assert tarief.gas_per_m3 == e.STANDAARD_TARIEVEN["gas_per_m3"]


@pytest.mark.parametrize(
    "oud, nieuw, fout",
    [
        ("2026-12-31", "2026-12-30", "sluiten niet aan"),
        ("2026-12-31", "2027-01-01", "sluiten niet aan"),
        ("teruglevering_per_kwh = 0.10", "", "Ontbrekende tarieven"),
        ("gas_per_m3 = 2.00", "gas = 2.00", "Onbekende tarieven"),
        ("van = 2027-01-01", 'van = "2027-01-01"', "moet een datum zijn"),
        ("van = 2027-01-01", "", "begindatum"),
        ("salderen = true", 'salderen = "ja"', "true of false"),
    ],
)
def test_foute_periodes(tmp_path, oud, nieuw, fout):
    with pytest.raises(ValueError, match=fout):
        tarieven_uit(tmp_path, PERIODES.replace(oud, nieuw, 1))


def test_waarschuwing_buiten_periodes(tmp_path):
    tarieven = tarieven_uit(tmp_path, PERIODES.replace("van = 2027-01-01", "van = 2027-01-01\ntot_en_met = 2027-06-30"))
    def reeks(van, tot):
        return [e.Reeks("gas", e.GAS, [(van, 1.0), (tot, 2.0)])]
    assert not e.buiten_periodes(reeks(datetime(2026, 1, 1), datetime(2027, 7, 1)), tarieven, "standen")
    assert e.buiten_periodes(reeks(datetime(2026, 1, 1), datetime(2027, 7, 1)), tarieven, "verbruik")
    assert e.buiten_periodes(reeks(datetime(2025, 12, 31), datetime(2026, 7, 1)), tarieven, "standen")


def test_voorbeeld_tarieven_in_repo():
    t2026, t2027 = e.lees_tarieven(VOORBEELD.parent / "tarieven.toml")
    assert t2026.salderen and not t2027.salderen
