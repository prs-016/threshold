"""CalCOFI bottle data (dissolved oxygen, nitrate) via ERDDAP tabledap.

California Current only: CalCOFI samples a fixed station grid off southern
and central California about four times a year.

Request (ERDDAP tabledap ``.csv``; the dataset id and variable names need a
live check, all are configurable):

    {CALCOFI_ERDDAP_BASE_URL or ERDDAP_BASE_URL}/tabledap/{CALCOFI_DATASET}.csv?
        time,latitude,longitude,{depth},{o2},{no3}
        &time>={CALCOFI_START}&latitude>=..&latitude<=..&longitude>=..&longitude<=..
        &{depth}>={CALCOFI_DEPTH_MIN_M}&{depth}<={CALCOFI_DEPTH_MAX_M}

with the region's bounding box from ``REGION_META``. Answer: a header row,
a units row (``UTC,degrees_north,degrees_east,m,ml/L,umol/L``) and one row
per bottle. Missing values are ``NaN`` or empty.

Bottles are grouped into cruises: casts less than CRUISE_GAP_DAYS apart
belong to the same cruise, and a cruise is dated by its LAST cast day (the
day its observations are complete). Per cruise, every bottle in the depth
band counts once: mean O2 (ml/L) and mean nitrate (µmol/L), each over the
bottles that have it. The nitrate anomaly is the cruise mean minus the mean
of the same calendar quarter in other years (at least three years);
otherwise None. O2 is used as measured (ml/L): the score's hypoxia scale is
absolute.

Values are stored on the cruise date only and are never copied onto other
days. Scoring reads the most recent value within OCEAN_SPARSE_WINDOW_DAYS.
"""
from __future__ import annotations

from datetime import date
from typing import Optional

import httpx

from config import settings
from score_pipeline import REGION_META

from . import climatology
from .common import SourceError, to_float
from .erddap import column, encode_query, no_matching_results, parse_day, read_csv

SOURCE = "calcofi_bottle"
REGIONS = ("california_current",)
CRUISE_GAP_DAYS = 10

O2_RANGE = (0.0, 12.0)        # ml/L
NO3_RANGE = (0.0, 60.0)       # µmol/L
DEPTH_RANGE = (0.0, 6000.0)   # m


def base_url() -> str:
    return (settings.calcofi_erddap_base_url or settings.erddap_base_url).rstrip("/")


def dataset_url() -> str:
    return f"{base_url()}/tabledap/{settings.calcofi_dataset}.csv"


def request_url(region_id: str = "california_current") -> str:
    meta = REGION_META[region_id]
    (lat0, lat1), (lon0, lon1) = meta["lat"], meta["lon"]
    depth, o2, no3 = settings.calcofi_depth_var, settings.calcofi_o2_var, settings.calcofi_no3_var
    query = "&".join([
        f"time,latitude,longitude,{depth},{o2},{no3}",
        f"time>={settings.calcofi_start}T00:00:00Z",
        f"latitude>={lat0}", f"latitude<={lat1}",
        f"longitude>={lon0}", f"longitude<={lon1}",
        f"{depth}>={settings.calcofi_depth_min_m:g}", f"{depth}<={settings.calcofi_depth_max_m:g}",
    ])
    return f"{dataset_url()}?{encode_query(query)}"


def fetch(client: httpx.Client, region_id: str = "california_current") -> str:
    response = client.get(request_url(region_id))
    if response.status_code == 404 and no_matching_results(response.text):
        raise SourceError("CalCOFI: no matching results in the region box")
    response.raise_for_status()
    return response.text


def parse(content: str) -> list[dict]:
    """Bottles in the configured depth band: {date, depth_m, o2_ml_l, nitrate_umol_l}."""
    header, body = read_csv(content, "CalCOFI")
    t_col = column(header, ("time", "date", "datetime"))
    d_col = column(header, (settings.calcofi_depth_var, "depthm", "depth"))
    o_col = column(header, (settings.calcofi_o2_var, "o2ml_l", "o2", "oxygen"))
    n_col = column(header, (settings.calcofi_no3_var, "no3um", "no3", "nitrate"))
    if t_col is None or d_col is None or (o_col is None and n_col is None):
        raise SourceError(f"CalCOFI: header lacks time/depth/O2/nitrate columns: {header}")
    lo, hi = settings.calcofi_depth_min_m, settings.calcofi_depth_max_m
    bottles = []
    for row in body:
        needed = max(c for c in (t_col, d_col, o_col, n_col) if c is not None)
        if len(row) <= needed:
            continue
        day = parse_day(row[t_col])
        depth = to_float(row[d_col], *DEPTH_RANGE)
        if day is None or depth is None or depth < lo or depth > hi:
            continue
        o2 = to_float(row[o_col], *O2_RANGE) if o_col is not None else None
        no3 = to_float(row[n_col], *NO3_RANGE) if n_col is not None else None
        if o2 is None and no3 is None:
            continue
        bottles.append({"date": day, "depth_m": depth, "o2_ml_l": o2, "nitrate_umol_l": no3})
    if not bottles:
        raise SourceError("CalCOFI: no bottles with O2 or nitrate in the depth band")
    return bottles


def _mean(values: list[float]) -> Optional[float]:
    return round(sum(values) / len(values), 4) if values else None


def cruises(bottles: list[dict], region_id: str = "california_current", gap_days: int = CRUISE_GAP_DAYS) -> list[dict]:
    """Group bottles into cruises (casts < gap_days apart) and average each cruise."""
    groups: list[list[dict]] = []
    for b in sorted(bottles, key=lambda b: b["date"]):
        if groups and (b["date"] - groups[-1][-1]["date"]).days < gap_days:
            groups[-1].append(b)
        else:
            groups.append([b])
    out = []
    for g in groups:
        o2 = [b["o2_ml_l"] for b in g if b["o2_ml_l"] is not None]
        no3 = [b["nitrate_umol_l"] for b in g if b["nitrate_umol_l"] is not None]
        out.append({
            "region_id": region_id,
            "date": g[-1]["date"].isoformat(),
            "start_date": g[0]["date"].isoformat(),
            "o2_ml_l": _mean(o2),
            "nitrate_umol_l": _mean(no3),
            "bottles": len(g),
        })
    return out


def add_anomalies(rows: list[dict], min_years: int = climatology.MIN_YEARS) -> list[dict]:
    """Set nitrate_anomaly per cruise vs the same calendar quarter in other years."""
    with_no3 = [r for r in rows if r["nitrate_umol_l"] is not None]
    points = [(date.fromisoformat(r["date"]), r["nitrate_umol_l"]) for r in with_no3]
    for r in rows:
        r["nitrate_anomaly"] = None
    for row, anomaly in zip(with_no3, climatology.anomalies(points, climatology.quarter_of, min_years)):
        row["nitrate_anomaly"] = anomaly
    return rows


def latest(rows: list[dict], n: Optional[int] = None) -> list[dict]:
    n = settings.calcofi_store_cruises if n is None else n
    return sorted(rows, key=lambda r: r["date"])[-n:] if n > 0 else []
