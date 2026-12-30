"""Satellite chlorophyll-a from a NOAA CoastWatch ERDDAP griddap dataset.

Request (ERDDAP griddap ``.csv``; the default dataset and variable need a
live check, both are configurable):

    {ERDDAP_BASE_URL}/griddap/{ERDDAP_CHL_DATASET}.csv?
        {ERDDAP_CHL_VARIABLE}[(start):1:(last)][(altitude)][(lat0):1:(lat1)][(lon0):1:(lon1)]

The altitude bracket is left out when ERDDAP_CHL_ALTITUDE is empty. The box
is ERDDAP_BOX_HALF_DEG either side of the region's open-water point
(``MARINE_POINTS``; several region centres are on land). If the dataset
stores latitude north-to-south, ERDDAP rejects a south-to-north range, so a
4xx answer is retried once with the latitude range reversed.

Answer: ``time,altitude,latitude,longitude,chlor_a`` header, a units row,
then one row per grid cell and time step (``NaN`` over land or cloud).
Columns are found by name, so a dataset without altitude, or one that calls
the variable ``chlorophyll``, still parses.

Per time step the non-missing cells are averaged (mg m-3). The anomaly is
that mean minus the region's own mean for the same calendar month in other
years (at least three); with less history it is None and only the raw
value is stored.
"""
from __future__ import annotations

from datetime import date
from typing import Optional

import httpx

from config import settings

from . import climatology
from .common import SourceError, to_float
from .erddap import column, encode_query, no_matching_results, parse_day, read_csv

SOURCE = "noaa_coastwatch_chl"

CHL_RANGE = (0.0, 100.0)  # mg m-3; satellite retrievals above ~100 are artefacts


def base_url() -> str:
    return settings.erddap_base_url.rstrip("/")


def dataset_url() -> str:
    return f"{base_url()}/griddap/{settings.erddap_chl_dataset}.csv"


def box(lat: float, lon: float, half: Optional[float] = None) -> tuple[float, float, float, float]:
    half = settings.erddap_box_half_deg if half is None else half
    return (round(lat - half, 4), round(lat + half, 4), round(lon - half, 4), round(lon + half, 4))


def request_url(lat: float, lon: float, lat_descending: bool = False) -> str:
    lat0, lat1, lon0, lon1 = box(lat, lon)
    if lat_descending:
        lat0, lat1 = lat1, lat0
    parts = [f"[({settings.erddap_chl_start}T00:00:00Z):1:(last)]"]
    if settings.erddap_chl_altitude.strip():
        parts.append(f"[({settings.erddap_chl_altitude.strip()})]")
    parts.append(f"[({lat0}):1:({lat1})]")
    parts.append(f"[({lon0}):1:({lon1})]")
    query = settings.erddap_chl_variable + "".join(parts)
    return f"{dataset_url()}?{encode_query(query)}"


# ERDDAP builds griddap answers on the fly and can take well over the 20 s
# default for a multi-year request, so these requests get a longer timeout.
ERDDAP_TIMEOUT_S = 90.0


def fetch(client: httpx.Client, lat: float, lon: float) -> str:
    response = client.get(request_url(lat, lon), timeout=ERDDAP_TIMEOUT_S)
    if response.status_code in (400, 404) and not no_matching_results(response.text):
        response = client.get(request_url(lat, lon, lat_descending=True), timeout=ERDDAP_TIMEOUT_S)
    if response.status_code == 404 and no_matching_results(response.text):
        raise SourceError("ERDDAP chlorophyll: no matching results in the box")
    response.raise_for_status()
    return response.text


def parse(content: str, region_id: str) -> list[dict]:
    """One row per time step: mean chlorophyll over the cells that have a value."""
    header, body = read_csv(content, "ERDDAP chlorophyll")
    t_col = column(header, ("time",))
    v_col = column(header, (settings.erddap_chl_variable, "chlor_a", "chlorophyll", "chla"))
    if t_col is None or v_col is None:
        raise SourceError(f"ERDDAP chlorophyll: header has no time/chlorophyll columns: {header}")
    cells: dict[str, list[float]] = {}
    for row in body:
        if len(row) <= max(t_col, v_col):
            continue
        day = parse_day(row[t_col])
        if day is None:
            continue
        value = to_float(row[v_col], *CHL_RANGE)
        bucket = cells.setdefault(day.isoformat(), [])
        if value is not None:
            bucket.append(value)
    if not cells:
        raise SourceError("ERDDAP chlorophyll: no data rows")
    return [
        {
            "region_id": region_id, "date": day,
            "chlorophyll_mg_m3": round(sum(vals) / len(vals), 4), "cells": len(vals),
        }
        for day, vals in sorted(cells.items()) if vals
    ]


def add_anomalies(rows: list[dict], min_years: int = climatology.MIN_YEARS) -> list[dict]:
    """Set chlorophyll_anomaly per row (rows of ONE region), vs the same calendar month in other years."""
    points = [(date.fromisoformat(r["date"]), r["chlorophyll_mg_m3"]) for r in rows]
    for row, anomaly in zip(rows, climatology.anomalies(points, climatology.month_of, min_years)):
        row["chlorophyll_anomaly"] = anomaly
    return rows
