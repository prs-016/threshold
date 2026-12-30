"""NOAA Coral Reef Watch 5km Regional Virtual Station time series.

Format (from CRW's documentation of the Virtual Station text files; needs a
live check): a block of metadata lines (station name, polygon centre, ...),
then one whitespace-separated header line that starts with ``YYYY``, then one
row per day, e.g.

    YYYY MM DD SST_MIN SST_MAX SST@90th_HS SSTA@90th_HS 90th_HS>0 DHW_from_90th_HS>1 BAA_7day_max
    2026 11 01 26.81 28.12 27.95 0.42 0.00 1.10 1

Columns are located by name from the header line, so a different order (or
plain names such as SST / SSTA / HS / DHW / BAA) still parses. Values:
SST in °C, SSTA = SST anomaly vs daily climatology (°C), HotSpot (°C),
Degree Heating Weeks (°C-weeks) and the 7-day maximum Bleaching Alert Area
level (0 = no stress, 1 = watch, 2 = warning, 3+ = alert levels).
"""
from __future__ import annotations

import re
from datetime import date
from typing import Optional

import httpx

from .common import SourceError, to_float
from .config import CRW_VS_BASE_URL

SOURCE = "noaa_crw"

# Normalised header name -> field. First match in each list wins.
_ALIASES: dict[str, list[str]] = {
    "year": ["yyyy", "year"],
    "month": ["mm", "month"],
    "day": ["dd", "day"],
    "date": ["date", "yyyymmdd"],
    "sst_c": ["sst90thhs", "sst", "sstmean", "sstmax"],
    "sst_anomaly": ["ssta90thhs", "ssta", "sstanomaly"],
    "hotspot": ["90thhs0", "hs0", "hs", "hotspot"],
    "dhw": ["dhwfrom90thhs1", "dhw"],
    "baa": ["baa7daymax", "baa7day", "baa"],
}

_RANGES = {
    "sst_c": (-5.0, 40.0),
    "sst_anomaly": (-15.0, 15.0),
    "hotspot": (0.0, 20.0),
    "dhw": (0.0, 60.0),
    "baa": (0.0, 10.0),
}


def station_url(station: str) -> str:
    return f"{CRW_VS_BASE_URL}{station}.txt"


def fetch(client: httpx.Client, station: str) -> str:
    response = client.get(station_url(station))
    response.raise_for_status()
    return response.text


def _norm(name: str) -> str:
    return re.sub(r"[^a-z0-9]", "", name.lower())


def _column_map(header: list[str]) -> dict[str, int]:
    normed = [_norm(h) for h in header]
    out: dict[str, int] = {}
    for field, aliases in _ALIASES.items():
        for alias in aliases:
            if alias in normed and normed.index(alias) not in out.values():
                out[field] = normed.index(alias)
                break
    return out


def parse(content: str, region_id: str, station: str, since: Optional[date] = None) -> list[dict]:
    """Daily rows for one station. Raises SourceError when no header/rows are found."""
    lines = content.splitlines()
    header_idx = None
    for i, line in enumerate(lines):
        tokens = line.split()
        if not tokens or _norm(tokens[0]) not in ("yyyy", "year", "date", "yyyymmdd"):
            continue
        if any(k in _column_map(tokens) for k in ("sst_c", "sst_anomaly", "dhw", "baa")):
            header_idx = i  # skips metadata such as "Date created: ..."
            break
    if header_idx is None:
        raise SourceError(f"CRW {station}: no header line starting with YYYY")
    header = lines[header_idx].split()
    cols = _column_map(header)
    has_ymd = all(k in cols for k in ("year", "month", "day"))
    if not has_ymd and "date" not in cols:
        raise SourceError(f"CRW {station}: header has no date columns: {header}")
    if not any(k in cols for k in ("sst_c", "sst_anomaly", "dhw", "baa")):
        raise SourceError(f"CRW {station}: header has no SST/SSTA/DHW/BAA columns: {header}")

    rows: list[dict] = []
    for line in lines[header_idx + 1:]:
        tokens = line.split()
        if len(tokens) < len(header):
            continue
        try:
            if has_ymd:
                day = date(int(tokens[cols["year"]]), int(tokens[cols["month"]]), int(tokens[cols["day"]]))
            else:
                raw = tokens[cols["date"]].replace("-", "")
                day = date(int(raw[:4]), int(raw[4:6]), int(raw[6:8]))
        except (ValueError, IndexError):
            continue
        if since is not None and day < since:
            continue
        row = {"region_id": region_id, "station": station, "date": day.isoformat()}
        for field in ("sst_c", "sst_anomaly", "hotspot", "dhw", "baa"):
            row[field] = to_float(tokens[cols[field]], *_RANGES[field]) if field in cols else None
        rows.append(row)
    if not rows:
        raise SourceError(f"CRW {station}: header found but no data rows")
    return rows


def combine_stations(rows: list[dict]) -> list[dict]:
    """One row per (region, date): mean of SST/SSTA/HotSpot/DHW across the
    region's stations, maximum of the Bleaching Alert Area level."""
    grouped: dict[tuple[str, str], list[dict]] = {}
    for r in rows:
        grouped.setdefault((r["region_id"], r["date"]), []).append(r)
    out = []
    for (region_id, day), items in sorted(grouped.items()):
        merged = {"region_id": region_id, "date": day, "stations": "+".join(sorted({i["station"] for i in items}))}
        for field in ("sst_c", "sst_anomaly", "hotspot", "dhw"):
            vals = [i[field] for i in items if i[field] is not None]
            merged[field] = round(sum(vals) / len(vals), 4) if vals else None
        baas = [i["baa"] for i in items if i["baa"] is not None]
        merged["baa"] = max(baas) if baas else None
        out.append(merged)
    return out


# ── Station metadata (name and polygon centre) ─────────────────────────────
# The station files start with label lines such as "Name:", "Polygon Middle
# Longitude:" and "Polygon Middle Latitude:", each followed by its value on
# the same line or the next non-empty one. Anything not found stays None.
_META_LABELS = {
    "name": ("name",),
    "lon": ("polygonmiddlelongitude", "polygoncenterlongitude", "polygoncentrelongitude", "longitude", "lon"),
    "lat": ("polygonmiddlelatitude", "polygoncenterlatitude", "polygoncentrelatitude", "latitude", "lat"),
}


def parse_meta(content: str) -> dict:
    """{"name", "lat", "lon"} from a station file's header block (before the data
    header line). Values the file does not give are None; coordinates outside
    the valid range are dropped, never guessed."""
    out: dict = {"name": None, "lat": None, "lon": None}
    lines = content.splitlines()
    for i, line in enumerate(lines):
        tokens = line.split()
        if tokens and _norm(tokens[0]) in ("yyyy", "year", "yyyymmdd"):
            break  # data header reached
        if ":" not in line:
            continue
        label, _, rest = line.partition(":")
        key = _norm(label)
        field = next((f for f, names in _META_LABELS.items() if key in names), None)
        if field is None or out[field] is not None:
            continue
        value = rest.strip()
        if not value:
            nxt = next((ln.strip() for ln in lines[i + 1:i + 3] if ln.strip()), "")
            value = "" if ":" in nxt else nxt
        if not value:
            continue
        if field == "name":
            out["name"] = value[:200]
        else:
            limit = 90.0 if field == "lat" else 180.0
            out[field] = to_float(value.split()[0], -limit, limit)
    return out
