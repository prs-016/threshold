"""Which real data each region pulls, and where from.

Everything marked GUESS has not been checked against the live host (the
workspace that wrote this code could not reach it). Run
``python scripts/check_sources.py`` (from threshold/) on a machine with
internet access and fix any entry that 404s or returns nothing.
"""
from __future__ import annotations

from config import settings

# ── NOAA Coral Reef Watch 5km Regional Virtual Stations ────────────────────
# Documented layout: one plain-text file per station under
#   https://coralreefwatch.noaa.gov/product/vs/data/<station>.txt
# The base URL comes from CRW's Virtual Station pages. The STATION FILE NAMES
# below are GUESSES based on CRW's naming style (lower case, underscores) and
# must be confirmed against https://coralreefwatch.noaa.gov/product/vs/map.php.
# Regions without coral reefs (California Current, Baltic Sea) have no CRW
# station; they use the Open-Meteo SST fallback only.
CRW_VS_BASE_URL = "https://coralreefwatch.noaa.gov/product/vs/data/"

CRW_STATIONS: dict[str, list[str]] = {
    "great_barrier_reef": [  # GUESS
        "northern_great_barrier_reef",
        "central_great_barrier_reef",
        "southern_great_barrier_reef",
    ],
    "coral_triangle": ["sulawesi", "west_papua"],              # GUESS
    "mekong_delta": ["southern_vietnam"],                      # GUESS
    "arabian_sea": ["lakshadweep", "maldives"],                # GUESS
    "bengal_bay": ["andaman", "great_nicobar"],                # checked on CRW data page Dec 2026
    "california_current": [],
    "gulf_of_mexico": ["flower_garden"],                       # checked on CRW data page Dec 2026
    "baltic_sea": [],
}

# ── Open-Meteo Marine API (fallback SST, raw °C only) ─────────────────────
# Documented endpoint: https://marine-api.open-meteo.com/v1/marine with the
# hourly variable sea_surface_temperature. Points are open-water locations
# near each region centre (several centroids in REGION_META fall on land);
# Open-Meteo returns nulls on land, which would be stored as NULL.
OPEN_METEO_URL = "https://marine-api.open-meteo.com/v1/marine"

MARINE_POINTS: dict[str, tuple[float, float]] = {
    "great_barrier_reef": (-18.2, 147.7),
    "coral_triangle": (-5.5, 127.0),     # Banda Sea (centroid -2.4,122.2 is near land)
    "mekong_delta": (9.3, 106.9),        # offshore of the delta (centroid is on land)
    "arabian_sea": (15.5, 65.2),
    "bengal_bay": (14.5, 88.3),
    "california_current": (34.0, -121.0),
    "gulf_of_mexico": (25.3, -90.4),
    "baltic_sea": (58.6, 19.3),
}

# ── NOAA GML Mauna Loa daily CO2 ───────────────────────────────────────────
# Documented file; a GLOBAL background value applied to every region.
GML_CO2_DAILY_URL = "https://gml.noaa.gov/webdata/ccgg/trends/co2/co2_daily_mlo.csv"

# ── GDELT DOC 2.0 API ──────────────────────────────────────────────────────
# Documented at https://blog.gdeltproject.org/gdelt-doc-2-0-api-debuts/
GDELT_DOC_URL = "https://api.gdeltproject.org/api/v2/doc/doc"
GDELT_TIMESPAN = "3months"

GDELT_QUERIES: dict[str, str] = {
    "great_barrier_reef": '"Great Barrier Reef"',
    "coral_triangle": '("Coral Triangle" OR "Banda Sea" OR "Celebes Sea")',
    "mekong_delta": '"Mekong Delta"',
    "arabian_sea": '"Arabian Sea"',
    "bengal_bay": '"Bay of Bengal"',
    "california_current": '("California Current" OR "California coast" OR "Monterey Bay")',
    "gulf_of_mexico": '"Gulf of Mexico"',
    "baltic_sea": '"Baltic Sea"',
}

# ── NOAA CoastWatch ERDDAP (chlorophyll) and CalCOFI (O2, nitrate) ─────────
# Base URL, dataset ids and variable names live in config.Settings
# (ERDDAP_* and CALCOFI_* env vars) because they are the parts most likely to
# need a change after the live check. Chlorophyll uses the MARINE_POINTS
# above (open water); CalCOFI uses the California Current box in REGION_META.

# ── ProPublica Nonprofit Explorer API v2 ───────────────────────────────────
# Documented at https://projects.propublica.org/nonprofits/api
PROPUBLICA_ORG_URL = "https://projects.propublica.org/nonprofits/api/v2/organizations/{ein}.json"


def crw_stations() -> dict[str, list[str]]:
    """CRW_STATIONS, with the CRW_STATIONS env var (if set) replacing listed regions.

    Format: "region:station1|station2,region2:station3".
    """
    stations = {k: list(v) for k, v in CRW_STATIONS.items()}
    for part in settings.crw_stations.split(","):
        if ":" not in part:
            continue
        region, names = part.split(":", 1)
        region = region.strip()
        if region in stations:
            stations[region] = [n.strip() for n in names.split("|") if n.strip()]
    return stations
