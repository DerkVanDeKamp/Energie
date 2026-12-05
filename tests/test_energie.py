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
    maanden = e.bereken(reeksen, e.STANDAARD_TARIEVEN)
    assert [m.maand for m in maanden][0] == "2026-01"
    totaal_gas = sum(m.gas_m3 for m in maanden)
    assert totaal_gas == pytest.approx(5170.2 - 4210.5)


def test_voorbeeld_p1_verbruik():
    reeksen = e.lees_csv(VOORBEELD / "p1_verbruik_per_dag.csv")
    assert e.kies_modus(reeksen) == "verbruik"
    maanden = {m.maand: m for m in e.bereken(reeksen, e.STANDAARD_TARIEVEN)}
    assert maanden["2026-11"].gas_m3 == pytest.approx(7.8 + 8.4 + 9.1)
    assert maanden["2026-11"].stroom_kwh == pytest.approx(4.1 + 5.3 + 3.9 + 5.8 + 4.4 + 6.1)
    assert maanden["2026-11"].dagen == pytest.approx(3)


def test_kosten():
    tarieven = dict(e.STANDAARD_TARIEVEN, vaste_kosten_per_maand=60, vermindering_energiebelasting_per_jaar=0)
    reeksen = [e.Reeks("gas", e.GAS, [(datetime(2026, 4, d), 2.0) for d in range(1, 31)])]
    (april,) = e.bereken(reeksen, tarieven, "verbruik")
    assert april.kosten_gas == pytest.approx(60 * tarieven["gas_per_m3"])
    assert april.vast == pytest.approx(60)


def test_main_schrijft_csv(tmp_path):
    uit = tmp_path / "uit.csv"
    assert e.main([str(VOORBEELD / "meterstanden.csv"), "--uitvoer", str(uit)]) == 0
    assert uit.read_text(encoding="utf-8").startswith("maand;gas_m3")


def test_engie_lang_formaat():
    assert e.lees_datum("4-12-2026, 23:00:00") == datetime(2026, 12, 4, 23)
    reeksen = e.lees_csv(VOORBEELD / "engie_export.csv")
    assert {r.naam: r.soort for r in reeksen} == {"Gas": e.GAS, "Elektriciteit": e.STROOM, "Teruglevering": e.TERUG}
    maanden = {m.maand: m for m in e.bereken(reeksen, e.STANDAARD_TARIEVEN)}
    assert maanden["2026-12"].gas_m3 == pytest.approx(0.795)
    assert maanden["2026-11"].terug_kwh == pytest.approx(1.204)
