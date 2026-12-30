"""NOAA GML Mauna Loa daily mean CO2.

Format (documented in the file's own '#' header; needs a live check): comment
lines starting with '#', then rows ``year,month,day,decimal_date,co2_ppm``,
e.g. ``2026,11,30,2026.9137,425.31``. There may also be a plain header row
(year,month,day,...), which is skipped. Missing values are negative (-999.99).

This is a single GLOBAL background series (Mauna Loa, Hawaii). It is stored
once and applied to every region as co2_regional_ppm; it is not a regional
measurement.
"""
from __future__ import annotations

from datetime import date
from typing import Optional

import httpx

from .common import SourceError, to_float
from .config import GML_CO2_DAILY_URL

SOURCE = "noaa_gml_co2"


def fetch(client: httpx.Client) -> str:
    response = client.get(GML_CO2_DAILY_URL)
    response.raise_for_status()
    return response.text


def parse(content: str, since: Optional[date] = None) -> list[dict]:
    rows = []
    for line in content.splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        parts = [p.strip() for p in line.split(",")]
        if len(parts) < 5:
            continue
        try:
            day = date(int(parts[0]), int(parts[1]), int(parts[2]))
        except ValueError:
            continue  # header row
        ppm = to_float(parts[4], 250.0, 600.0)
        if ppm is None or (since is not None and day < since):
            continue
        rows.append({"date": day.isoformat(), "ppm": ppm})
    if not rows:
        raise SourceError("GML CO2: no data rows")
    return rows
