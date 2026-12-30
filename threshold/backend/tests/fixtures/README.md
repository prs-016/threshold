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
