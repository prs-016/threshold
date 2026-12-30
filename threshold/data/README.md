# THRESHOLD data

THRESHOLD shows only real public data. Nothing in the app is generated or
estimated to fill a gap: a value no source provides is stored as NULL and the
UI shows "no data".

## Sources

| Source | What it gives | Used for | Notes |
|---|---|---|---|
| [NOAA Coral Reef Watch 5km virtual stations](https://coralreefwatch.noaa.gov/product/vs/map.php) | Daily SST, SST anomaly, HotSpot, Degree Heating Weeks, 7-day max Bleaching Alert Area | `region_features` (sst_c, sst_anomaly, hotspot, dhw_current, bleaching_alert_level) | Several stations per region are averaged (BAA takes the maximum). Station file names in `backend/ingest/config.py` are marked GUESS until checked live. California Current and Baltic Sea have no reef station. |
| [Open-Meteo Marine API](https://open-meteo.com/en/docs/marine-weather-api) | Hourly sea surface temperature, averaged per UTC day | `region_features.sst_c` only where CRW has no value | No climatology, so no anomaly and no score contribution. Only past days are kept. |
| [NOAA GML Mauna Loa daily CO₂](https://gml.noaa.gov/ccgg/trends/data.html) | Daily mean CO₂ (ppm) | `co2_daily`, joined to `region_features.co2_regional_ppm` on the same date only | A single **global background** value from Hawaii, applied to every region. Not a regional measurement. Days without a value stay NULL. |
| [GDELT DOC 2.0 API](https://blog.gdeltproject.org/gdelt-doc-2-0-api-debuts/) | Daily article counts, average tone, recent headlines for each region's keyword query | `gdelt_daily`, `media_attention`, `news_reports`, `region_features.conflict_index` | `conflict_index` is a **proxy**: news tone mapped to 0–1 (negative tone → higher). It is not a measure of conflict. Headlines carry no summary or urgency score. |
| [ProPublica Nonprofit Explorer API v2](https://projects.propublica.org/nonprofits/api) | IRS name, city, state, ruling year, latest revenue, 501(c) subsection for an EIN | `charity_registry` verification | A charity is shown only when its EIN exists and the IRS name matches. Eligibility for disbursement = verified and 501(c)(3). |

Not covered by any source above, so always NULL for now: dissolved oxygen,
chlorophyll and nitrate anomalies, population affected, charity ratings, and
counterfactual cost figures. The threshold score is computed over the inputs
that exist (weights renormalised) and every region reports `data_coverage`,
the share of the score's weight that was measured. A region needs at least
one measurement taken in the region (CO₂ and news tone alone do not count).

## Static reference data (`backend/seed.py`)

Region names and coordinates, the project's funding round targets (raised
amount starts at 0), charity names and EINs (hidden until verified), and real
historical events with their years for the counterfactual cases (costs,
dates and source links NULL until a sourced figure is added).

## How data gets in

- **Live ingestion.** `INGEST_ON_STARTUP=true` runs every source in a
  background task after startup when the data is empty or older than
  `INGEST_STALE_HOURS` (48 by default). The API answers meanwhile.
  `POST /api/v1/admin/ingest` (header `X-Admin-Token`) runs it on demand
  (`?sync=true` waits for the result). From the command line:
  `cd threshold/backend && python -m ingest`.
- **Status.** `GET /api/v1/admin/data-sources` lists each source's last
  success, last error and row count. `/health` reports `data_mode`:
  `live`, `stale` (older than 48 h) or `empty`.
- **Snapshot.** `cd threshold/backend && python -m ingest --snapshot` fetches
  every source and writes `threshold/data/snapshot/*.csv` plus
  `manifest.json` (fetch time, source URLs, errors). On startup, an empty
  database loads the snapshot first, so a fresh deploy has real (dated) data
  before live ingestion finishes. Its rows are recorded as
  `snapshot:<source>` in `data_sources`. Set `SNAPSHOT_DIR` to use another
  folder. No snapshot is committed yet: create one on a machine with internet
  access and commit the folder.
- **Format check.** `python scripts/check_sources.py` (from `threshold/`)
  fetches each source once, parses it and prints row counts, the first rows
  and every error; exit code 1 on any failure.

## Formats that still need a live check

The parsers were written from each source's documentation and tested on
fixtures in that format (`backend/tests/fixtures/`), without network access.
Run `scripts/check_sources.py` once on the deploy and fix anything it flags:

1. CRW station file names (all marked GUESS) and the column header names.
2. Open-Meteo: that `sea_surface_temperature` is served as an hourly variable
   for the chosen points.
3. GML CO₂: the column order `year,month,day,decimal,ppm`.
4. GDELT: `timespan=3months`, `timelinevolraw` value/norm fields, and the
   per-day step size.
5. ProPublica: the `ruling_date` format and `filings_with_data.totrevenue`.
