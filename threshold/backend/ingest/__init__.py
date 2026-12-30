"""Real public data ingestion for THRESHOLD.

Sources (each a module with fetch() and a pure parse()):
  crw         NOAA Coral Reef Watch 5km virtual stations (SST, SSTA, HotSpot, DHW, BAA)
  co2         NOAA GML Mauna Loa daily CO2 (global background)
  open_meteo  Open-Meteo Marine API SST (raw °C fallback)
  gdelt       GDELT DOC 2.0 news volume, tone (conflict proxy) and headlines
  propublica  ProPublica Nonprofit Explorer EIN verification
  chlorophyll NOAA CoastWatch ERDDAP griddap satellite chlorophyll-a (raw + monthly anomaly)
  calcofi     CalCOFI bottle O2 and nitrate via ERDDAP tabledap (California Current, per cruise)

Nothing here runs at import. See runner.run_ingestion and snapshot.load_snapshot.
"""
