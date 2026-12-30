# Test fixtures

Each file follows the documented response format of one ingestion source
(see the module docstrings in `backend/ingest/`). The numbers in them are
synthetic test values for parser and pipeline tests. They are never loaded
by the app outside the test suite and are not real observations.

- `crw_vs_station.txt`, `crw_vs_alt_columns.txt`: NOAA Coral Reef Watch virtual station text
- `co2_daily_mlo.csv`: NOAA GML Mauna Loa daily CO2 CSV
- `open_meteo_marine.json`: Open-Meteo Marine API hourly SST
- `gdelt_*.json`, `gdelt_error.txt`: GDELT DOC 2.0 timelinevolraw, timelinetone, artlist and a plain-text error
- `propublica_orgs.json`: ProPublica Nonprofit Explorer v2 organization payloads keyed by EIN
  (the third one deliberately has a name that does not match ours)
- `solana_pay_transfer_tx.json`: a synthetic devnet Solana Pay USDC transfer as solana-py returns
  getTransaction (jsonParsed) and getSignaturesForAddress; keys come from fixed test seeds

- `erddap_chl_griddap.csv`: ERDDAP griddap `.csv` (header, units row, `NaN` cells) for monthly
  chlorophyll-a, 2x2 cells, Jan 2022 - Nov 2026. Box mean = 0.2 + 0.01*month + 0.05*(year-2022);
  March 2023 is all `NaN` and June 2024 has one out-of-range cell.
- `calcofi_bottle_tabledap.csv`: ERDDAP tabledap `.csv` for CalCOFI bottles: four cruises a year
  (casts on the 8th, 12th, 17th of Jan/Apr/Jul/Oct, 2022-2026), bottles at 0-50 m plus a missing
  nitrate, a -999 fill row and a 75 m bottle outside the band.

