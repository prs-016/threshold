"""Latest reading per NOAA Coral Reef Watch virtual station (for the map).

region_features keeps one combined row per region and day (mean DHW, maximum
alert level across the region's stations). The map shows each station on its
own, so on every CRW ingestion this table keeps, per station:

- its name and polygon centre as written in the station file's header
  (``crw.parse_meta``; NULL when the file does not give them, for example
  when the rows come from a snapshot CSV);
- the newest day in the file and that day's SST anomaly, Degree Heating
  Weeks and Bleaching Alert Area level, exactly as parsed (NULL stays NULL).

The table is created on first write, like region_history, so a database that
never ran an ingestion simply has no station rows.
"""
from __future__ import annotations

from typing import Optional

from sqlalchemy import text
from sqlalchemy.engine import Engine

from score_pipeline import REGION_META

from . import crw as crw_mod

TABLE = "crw_station_latest"

DDL = f"""
CREATE TABLE IF NOT EXISTS {TABLE} (
    station TEXT PRIMARY KEY,
    region_id TEXT NOT NULL,
    name TEXT,
    lat REAL,
    lon REAL,
    date TEXT,
    sst_anomaly REAL,
    dhw REAL,
    baa REAL,
    url TEXT,
    fetched_at TEXT
)
"""


def ensure_table(engine: Engine) -> bool:
    """Create the table if missing. Never on Snowflake (read-only there)."""
    if engine.dialect.name == "snowflake":
        return False
    with engine.begin() as conn:
        conn.execute(text(DDL))
    return True


def latest_per_station(rows: list[dict], meta: Optional[dict[str, dict]] = None) -> list[dict]:
    """One dict per station: its newest parsed row plus the file's name and centre."""
    meta = meta or {}
    newest: dict[str, dict] = {}
    for r in rows:
        if r.get("region_id") not in REGION_META or not r.get("station"):
            continue
        cur = newest.get(r["station"])
        if cur is None or str(r["date"]) > str(cur["date"]):
            newest[r["station"]] = r
    out = []
    for station, r in sorted(newest.items()):
        m = meta.get(station) or {}
        out.append({
            "station": station,
            "region_id": r["region_id"],
            "name": m.get("name"),
            "lat": m.get("lat"),
            "lon": m.get("lon"),
            "date": str(r["date"])[:10],
            "sst_anomaly": r.get("sst_anomaly"),
            "dhw": r.get("dhw"),
            "baa": r.get("baa"),
            "url": crw_mod.station_url(station),
        })
    return out


def write_stations(engine: Engine, rows: list[dict], meta: Optional[dict[str, dict]], fetched_at: str) -> int:
    """Upsert the newest reading of every station in ``rows``. A station's stored
    name or centre is only replaced by a value the new file actually gives."""
    items = latest_per_station(rows, meta)
    if not items or not ensure_table(engine):
        return 0
    with engine.begin() as conn:
        conn.execute(
            text(
                f"""
                INSERT INTO {TABLE} (station, region_id, name, lat, lon, date, sst_anomaly, dhw, baa, url, fetched_at)
                VALUES (:station, :region_id, :name, :lat, :lon, :date, :sst_anomaly, :dhw, :baa, :url, :ts)
                ON CONFLICT (station) DO UPDATE SET
                    region_id = excluded.region_id,
                    name = COALESCE(excluded.name, {TABLE}.name),
                    lat = COALESCE(excluded.lat, {TABLE}.lat),
                    lon = COALESCE(excluded.lon, {TABLE}.lon),
                    date = excluded.date, sst_anomaly = excluded.sst_anomaly, dhw = excluded.dhw,
                    baa = excluded.baa, url = excluded.url, fetched_at = excluded.fetched_at
                """
            ),
            [{**i, "ts": fetched_at} for i in items],
        )
    return len(items)
