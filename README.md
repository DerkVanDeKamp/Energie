# Energie in huis

Klein script dat je gas- en stroomverbruik per maand laat zien, met de kosten erbij. Doel: zien waar het geld naartoe gaat bij verwarming en warm water, en of maatregelen effect hebben.

Alleen Python 3.11 of nieuwer nodig, geen extra pakketten.

## Snel proberen

```bash
python energie.py voorbeeld/meterstanden.csv
```

Je krijgt per maand: gas (m3), stroom (kWh), teruglevering (kWh), kosten gas, kosten stroom, vaste kosten en totaal.

Resultaat ook als CSV (bijv. voor Excel):

```bash
python energie.py voorbeeld/meterstanden.csv --uitvoer maanden.csv
```

## Je eigen data

Zet je bestand in de map `data/` (die wordt niet gecommit) en draai:

```bash
python energie.py data/mijn_export.csv
```

Het script herkent zelf:

- **Scheidingsteken**: `;`, `,` of tab.
- **Getallen**: `1.234,5` en `1,234.5`.
- **Datums**: `05-12-2026`, `2026-12-05`, `05/12/2026`, met of zonder tijd.
- **Kolommen** op naam:
  - gas: naam bevat `gas` of `m3`
  - stroom: `stroom`, `elektriciteit`, `kWh`, `levering`, `normaal`, `dal`, `T1`, `T2`, `import`
  - teruglevering: `terug`, `export`, `productie`
  - datum: `datum`, `date`, `time`, `tijd`
  Meerdere stroomkolommen (normaal + dal) worden opgeteld.
- **Meterstanden of verbruik**: lopen alle waarden op en zijn ze groot, dan zijn het meterstanden. Anders verbruik per periode. Klopt het niet, forceer het met `--soort standen` of `--soort verbruik`.

Bovenaan de uitvoer zie je welke kolommen gebruikt zijn. Controleer dat even.

### Meterstanden zelf bijhouden

Schrijf af en toe je meterstanden op, ook op onregelmatige dagen. Het verbruik tussen twee aflezingen wordt gelijkmatig over de dagen verdeeld. Voorbeeld (`voorbeeld/meterstanden.csv`):

```
datum;gas (m3);stroom normaal (kWh);stroom dal (kWh);teruglevering (kWh)
01-01-2026;4210,5;12040;10980;3120
01-02-2026;4402,1;12188;11105;3155
```

### Slimme meter / P1-lezer

Exports van bijvoorbeeld HomeWizard of P1 Monitor werken direct, zowel met standen als met verbruik per dag of uur. Zie `voorbeeld/p1_verbruik_per_dag.csv`.

### Exports van je leverancier

**ENGIE** ("Export verbruiken", verbruik per uur met kolommen `Datum, EAN, Verbruik, Type, Tarief`) werkt direct. Zie `voorbeeld/engie_export.csv`. Ook andere exports in deze "lange" vorm (een kolom `Type` met Gas/Elektriciteit/Teruglevering en een kolom `Verbruik`) worden herkend.

Eneco, Vattenfall, Essent en anderen laten je in de app of op Mijn-omgeving je verbruik of meterstanden downloaden als CSV. Werkt het niet meteen, dan heet een kolom vaak net anders. Hernoem die kolomkop dan naar `datum`, `gas` of `stroom`.

## Tarieven

Pas `tarieven.toml` aan met de prijzen uit je contract. Dit bestand wordt automatisch gebruikt als het in de map staat waar je het script draait. Een ander bestand kan ook: `--tarieven ander.toml`.

| Instelling | Betekenis |
|---|---|
| `stroom_per_kwh` | all-in prijs per kWh (incl. energiebelasting en btw) |
| `teruglevering_per_kwh` | vergoeding per teruggeleverde kWh (met salderen gelijk aan stroomprijs) |
| `gas_per_m3` | all-in prijs per m3 |
| `vaste_kosten_per_maand` | vastrecht leverancier plus netbeheerkosten, stroom en gas samen |
| `vermindering_energiebelasting_per_jaar` | belastingkorting, wordt per maand verrekend |

De waarden in het bestand zijn voorbeelden, geen actuele prijzen. Let op: salderen stopt per 1 januari 2027. Zet `teruglevering_per_kwh` dan op de terugleververgoeding van je leverancier.

Teruglevering wordt per maand helemaal tegen `teruglevering_per_kwh` verrekend. Lever je over een heel jaar meer terug dan je afneemt, dan krijg je voor dat overschot in het echt alleen de (lagere) terugleververgoeding. Je jaartotaal valt dan te gunstig uit.

Vaste kosten worden naar rato berekend als een maand maar deels in je data zit.

## Tests

```bash
python -m pytest
```
