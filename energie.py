#!/usr/bin/env python3
"""Verbruik en kosten per maand uit een CSV met meterstanden of verbruik.

Werkt met:
  - zelf genoteerde meterstanden (datum + stand gas/stroom, onregelmatige data mag)
  - exports van een slimme meter / P1-lezer (HomeWizard, Toon, P1 Monitor, ...)
  - exports van leveranciers (Eneco, Vattenfall, Essent, ...) met datum + meterstand
    of datum + verbruik per dag/maand

Gebruik:
  python energie.py voorbeeld/meterstanden.csv
  python energie.py mijn_export.csv --tarieven tarieven.toml --uitvoer maanden.csv
"""

from __future__ import annotations

import argparse
import csv
import io
import re
import sys
import tomllib
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from pathlib import Path

# --------------------------------------------------------------------------- #
# Kolommen herkennen
# --------------------------------------------------------------------------- #

DATUM_WOORDEN = ("datum", "date", "tijd", "time", "timestamp", "dag", "periode", "van", "from", "start")
GAS_WOORDEN = ("gas", "m3", "m³")
TERUG_WOORDEN = ("terug", "teruglever", "return", "export", "productie", "opwek", "injectie")
STROOM_WOORDEN = (
    "stroom", "elektr", "electr", "kwh", "levering", "afname", "import",
    "normaal", "dal", "laag", "hoog", "piek", "t1", "t2", "tarief 1", "tarief 2", "power",
)

GAS = "gas"
STROOM = "stroom"
TERUG = "terug"


def soort_kolom(naam: str) -> str | None:
    n = naam.strip().lower()
    if any(w in n for w in ("kosten", "prijs", "euro", "€", "bedrag", "temperatuur", "vermogen")):
        return None
    if re.search(r"\b(w|watt)\b", n):
        return None
    if any(w in n for w in GAS_WOORDEN):
        return GAS
    if any(w in n for w in TERUG_WOORDEN):
        return TERUG
    if any(w in n for w in STROOM_WOORDEN):
        return STROOM
    return None


def is_dal(naam: str) -> bool:
    """Dal-/laagtarief? T1 is in Nederland het daltelwerk."""
    return re.search(r"(?<![a-z0-9])(dal|laag|t1|tarief 1)(?![a-z0-9])", naam.lower()) is not None


TYPE_WOORDEN = ("type", "soort", "energiesoort", "product", "energie")
WAARDE_WOORDEN = ("verbruik", "waarde", "hoeveelheid", "value", "amount", "volume")


def zoek_kolom(kop: list[str], woorden: tuple[str, ...]) -> int | None:
    for i, c in enumerate(kop):
        if c.strip().lower() in woorden:
            return i
    return None


def is_datum_kolom(naam: str) -> bool:
    n = naam.strip().lower()
    return any(n == w or n.startswith(w) for w in DATUM_WOORDEN)


# --------------------------------------------------------------------------- #
# Waarden lezen
# --------------------------------------------------------------------------- #

DATUM_FORMATEN = (
    "%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M", "%Y-%m-%dT%H:%M:%S", "%Y-%m-%dT%H:%M", "%Y-%m-%d",
    "%d-%m-%Y %H:%M:%S", "%d-%m-%Y %H:%M", "%d-%m-%Y",
    "%d/%m/%Y %H:%M:%S", "%d/%m/%Y %H:%M", "%d/%m/%Y",
    "%d.%m.%Y", "%Y/%m/%d", "%d-%m-%y", "%Y-%m",
)


def lees_datum(tekst: str) -> datetime | None:
    t = tekst.strip().strip('"').replace(", ", " ")  # ENGIE: "4-12-2026, 23:00:00"
    if not t:
        return None
    t = re.sub(r"(\d{2}:\d{2}(?::\d{2})?)(\.\d+)?(Z|[+-]\d{2}:?\d{2})?$", r"\1", t)  # tijdzone/fracties na de tijd weg
    for fmt in DATUM_FORMATEN:
        try:
            return datetime.strptime(t, fmt)
        except ValueError:
            continue
    return None


def lees_getal(tekst: str) -> float | None:
    t = tekst.strip().strip('"').replace(" ", "").replace(" ", "")
    t = re.sub(r"(kwh|m3|m³)$", "", t, flags=re.I)
    if t in ("", "-", "n/a", "null", "none"):
        return None
    if "," in t and "." in t:
        # 1.234,56 (NL) of 1,234.56 (EN)
        if t.rfind(",") > t.rfind("."):
            t = t.replace(".", "").replace(",", ".")
        else:
            t = t.replace(",", "")
    elif "," in t:
        t = t.replace(",", ".")
    try:
        return float(t)
    except ValueError:
        return None


# --------------------------------------------------------------------------- #
# CSV inlezen
# --------------------------------------------------------------------------- #


@dataclass
class Reeks:
    """Eén meetreeks (bijv. stroom normaal) als lijst (moment, waarde)."""

    naam: str
    soort: str
    punten: list[tuple[datetime, float]] = field(default_factory=list)
    dal: bool = False  # geteld op het daltelwerk (alleen stroom en teruglevering)


def lees_csv(pad: Path) -> list[Reeks]:
    ruw = pad.read_bytes()
    for codering in ("utf-8-sig", "cp1252"):
        try:
            tekst = ruw.decode(codering)
            break
        except UnicodeDecodeError:
            continue
    regels = [r for r in tekst.splitlines() if r.strip()]
    if not regels:
        raise ValueError(f"{pad} is leeg")

    # Komma is vaak het decimaalteken, dus ; en tab gaan voor.
    eerste = next((r for r in regels[:30] if any(w in r.lower() for w in DATUM_WOORDEN)), regels[0])
    scheiding = ";" if ";" in eerste else "\t" if "\t" in eerste else ","

    rijen = list(csv.reader(io.StringIO("\n".join(regels)), delimiter=scheiding))

    # Zoek de kopregel. Twee vormen:
    #  - breed: een datumkolom plus kolommen als 'gas' en 'stroom'
    #  - lang (bijv. ENGIE): datum, een kolom 'Type' (Gas/Elektriciteit/...) en een kolom 'Verbruik'
    kop_index = None
    for i, rij in enumerate(rijen[:30]):
        if any(is_datum_kolom(c) for c in rij) and (
            any(soort_kolom(c) for c in rij) or (zoek_kolom(rij, TYPE_WOORDEN) is not None and zoek_kolom(rij, WAARDE_WOORDEN) is not None)
        ):
            kop_index = i
            break
    if kop_index is None:
        raise ValueError(
            "Geen kopregel gevonden. Zorg voor een kolom 'datum' en kolommen met 'gas' en/of 'stroom' in de naam."
        )

    kop = rijen[kop_index]
    datum_kol = next(i for i, c in enumerate(kop) if is_datum_kolom(c))
    type_kol, waarde_kol = zoek_kolom(kop, TYPE_WOORDEN), zoek_kolom(kop, WAARDE_WOORDEN)
    lang = type_kol is not None and waarde_kol is not None and not any(
        soort_kolom(c) for i, c in enumerate(kop) if i != datum_kol
    )

    if lang:
        tarief_kol = zoek_kolom(kop, ("tarief",))
        reeksen_lang: dict[str, Reeks] = {}
        for rij in rijen[kop_index + 1 :]:
            if max(datum_kol, type_kol, waarde_kol) >= len(rij):
                continue
            moment, naam = lees_datum(rij[datum_kol]), rij[type_kol].strip()
            soort = soort_kolom(naam)
            if moment is None or soort is None or (waarde := lees_getal(rij[waarde_kol])) is None:
                continue
            dal = soort != GAS and tarief_kol is not None and tarief_kol < len(rij) and is_dal(rij[tarief_kol])
            if dal:
                naam += " dal"
            reeksen_lang.setdefault(naam, Reeks(naam, soort, dal=dal)).punten.append((moment, waarde))
        reeksen = dict(enumerate(reeksen_lang.values()))
    else:
        reeksen = {
            i: Reeks(c.strip(), soort, dal=soort != GAS and is_dal(c))
            for i, c in enumerate(kop)
            if i != datum_kol and (soort := soort_kolom(c))
        }
        for rij in rijen[kop_index + 1 :]:
            if datum_kol >= len(rij):
                continue
            moment = lees_datum(rij[datum_kol])
            if moment is None:
                continue
            for i, reeks in reeksen.items():
                if i < len(rij) and (waarde := lees_getal(rij[i])) is not None:
                    reeks.punten.append((moment, waarde))

    resultaat = [r for r in reeksen.values() if r.punten]
    for r in resultaat:
        r.punten.sort()
    if not resultaat:
        raise ValueError("Geen bruikbare getallen gevonden in de meetkolommen.")
    return resultaat


# --------------------------------------------------------------------------- #
# Standen of verbruik?
# --------------------------------------------------------------------------- #


def lijkt_op_standen(reeks: Reeks) -> bool:
    """Meterstanden lopen op en zijn groot vergeleken met de stapjes ertussen."""
    waarden = [w for _, w in reeks.punten]
    if len(waarden) < 2:
        return False
    stappen = [b - a for a, b in zip(waarden, waarden[1:])]
    dalingen = sum(1 for s in stappen if s < -1e-9)
    if dalingen > max(1, len(stappen) // 20):  # een paar meterwissels mag
        return False
    gem_stap = sum(abs(s) for s in stappen) / len(stappen)
    return min(waarden) > 5 * max(gem_stap, 1e-9)


# --------------------------------------------------------------------------- #
# Naar maanden verdelen
# --------------------------------------------------------------------------- #


def maand_van(d: datetime) -> str:
    return f"{d.year:04d}-{d.month:02d}"


def maandgrenzen(start: datetime, eind: datetime) -> list[datetime]:
    """Alle eerste-dagen-van-de-maand tussen start en eind (exclusief start)."""
    grenzen = []
    jaar, maand = start.year, start.month
    while True:
        maand += 1
        if maand > 12:
            jaar, maand = jaar + 1, 1
        g = datetime(jaar, maand, 1)
        if g >= eind:
            return grenzen
        grenzen.append(g)


def dagen_in_maand(m: str) -> int:
    jaar, maand = map(int, m.split("-"))
    volgende = datetime(jaar + (maand == 12), maand % 12 + 1, 1)
    return (volgende - datetime(jaar, maand, 1)).days


def standen_per_maand(punten: list[tuple[datetime, float]]) -> tuple[dict[str, float], dict[str, float]]:
    """Verbruik per maand uit meterstanden. Tussen twee standen wordt het verbruik
    gelijkmatig over de tijd verdeeld, zodat onregelmatige aflezingen ook werken.
    Een daling (meterwissel) wordt genegeerd.
    Geeft (verbruik per maand, gedekte dagen per maand)."""
    per_maand: dict[str, float] = {}
    dekking: dict[str, float] = {}
    for (t0, v0), (t1, v1) in zip(punten, punten[1:]):
        if t1 <= t0:
            continue
        verbruik = v1 - v0
        if verbruik < 0:
            continue
        duur = (t1 - t0).total_seconds()
        stukken = [t0, *maandgrenzen(t0, t1), t1]
        for a, b in zip(stukken, stukken[1:]):
            deel = verbruik * (b - a).total_seconds() / duur
            per_maand[maand_van(a)] = per_maand.get(maand_van(a), 0.0) + deel
            dekking[maand_van(a)] = dekking.get(maand_van(a), 0.0) + (b - a).total_seconds() / 86400
    return per_maand, dekking


def verbruik_per_maand(punten: list[tuple[datetime, float]]) -> dict[str, float]:
    """Telt verbruik per periode op."""
    per_maand: dict[str, float] = {}
    for moment, waarde in punten:
        per_maand[maand_van(moment)] = per_maand.get(maand_van(moment), 0.0) + waarde
    return per_maand


def dagen_per_regel(momenten: list[datetime]) -> float:
    """Gebruikelijke afstand tussen twee regels in dagen (per uur, dag of maand)."""
    gaten = sorted((b - a).total_seconds() / 86400 for a, b in zip(momenten, momenten[1:]))
    return gaten[len(gaten) // 2] if gaten else 1.0


# --------------------------------------------------------------------------- #
# Tarieven en kosten
# --------------------------------------------------------------------------- #

STANDAARD_TARIEVEN = {
    "stroom_per_kwh": 0.27,
    "teruglevering_per_kwh": 0.27,
    "gas_per_m3": 1.40,
    "vaste_kosten_per_maand": 75.00,
    "vermindering_energiebelasting_per_jaar": 630.00,
}
OPTIONELE_TARIEVEN = ("stroom_dal_per_kwh", "terugleverkosten_per_kwh")
BEKENDE_TARIEVEN = {*STANDAARD_TARIEVEN, *OPTIONELE_TARIEVEN, "salderen"}


@dataclass
class Tarief:
    """Tarieven die gelden van `van` tot en met `tot_en_met` (None = onbegrensd)."""

    stroom_per_kwh: float
    gas_per_m3: float
    vaste_kosten_per_maand: float
    vermindering_energiebelasting_per_jaar: float
    teruglevering_per_kwh: float = 0.0
    stroom_dal_per_kwh: float | None = None
    terugleverkosten_per_kwh: float = 0.0
    salderen: bool = False
    van: date | None = None
    tot_en_met: date | None = None

    def stroomprijs(self, dal: bool) -> float:
        return self.stroom_dal_per_kwh if dal and self.stroom_dal_per_kwh is not None else self.stroom_per_kwh

    def terugleverprijs(self, dal: bool) -> float:
        """Wat een teruggeleverde kWh oplevert, na aftrek van terugleverkosten."""
        vergoeding = self.stroomprijs(dal) if self.salderen else self.teruglevering_per_kwh
        return vergoeding - self.terugleverkosten_per_kwh

    @property
    def vast_per_maand(self) -> float:
        return self.vaste_kosten_per_maand - self.vermindering_energiebelasting_per_jaar / 12

    def __str__(self) -> str:
        van = f"van {self.van:%d-%m-%Y}" if self.van else "vanaf het begin"
        return f"{van} t/m {self.tot_en_met:%d-%m-%Y}" if self.tot_en_met else f"{van}, zonder einddatum"


def maak_tarief(waarden: dict, waar: str) -> Tarief:
    onbekend = set(waarden) - BEKENDE_TARIEVEN - {"van", "tot_en_met"}
    if onbekend:
        raise ValueError(f"Onbekende tarieven in {waar}: {', '.join(sorted(onbekend))}")
    nodig = set(STANDAARD_TARIEVEN) - ({"teruglevering_per_kwh"} if waarden.get("salderen") else set())
    if ontbreekt := nodig - set(waarden):
        raise ValueError(f"Ontbrekende tarieven in {waar}: {', '.join(sorted(ontbreekt))}")
    schoon: dict = {}
    for naam, waarde in waarden.items():
        if naam in ("van", "tot_en_met"):
            if type(waarde) is not date:
                raise ValueError(f"{naam} in {waar} moet een datum zijn zonder aanhalingstekens, bijv. 2027-01-01")
            schoon[naam] = waarde
        elif naam == "salderen":
            if not isinstance(waarde, bool):
                raise ValueError(f"salderen in {waar} moet true of false zijn")
            schoon[naam] = waarde
        else:
            schoon[naam] = float(waarde)
    return Tarief(**schoon)


def lees_tarieven(pad: Path | None) -> list[Tarief]:
    """Tarieven op volgorde van datum. Zonder [[periode]] in het bestand geldt één tarief
    voor alles. Waarden boven de eerste [[periode]] gelden voor elke periode."""
    if pad is None:
        return [maak_tarief(STANDAARD_TARIEVEN, "standaardtarieven")]
    with pad.open("rb") as f:
        gelezen = tomllib.load(f)
    periodes = gelezen.pop("periode", None)
    if periodes is None:
        return [maak_tarief(STANDAARD_TARIEVEN | gelezen, str(pad))]
    if not isinstance(periodes, list) or not periodes:
        raise ValueError(f"Schrijf periodes in {pad} als [[periode]], met dubbele haken")

    tarieven = [maak_tarief(gelezen | p, f"{pad}, periode {i}") for i, p in enumerate(periodes, 1)]
    if any(t.van is None for t in tarieven):
        raise ValueError(f"Elke [[periode]] in {pad} heeft een begindatum nodig: van = 2027-01-01")
    tarieven.sort(key=lambda t: t.van)
    for t, volgende in zip(tarieven, tarieven[1:]):
        dag_ervoor = volgende.van - timedelta(days=1)
        if t.tot_en_met is None:
            t.tot_en_met = dag_ervoor
        if t.tot_en_met != dag_ervoor:
            raise ValueError(f"Periodes in {pad} sluiten niet aan: {t}, daarna {volgende}")
    for t in tarieven:
        if t.tot_en_met and t.tot_en_met < t.van:
            raise ValueError(f"Periode in {pad} eindigt voor hij begint: {t}")
    return tarieven


def tarief_op(tarieven: list[Tarief], moment: datetime) -> int:
    """Index van het tarief op dit moment. Vóór de eerste periode geldt de eerste,
    na de laatste de laatste."""
    return max((i for i, t in enumerate(tarieven) if t.van is None or t.van <= moment.date()), default=0)


def buiten_periodes(reeksen: list[Reeks], tarieven: list[Tarief], modus: str) -> bool:
    """Is er verbruik op dagen waarvoor geen tarief is ingevuld?"""
    begin = min(r.punten[0][0] for r in reeksen)
    eind = max(r.punten[-1][0] for r in reeksen)
    if modus == "standen":  # een stand om 0:00 telt voor de dag ervoor
        eind -= timedelta(microseconds=1)
    van, tot = tarieven[0].van, tarieven[-1].tot_en_met
    return (van is not None and begin.date() < van) or (tot is not None and eind.date() > tot)


def knip_standen(punten: list[tuple[datetime, float]], grenzen: list[datetime]) -> list[tuple[datetime, float]]:
    """Voegt op elke grens tussen twee aflezingen een berekende stand toe."""
    uit = punten[:1]
    for (t0, v0), (t1, v1) in zip(punten, punten[1:]):
        for g in grenzen:
            if t0 < g < t1:
                uit.append((g, v0 + (v1 - v0) * ((g - t0) / (t1 - t0))))
        uit.append((t1, v1))
    return uit


@dataclass
class Maand:
    maand: str
    gas_m3: float = 0.0
    stroom_kwh: float = 0.0
    terug_kwh: float = 0.0
    kosten_gas: float = 0.0
    kosten_stroom: float = 0.0
    vast: float = 0.0
    dagen: float = 0.0

    @property
    def totaal(self) -> float:
        return self.kosten_gas + self.kosten_stroom + self.vast


def kies_modus(reeksen: list[Reeks], modus: str = "auto") -> str:
    """'standen' of 'verbruik' voor het hele bestand."""
    if modus != "auto":
        return modus
    return "standen" if all(lijkt_op_standen(r) for r in reeksen) else "verbruik"


def bereken(reeksen: list[Reeks], tarieven: list[Tarief], modus: str = "auto") -> list[Maand]:
    modus = kies_modus(reeksen, modus)
    maanden: dict[str, Maand] = {}
    dekking: dict[tuple[str, int], float] = {}  # gedekte dagen per maand en tarief
    grenzen = [datetime(t.van.year, t.van.month, t.van.day) for t in tarieven[1:]]

    for reeks in reeksen:
        punten = knip_standen(reeks.punten, grenzen) if modus == "standen" else reeks.punten
        for i, tarief in enumerate(tarieven):
            if modus == "standen":
                # De stand op de grens hoort bij beide periodes: eind van de ene, begin van de andere.
                deel = [(t, w) for t, w in punten if tarief_op(tarieven, t) == i or (i < len(grenzen) and t == grenzen[i])]
                per_maand, gedekt = standen_per_maand(deel)
                for m, dagen in gedekt.items():
                    dekking[m, i] = max(dekking.get((m, i), 0.0), dagen)
            else:
                per_maand = verbruik_per_maand([(t, w) for t, w in punten if tarief_op(tarieven, t) == i])
            for m, hoeveelheid in per_maand.items():
                rij = maanden.setdefault(m, Maand(m))
                if reeks.soort == GAS:
                    rij.gas_m3 += hoeveelheid
                    rij.kosten_gas += hoeveelheid * tarief.gas_per_m3
                elif reeks.soort == STROOM:
                    rij.stroom_kwh += hoeveelheid
                    rij.kosten_stroom += hoeveelheid * tarief.stroomprijs(reeks.dal)
                else:
                    rij.terug_kwh += hoeveelheid
                    rij.kosten_stroom -= hoeveelheid * tarief.terugleverprijs(reeks.dal)

    if modus == "verbruik":
        momenten = sorted({t for r in reeksen for t, _ in r.punten})
        stap = dagen_per_regel(momenten)
        for t in momenten:
            sleutel = (maand_van(t), tarief_op(tarieven, t))
            dekking[sleutel] = dekking.get(sleutel, 0.0) + stap

    # Vaste kosten naar rato van het deel van de maand waar data voor is.
    for m, rij in maanden.items():
        dagen = {i: d for (maand, i), d in dekking.items() if maand == m}
        gedekt = sum(dagen.values())
        rij.dagen = min(gedekt, dagen_in_maand(m))
        for i, d in dagen.items():
            rij.vast += tarieven[i].vast_per_maand * d / gedekt * rij.dagen / dagen_in_maand(m)
    return [maanden[m] for m in sorted(maanden)]


# --------------------------------------------------------------------------- #
# Uitvoer
# --------------------------------------------------------------------------- #


def euro(x: float) -> str:
    return f"€ {x:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")


def getal(x: float) -> str:
    return f"{x:,.0f}".replace(",", ".")


def toon_tabel(maanden: list[Maand], reeksen: list[Reeks], modus: str) -> str:
    uit = [f"Gelezen als: {'meterstanden' if modus == 'standen' else 'verbruik per periode'}", "Kolommen:"]
    for r in reeksen:
        uit.append(f"  - {r.naam!r} -> {r.soort} ({len(r.punten)} regels)")
    uit.append("")
    kop = f"{'Maand':<8} {'Gas m3':>8} {'Stroom kWh':>11} {'Terug kWh':>10} {'Gas':>11} {'Stroom':>11} {'Vast':>10} {'Totaal':>11}"
    uit += [kop, "-" * len(kop)]
    for m in maanden:
        uit.append(
            f"{m.maand:<8} {getal(m.gas_m3):>8} {getal(m.stroom_kwh):>11} {getal(m.terug_kwh):>10} "
            f"{euro(m.kosten_gas):>11} {euro(m.kosten_stroom):>11} {euro(m.vast):>10} {euro(m.totaal):>11}"
        )
    uit.append("-" * len(kop))
    som = Maand("Totaal")
    for m in maanden:
        som.gas_m3 += m.gas_m3
        som.stroom_kwh += m.stroom_kwh
        som.terug_kwh += m.terug_kwh
        som.kosten_gas += m.kosten_gas
        som.kosten_stroom += m.kosten_stroom
        som.vast += m.vast
    uit.append(
        f"{som.maand:<8} {getal(som.gas_m3):>8} {getal(som.stroom_kwh):>11} {getal(som.terug_kwh):>10} "
        f"{euro(som.kosten_gas):>11} {euro(som.kosten_stroom):>11} {euro(som.vast):>10} {euro(som.totaal):>11}"
    )
    return "\n".join(uit)


def schrijf_csv(maanden: list[Maand], pad: Path) -> None:
    with pad.open("w", newline="", encoding="utf-8") as f:
        w = csv.writer(f, delimiter=";")
        w.writerow(["maand", "gas_m3", "stroom_kwh", "teruglevering_kwh", "kosten_gas", "kosten_stroom", "vaste_kosten", "totaal"])
        for m in maanden:
            w.writerow(
                [m.maand]
                + [f"{x:.2f}".replace(".", ",") for x in (m.gas_m3, m.stroom_kwh, m.terug_kwh, m.kosten_gas, m.kosten_stroom, m.vast, m.totaal)]
            )


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description="Verbruik en kosten van gas en stroom per maand.")
    p.add_argument("csv", type=Path, help="CSV met meterstanden of verbruik")
    p.add_argument("--tarieven", type=Path, help="TOML-bestand met je tarieven (zie tarieven.toml)")
    p.add_argument(
        "--soort", choices=("auto", "standen", "verbruik"), default="auto",
        help="Bevat de CSV meterstanden of verbruik per periode? Standaard: automatisch herkennen",
    )
    p.add_argument("--uitvoer", type=Path, help="Schrijf het resultaat ook naar dit CSV-bestand")
    args = p.parse_args(argv)

    tarieven_pad = args.tarieven
    if tarieven_pad is None and Path("tarieven.toml").exists():
        tarieven_pad = Path("tarieven.toml")

    try:
        reeksen = lees_csv(args.csv)
        tarieven = lees_tarieven(tarieven_pad)
    except (OSError, ValueError, tomllib.TOMLDecodeError) as fout:
        print(f"Fout: {fout}", file=sys.stderr)
        return 1

    modus = kies_modus(reeksen, args.soort)
    maanden = bereken(reeksen, tarieven, modus)
    print(toon_tabel(maanden, reeksen, modus))
    onvolledig = [m.maand for m in maanden if m.dagen < dagen_in_maand(m.maand) - 0.5]
    if onvolledig:
        print(f"\nOnvolledige maanden (vaste kosten naar rato): {', '.join(onvolledig)}")
    if len(tarieven) > 1:
        print("\nTarieven per periode:")
        for t in tarieven:
            print(f"  - {t}{' (salderen)' if t.salderen else ''}")
    if buiten_periodes(reeksen, tarieven, modus):
        print("\nLet op: een deel van je data valt buiten de periodes in je tarieven. Daarvoor is de dichtstbijzijnde periode gebruikt.")
    if tarieven_pad is None:
        print("\nLet op: standaardtarieven gebruikt. Vul je eigen tarieven in tarieven.toml in.")
    if args.uitvoer:
        schrijf_csv(maanden, args.uitvoer)
        print(f"\nOpgeslagen in {args.uitvoer}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
