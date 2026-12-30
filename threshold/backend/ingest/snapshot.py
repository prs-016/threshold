"""Write and load CSV snapshots of parsed source data.

``python -m ingest --snapshot`` (run from threshold/backend on a machine with
internet access) fetches every source and writes threshold/data/snapshot/
*.csv plus manifest.json. On startup, an empty database loads the snapshot
first so the app has real (if dated) data before live ingestion finishes.
"""
from __future__ import annotations

import csv
import json
import logging
from pathlib import Path
from typing import Optional

from sqlalchemy.engine import Engine

from database import set_app_meta

from . import calcofi, chlorophyll, co2, crw, gdelt, open_meteo, propublica
from .config import GDELT_QUERIES, GML_CO2_DAILY_URL, MARINE_POINTS, OPEN_METEO_URL, crw_stations
from .runner import Collected, store_all

logger = logging.getLogger(__name__)

MANIFEST = "manifest.json"

# file name -> (Collected attribute, columns, numeric columns, int columns)
FILES = {
    "noaa_crw.csv": ("crw", ["region_id", "station", "date", "sst_c", "sst_anomaly", "hotspot", "dhw", "baa"],
                     {"sst_c", "sst_anomaly", "hotspot", "dhw", "baa"}, set()),
    "open_meteo_marine.csv": ("open_meteo", ["region_id", "date", "sst_c"], {"sst_c"}, set()),
    "noaa_gml_co2.csv": ("co2", ["date", "ppm"], {"ppm"}, set()),
    "gdelt_daily.csv": ("gdelt_daily", ["region_id", "date", "article_count", "total_articles", "volume_intensity", "avg_tone"],
                        {"article_count", "total_articles", "volume_intensity", "avg_tone"}, set()),
    "gdelt_articles.csv": ("gdelt_articles", ["id", "region_id", "title", "url", "date", "domain", "language", "sourcecountry"],
                           set(), set()),
    "propublica_nonprofits.csv": ("propublica", ["ein", "not_found", "verified_name", "city", "state", "ruling_year",
                                                 "latest_revenue", "latest_revenue_year", "subsection_code"],
                                  {"latest_revenue"}, {"ruling_year", "latest_revenue_year", "subsection_code"}),
    "noaa_coastwatch_chl.csv": ("chlorophyll", ["region_id", "date", "chlorophyll_mg_m3", "chlorophyll_anomaly", "cells"],
                                {"chlorophyll_mg_m3", "chlorophyll_anomaly"}, {"cells"}),
    "calcofi_bottle.csv": ("calcofi", ["region_id", "date", "start_date", "o2_ml_l", "nitrate_umol_l", "nitrate_anomaly",
                                       "bottles"],
                           {"o2_ml_l", "nitrate_umol_l", "nitrate_anomaly"}, {"bottles"}),
}

SOURCE_FILES = {
    crw.SOURCE: ["noaa_crw.csv"],
    open_meteo.SOURCE: ["open_meteo_marine.csv"],
    co2.SOURCE: ["noaa_gml_co2.csv"],
    gdelt.SOURCE: ["gdelt_daily.csv", "gdelt_articles.csv"],
    propublica.SOURCE: ["propublica_nonprofits.csv"],
    chlorophyll.SOURCE: ["noaa_coastwatch_chl.csv"],
    calcofi.SOURCE: ["calcofi_bottle.csv"],
}


def _source_urls() -> dict[str, list[str]]:
    from .config import CRW_VS_BASE_URL, GDELT_DOC_URL, PROPUBLICA_ORG_URL

    return {
        crw.SOURCE: [f"{CRW_VS_BASE_URL}{s}.txt" for stations in crw_stations().values() for s in stations],
        open_meteo.SOURCE: [f"{OPEN_METEO_URL}?latitude={lat}&longitude={lon}&hourly=sea_surface_temperature"
                            for lat, lon in MARINE_POINTS.values()],
        co2.SOURCE: [GML_CO2_DAILY_URL],
        gdelt.SOURCE: [f"{GDELT_DOC_URL} query={q}" for q in GDELT_QUERIES.values()],
        propublica.SOURCE: [PROPUBLICA_ORG_URL],
        chlorophyll.SOURCE: [chlorophyll.request_url(lat, lon) for lat, lon in MARINE_POINTS.values()],
        calcofi.SOURCE: [calcofi.request_url(r) for r in calcofi.REGIONS],
    }


def write_snapshot(data: Collected, directory: Path) -> dict:
    directory.mkdir(parents=True, exist_ok=True)
    urls = _source_urls()
    manifest = {"fetched_at": data.fetched_at, "sources": {}, "errors": data.errors}
    for source, files in SOURCE_FILES.items():
        if source not in data.attempted:
            continue
        entry = {"urls": urls.get(source, []), "files": {}}
        for name in files:
            attr, columns, _, _ = FILES[name]
            rows = getattr(data, attr)
            with open(directory / name, "w", newline="", encoding="utf-8") as fh:
                writer = csv.DictWriter(fh, fieldnames=columns, extrasaction="ignore")
                writer.writeheader()
                for row in rows:
                    writer.writerow({c: ("" if row.get(c) is None else row.get(c)) for c in columns})
            entry["files"][name] = len(rows)
        manifest["sources"][source] = entry
    (directory / MANIFEST).write_text(json.dumps(manifest, indent=2, sort_keys=True), encoding="utf-8")
    return manifest


def _convert(value: str, numeric: bool, integer: bool):
    if value == "":
        return None
    if integer:
        try:
            return int(float(value))
        except ValueError:
            return None
    if numeric:
        try:
            return float(value)
        except ValueError:
            return None
    return value


def read_snapshot(directory: Path) -> Optional[Collected]:
    manifest_path = directory / MANIFEST
    if not manifest_path.exists():
        return None
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    data = Collected(fetched_at=str(manifest.get("fetched_at") or ""))
    for source, files in SOURCE_FILES.items():
        if source not in (manifest.get("sources") or {}):
            continue
        data.attempted.add(source)
        for name in files:
            path = directory / name
            if not path.exists():
                data.fail(source, f"snapshot file {name} missing")
                continue
            attr, columns, numeric, integer = FILES[name]
            with open(path, newline="", encoding="utf-8") as fh:
                rows = [
                    {c: _convert(r.get(c, "") or "", c in numeric, c in integer) for c in columns}
                    for r in csv.DictReader(fh)
                ]
            if attr == "propublica":
                for r in rows:
                    r["not_found"] = str(r.get("not_found") or "").lower() in ("true", "1")
            getattr(data, attr).extend(rows)
    return data


def load_snapshot(engine: Engine, directory: Path) -> Optional[dict]:
    """Store a snapshot through the same writers as live ingestion, then rescore.
    data_sources rows are named "snapshot:<source>" so they are never mistaken
    for a live fetch, and last_data_refresh is the snapshot's own fetched_at."""
    data = read_snapshot(directory)
    if data is None:
        return None
    summary = store_all(engine, data, source_prefix="snapshot:")
    from score_pipeline import run_score_update

    score = run_score_update(engine)
    if data.fetched_at:
        set_app_meta(engine, "last_data_refresh", data.fetched_at)
        set_app_meta(engine, "data_origin", "snapshot")
    logger.info("Loaded data snapshot from %s (fetched %s)", directory, data.fetched_at)
    return {"fetched_at": data.fetched_at, "sources": summary, "score_update": score}
