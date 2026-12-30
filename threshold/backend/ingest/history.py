"""Full NOAA Coral Reef Watch station history for the backtest (region_history).

The live table (region_features) keeps ``INGEST_HISTORY_DAYS`` of data. The
CRW virtual station files hold daily values back to 1985, so with
``INGEST_BACKTEST_HISTORY=1`` (or ``POST /admin/ingest?backtest=true``) the
whole file is also stored here, one row per region and day, so the live table
does not grow by decades of rows.

Each row is scored with the same ``score_from_features`` the live pipeline
uses, over the inputs that have daily history back to the event years: the CRW
SST anomaly, Degree Heating Weeks and Bleaching Alert Area. The other feature
columns (O2, chlorophyll, nitrate, CO2, news tone) exist so the table has the
same shape as region_features, but stay NULL: no source here has daily
history for them back to 1985, and nothing is filled in. ``data_coverage``
therefore says how much of the score's weight was measured.
"""
from __future__ import annotations

from typing import Optional

from sqlalchemy import text
from sqlalchemy.engine import Engine

from score_pipeline import REGION_META, score_from_features

from . import crw as crw_mod

TABLE = "region_history"

DDL = f"""
CREATE TABLE IF NOT EXISTS {TABLE} (
    region_id TEXT NOT NULL,
    date TEXT NOT NULL,
    sst_c REAL,
    sst_anomaly REAL,
    hotspot REAL,
    dhw_current REAL,
    bleaching_alert_level REAL,
    o2_current REAL,
    chlorophyll_anomaly REAL,
    co2_regional_ppm REAL,
    nitrate_anomaly REAL,
    conflict_index REAL,
    threshold_proximity_score REAL,
    data_coverage REAL,
    source TEXT,
    fetched_at TEXT,
    PRIMARY KEY (region_id, date)
)
"""

META_KEY = "backtest_history_at"

_BATCH = 5000


def ensure_table(engine: Engine) -> bool:
    """Create region_history if missing. Never on Snowflake (read-only there)."""
    if engine.dialect.name == "snowflake":
        return False
    with engine.begin() as conn:
        conn.execute(text(DDL))
    return True


def score_row(region_id: str, row: dict) -> tuple[Optional[float], float]:
    threat = REGION_META.get(region_id, {}).get("threat", "hypoxia")
    res = score_from_features(
        sst_anomaly=row.get("sst_anomaly"), dhw=row.get("dhw"), alert=row.get("baa"), threat=threat,
    )
    return res.score, res.coverage


def write_history(engine: Engine, station_rows: list[dict], fetched_at: str) -> int:
    """Combine stations per region and day (as the live table does), score, upsert."""
    rows = crw_mod.combine_stations([r for r in station_rows if r.get("region_id") in REGION_META])
    if not rows or not ensure_table(engine):
        return 0
    params = []
    for r in rows:
        score, coverage = score_row(r["region_id"], r)
        params.append({
            "rid": r["region_id"], "d": r["date"], "sst_c": r["sst_c"], "ssta": r["sst_anomaly"],
            "hs": r["hotspot"], "dhw": r["dhw"], "baa": r["baa"], "sc": score, "cov": coverage,
            "src": f"{crw_mod.SOURCE}:{r['stations']}", "ts": fetched_at,
        })
    sql = text(
        f"""
        INSERT INTO {TABLE} (region_id, date, sst_c, sst_anomaly, hotspot, dhw_current, bleaching_alert_level,
            threshold_proximity_score, data_coverage, source, fetched_at)
        VALUES (:rid, :d, :sst_c, :ssta, :hs, :dhw, :baa, :sc, :cov, :src, :ts)
        ON CONFLICT (region_id, date) DO UPDATE SET
            sst_c = excluded.sst_c, sst_anomaly = excluded.sst_anomaly, hotspot = excluded.hotspot,
            dhw_current = excluded.dhw_current, bleaching_alert_level = excluded.bleaching_alert_level,
            threshold_proximity_score = excluded.threshold_proximity_score,
            data_coverage = excluded.data_coverage, source = excluded.source, fetched_at = excluded.fetched_at
        """
    )
    with engine.begin() as conn:
        for start in range(0, len(params), _BATCH):
            conn.execute(sql, params[start:start + _BATCH])
    return len(params)
