"""Everything THRESHOLD knows that has a place on Earth, as one map payload.

``build_layers(db)`` reads existing tables and files only and returns one
GeoJSON-like document: a list of layers, each a FeatureCollection whose
features are Points (``[lon, lat]``) or have ``geometry: null`` when the stored
data gives no position. Every feature's properties carry ``source`` and
``date``; a value that is not stored is null, never filled in.

Layers
    regions          THRESHOLD score, alert level and score trend per region
    crw_stations     NOAA Coral Reef Watch virtual stations used per region
    funding_rounds   open (active) funding rounds, at their region's centre
    alerts           regions at watch level or above, and CRW bleaching alerts
    donations        recent paid donations (amount and time only)
    ocean            latest stored ocean readings per region
    bleaching_events past bleaching events from data/backtest_events.json
    verified_ngos    optional: only when an NGO feature's table/service exists
    matching_pools   optional: only when a matching-pool table/service exists

Optional layers are looked up at request time, so they appear once the
feature that owns them is merged; until then they are listed under
``skipped`` and the payload is otherwise unchanged. A layer that fails to
build is returned empty with an ``error`` note instead of failing the request.

The payload is cached in memory for MAP_LAYERS_CACHE_SECONDS.
"""
from __future__ import annotations

import importlib
import logging
import threading
import time
from datetime import datetime, timezone
from typing import Any, Callable, Optional

from sqlalchemy import inspect, text

from config import settings

logger = logging.getLogger(__name__)

PAYLOAD_TYPE = "ThresholdMapLayers"
DONATION_LIMIT = 50
TREND_WINDOW_DAYS = 30          # same window as score_pipeline's trend_summary
TREND_FLAT_BAND = 0.15          # same band as score_pipeline
ALERT_LEVELS = ("watch", "high", "critical")

# NOAA Coral Reef Watch Bleaching Alert Area (7-day max) levels.
BAA_LABELS = {
    0: "No Stress", 1: "Bleaching Watch", 2: "Bleaching Warning", 3: "Alert Level 1", 4: "Alert Level 2",
    5: "Alert Level 3", 6: "Alert Level 4", 7: "Alert Level 5",
}

# Ocean readings shown on the map: column -> (label, source key when the row's own source does not say).
OCEAN_COLUMNS: dict[str, str] = {
    "sst_c": "Sea surface temperature",
    "sst_anomaly": "SST anomaly",
    "chlorophyll_mg_m3": "Chlorophyll-a",
    "chlorophyll_anomaly": "Chlorophyll-a anomaly",
    "o2_ml_l": "Dissolved oxygen",
    "nitrate_umol_l": "Nitrate",
    "nitrate_anomaly": "Nitrate anomaly",
}

SCORE_SOURCE = "THRESHOLD score (backend/score_pipeline.py) over stored measurements"
CRW_SOURCE = "noaa_crw"


# ── small helpers ───────────────────────────────────────────────────────────
def utc_now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def _num(value: Any) -> Optional[float]:
    if value is None or isinstance(value, bool):
        return None
    try:
        out = float(value)
    except (TypeError, ValueError):
        return None
    return out if out == out else None


def _day(value: Any) -> Optional[str]:
    return str(value)[:10] if value not in (None, "") else None


def point(lat: Any, lon: Any) -> Optional[dict]:
    """GeoJSON Point ([lon, lat]) or None when either coordinate is missing or out of range."""
    la, lo = _num(lat), _num(lon)
    if la is None or lo is None or not (-90 <= la <= 90) or not (-180 <= lo <= 180):
        return None
    return {"type": "Point", "coordinates": [lo, la]}


def feature(fid: str, geometry: Optional[dict], props: dict) -> dict:
    return {"type": "Feature", "id": fid, "geometry": geometry, "properties": props}


def layer(lid: str, title: str, description: str, features: list[dict], source: str,
          optional: bool = False, error: Optional[str] = None) -> dict:
    dates = [f["properties"].get("date") for f in features if f["properties"].get("date")]
    return {
        "id": lid,
        "title": title,
        "description": description,
        "optional": optional,
        "source": source,
        "as_of": max(dates) if dates else None,
        "type": "FeatureCollection",
        "count": len(features),
        "unplaced": sum(1 for f in features if f["geometry"] is None),
        "features": features,
        "error": error,
    }


def _has_table(db, name: str) -> bool:
    try:
        return inspect(db.get_bind()).has_table(name)
    except Exception:
        return False


def _columns(db, table: str) -> list[str]:
    return list(db.execute(text(f"SELECT * FROM {table} LIMIT 0")).keys())


def _rows(db, sql: str, params: Optional[dict] = None) -> list[dict]:
    return [dict(r._mapping) for r in db.execute(text(sql), params or {}).fetchall()]


def region_index(db) -> dict[str, dict]:
    return {r["id"]: r for r in _rows(db, "SELECT * FROM regions")}


def baa_label(level: Any) -> Optional[str]:
    n = _num(level)
    if n is None:
        return None
    return BAA_LABELS.get(int(n), f"Level {int(n)}")


# ── regions ─────────────────────────────────────────────────────────────────
def score_trend(scores: list[float], window: int = TREND_WINDOW_DAYS) -> Optional[dict]:
    """Mean of the last ``window`` scored days minus the mean of the ``window``
    before, as score_pipeline computes it. None with fewer than 2 * window days."""
    if len(scores) < 2 * window:
        return None
    recent = scores[-window:]
    earlier = scores[-2 * window:-window]
    delta = sum(recent) / window - sum(earlier) / window
    direction = "rising" if delta > TREND_FLAT_BAND else "falling" if delta < -TREND_FLAT_BAND else "flat"
    return {"direction": direction, "delta": round(delta, 3), "window_days": window}


def build_regions(db, regions: dict[str, dict]) -> list[dict]:
    scores: dict[str, list[float]] = {}
    for r in _rows(db, "SELECT region_id, date, threshold_proximity_score FROM region_features "
                       "WHERE threshold_proximity_score IS NOT NULL ORDER BY region_id, date"):
        scores.setdefault(r["region_id"], []).append(float(r["threshold_proximity_score"]))
    out = []
    for rid, r in sorted(regions.items()):
        out.append(feature(f"region:{rid}", point(r.get("lat"), r.get("lon")), {
            "kind": "region",
            "region_id": rid,
            "name": r.get("name"),
            "score": _num(r.get("current_score")),
            "level": r.get("alert_level"),
            "trend": score_trend(scores.get(rid, [])),
            "data_coverage": _num(r.get("data_coverage")),
            "days_to_threshold": r.get("days_to_threshold"),
            "primary_threat": r.get("primary_threat"),
            "primary_driver": r.get("primary_driver"),
            "date": _day(r.get("data_as_of")),
            "source": SCORE_SOURCE,
            "source_url": None,
        }))
    return out


# ── Coral Reef Watch stations ───────────────────────────────────────────────
def build_stations(db, regions: dict[str, dict]) -> list[dict]:
    """Per-station rows from crw_station_latest when the ingest has written it.
    Otherwise the station names in each region's latest CRW row, with the
    region's combined values (marked as such) and no position."""
    from ingest.crw import station_url
    from ingest.stations import TABLE

    out: list[dict] = []
    if _has_table(db, TABLE):
        for s in _rows(db, f"SELECT * FROM {TABLE} ORDER BY region_id, station"):
            out.append(feature(f"station:{s['station']}", point(s.get("lat"), s.get("lon")), {
                "kind": "crw_station",
                "station": s["station"],
                "name": s.get("name") or s["station"],
                "region_id": s["region_id"],
                "region_name": (regions.get(s["region_id"]) or {}).get("name"),
                "dhw": _num(s.get("dhw")),
                "alert_level": _num(s.get("baa")),
                "alert_label": baa_label(s.get("baa")),
                "sst_anomaly": _num(s.get("sst_anomaly")),
                "values_are_region_combined": False,
                "position_basis": "station file polygon centre" if point(s.get("lat"), s.get("lon")) else None,
                "date": _day(s.get("date")),
                "source": CRW_SOURCE,
                "source_url": s.get("url") or station_url(s["station"]),
            }))
        if out:
            return out

    rows = _rows(db, """
        SELECT rf.region_id, rf.date, rf.source, rf.dhw_current, rf.bleaching_alert_level, rf.sst_anomaly
        FROM region_features rf
        WHERE rf.source LIKE 'noaa_crw:%' AND rf.date = (
            SELECT MAX(r2.date) FROM region_features r2 WHERE r2.region_id = rf.region_id AND r2.source LIKE 'noaa_crw:%'
        )
        ORDER BY rf.region_id
    """)
    for r in rows:
        names = [n for n in str(r["source"]).split(":", 1)[1].split("+") if n]
        for station in names:
            out.append(feature(f"station:{station}", None, {
                "kind": "crw_station",
                "station": station,
                "name": station,
                "region_id": r["region_id"],
                "region_name": (regions.get(r["region_id"]) or {}).get("name"),
                "dhw": _num(r.get("dhw_current")),
                "alert_level": _num(r.get("bleaching_alert_level")),
                "alert_label": baa_label(r.get("bleaching_alert_level")),
                "sst_anomaly": _num(r.get("sst_anomaly")),
                "values_are_region_combined": len(names) > 1,
                "position_basis": None,
                "date": _day(r.get("date")),
                "source": CRW_SOURCE,
                "source_url": station_url(station),
            }))
    return out


# ── funding rounds ──────────────────────────────────────────────────────────
def build_rounds(db, regions: dict[str, dict]) -> list[dict]:
    out = []
    for r in _rows(db, "SELECT id, region_id, title, target_amount, raised_amount, status, deadline "
                       "FROM funding_rounds WHERE status = 'active' ORDER BY deadline, id"):
        reg = regions.get(r["region_id"]) or {}
        target, raised = _num(r.get("target_amount")), _num(r.get("raised_amount"))
        out.append(feature(f"round:{r['id']}", point(reg.get("lat"), reg.get("lon")), {
            "kind": "funding_round",
            "round_id": r["id"],
            "title": r.get("title") or None,
            "region_id": r["region_id"],
            "region_name": reg.get("name"),
            "status": r["status"],
            "target_usd": target,
            "raised_usd": raised,
            "gap_usd": round(max(target - raised, 0.0), 2) if target is not None and raised is not None else None,
            "deadline": _day(r.get("deadline")),
            "position_basis": "region centre",
            "date": _day(r.get("deadline")),
            "date_kind": "deadline",
            "source": "THRESHOLD funding_rounds table",
            "source_url": None,
        }))
    return out


# ── alerts ──────────────────────────────────────────────────────────────────
def build_alerts(db, regions: dict[str, dict]) -> list[dict]:
    out = []
    for rid, r in sorted(regions.items()):
        if r.get("alert_level") in ALERT_LEVELS:
            out.append(feature(f"alert:score:{rid}", point(r.get("lat"), r.get("lon")), {
                "kind": "score_alert",
                "region_id": rid,
                "region_name": r.get("name"),
                "level": r["alert_level"],
                "score": _num(r.get("current_score")),
                "date": _day(r.get("data_as_of")),
                "source": SCORE_SOURCE,
                "source_url": None,
            }))
    rows = _rows(db, """
        SELECT rf.region_id, rf.date, rf.bleaching_alert_level, rf.dhw_current
        FROM region_features rf
        WHERE rf.bleaching_alert_level IS NOT NULL AND rf.date = (
            SELECT MAX(r2.date) FROM region_features r2
            WHERE r2.region_id = rf.region_id AND r2.bleaching_alert_level IS NOT NULL
        )
        ORDER BY rf.region_id
    """)
    for r in rows:
        level = _num(r["bleaching_alert_level"])
        if level is None or level < 1:
            continue
        reg = regions.get(r["region_id"]) or {}
        out.append(feature(f"alert:crw:{r['region_id']}", point(reg.get("lat"), reg.get("lon")), {
            "kind": "bleaching_alert",
            "region_id": r["region_id"],
            "region_name": reg.get("name"),
            "level": level,
            "label": baa_label(level),
            "dhw": _num(r.get("dhw_current")),
            "date": _day(r["date"]),
            "source": CRW_SOURCE,
            "source_url": None,
        }))
    return out


# ── donations ───────────────────────────────────────────────────────────────
def build_donations(db, regions: dict[str, dict], limit: int = DONATION_LIMIT) -> list[dict]:
    """Paid Solana Pay (devnet USDC) and succeeded Stripe (test mode) donations.
    Only amount, time and round: no payer, wallet, email or email hash."""
    rounds = {r["id"]: r["region_id"] for r in _rows(db, "SELECT id, region_id FROM funding_rounds")}
    items: list[dict] = []
    for d in _rows(db, "SELECT contribution_id, round_id, amount_usd, paid_at FROM solana_pay_donations "
                       "WHERE status = 'paid' ORDER BY paid_at DESC LIMIT :n", {"n": limit}):
        items.append({
            "id": f"donation:solana_pay:{d['contribution_id']}", "round_id": d["round_id"],
            "amount_usd": _num(d["amount_usd"]), "time": d.get("paid_at"), "time_kind": "paid",
            "rail": "solana_pay", "receipt_id": d.get("contribution_id"),
            "source": "THRESHOLD solana_pay_donations table (devnet USDC, transfer verified on chain)",
        })
    for i, d in enumerate(_rows(db, "SELECT round_id, amount_usd, created_at FROM stripe_transactions "
                                    "WHERE status = 'succeeded' ORDER BY created_at DESC LIMIT :n", {"n": limit})):
        items.append({
            "id": f"donation:stripe:{i}", "round_id": d["round_id"], "amount_usd": _num(d["amount_usd"]),
            "time": d.get("created_at"), "time_kind": "created", "rail": "stripe", "receipt_id": None,
            "source": "THRESHOLD stripe_transactions table (Stripe test mode, payment succeeded)",
        })
    items.sort(key=lambda x: str(x["time"] or ""), reverse=True)
    out = []
    for it in items[:limit]:
        rid = rounds.get(it["round_id"])
        reg = regions.get(rid) or {}
        out.append(feature(it.pop("id"), point(reg.get("lat"), reg.get("lon")), {
            "kind": "donation",
            **it,
            "region_id": rid,
            "region_name": reg.get("name"),
            "position_basis": "region centre of the round",
            "date": _day(it["time"]),
            "source_url": None,
        }))
    return out


# ── ocean readings ──────────────────────────────────────────────────────────
def _column_source(column: str, row_source: Optional[str]) -> Optional[str]:
    from services.open_data import COLUMN_INFO

    if column == "sst_c" and row_source:
        return str(row_source).split(":", 1)[0]
    return (COLUMN_INFO.get(column) or {}).get("source")


def build_ocean(db, regions: dict[str, dict]) -> list[dict]:
    from services.open_data import COLUMN_INFO

    present = set(_columns(db, "region_features"))
    columns = [c for c in OCEAN_COLUMNS if c in present]
    out = []
    for rid, reg in sorted(regions.items()):
        readings: dict[str, dict] = {}
        for col in columns:
            row = db.execute(
                text(f"SELECT date, {col}, source FROM region_features WHERE region_id = :r AND {col} IS NOT NULL "
                     "ORDER BY date DESC LIMIT 1"),
                {"r": rid},
            ).fetchone()
            if row is None:
                continue
            readings[col] = {
                "label": OCEAN_COLUMNS[col],
                "value": _num(row[1]),
                "unit": (COLUMN_INFO.get(col) or {}).get("unit"),
                "date": _day(row[0]),
                "source": _column_source(col, row[2]),
            }
        if not readings:
            continue
        sources = sorted({r["source"] for r in readings.values() if r["source"]})
        out.append(feature(f"ocean:{rid}", point(reg.get("lat"), reg.get("lon")), {
            "kind": "ocean",
            "region_id": rid,
            "region_name": reg.get("name"),
            "readings": readings,
            "position_basis": "region centre",
            "date": max(r["date"] for r in readings.values() if r["date"]),
            "source": ", ".join(sources) or None,
            "source_url": None,
        }))
    return out


# ── past bleaching events ───────────────────────────────────────────────────
def build_events(db, regions: dict[str, dict]) -> list[dict]:
    from services.backtest import load_reference

    out = []
    for e in load_reference().get("events", []):
        reg = regions.get(e["region_id"]) or {}
        out.append(feature(f"event:{e['case_id']}", point(reg.get("lat"), reg.get("lon")), {
            "kind": "bleaching_event",
            "case_id": e["case_id"],
            "event_name": e["event_name"],
            "region_id": e["region_id"],
            "region_name": reg.get("name"),
            "onset_date": e["onset_date"],
            "event_end_date": e["event_end_date"],
            "date_precision": e.get("date_precision"),
            "position_basis": "region centre",
            "date": e["onset_date"],
            "source": e["source"],
            "source_url": e.get("source_url"),
        }))
    return out


# ── optional layers (features built elsewhere) ──────────────────────────────
_SENSITIVE = ("email", "wallet", "secret", "token", "key", "hash", "password", "phone", "address", "signature",
              "payer", "contact", "tax_id", "ssn", "bank", "account")
_MONEY_HINTS = ("_usd", "amount", "cap", "remaining", "total", "budget", "matched", "ratio")
_NAME_COLS = ("name", "display_name", "org_name", "organization_name", "legal_name", "title", "sponsor_name", "sponsor")
_DATE_COLS = ("verified_at", "approved_at", "updated_at", "created_at", "starts_at", "opens_at")


def _safe(col: str) -> bool:
    return not any(s in col.lower() for s in _SENSITIVE)


def _first(row: dict, names: tuple[str, ...]) -> Any:
    return next((row[n] for n in names if n in row and row[n] not in (None, "")), None)


def _place(row: dict, regions: dict[str, dict], round_regions: dict[str, str]) -> tuple[Optional[dict], Optional[str], Optional[str]]:
    """(geometry, region_id, basis) for an optional-layer row."""
    geom = point(row.get("lat", row.get("latitude")), row.get("lon", row.get("lng", row.get("longitude"))))
    rid = row.get("region_id") or round_regions.get(str(row.get("round_id") or ""))
    if geom is not None:
        return geom, rid, "stored coordinates"
    reg = regions.get(rid) if rid else None
    if reg:
        return point(reg.get("lat"), reg.get("lon")), rid, "region centre"
    return None, rid, None


def _table_features(db, table: str, kind: str, regions: dict[str, dict], keep: Callable[[dict, list[str]], Optional[bool]]) -> Optional[list[dict]]:
    """Features from an optional table, or None when it lacks what the filter needs."""
    cols = _columns(db, table)
    rows = _rows(db, f"SELECT * FROM {table}")
    if rows and keep(rows[0], cols) is None:
        return None
    round_regions = {r["id"]: r["region_id"] for r in _rows(db, "SELECT id, region_id FROM funding_rounds")}
    out = []
    for row in rows:
        if not keep(row, cols):
            continue
        geom, rid, basis = _place(row, regions, round_regions)
        props: dict[str, Any] = {
            "kind": kind,
            "name": _first(row, _NAME_COLS),
            "region_id": rid,
            "region_name": (regions.get(rid) or {}).get("name") if rid else None,
            "position_basis": basis,
            "date": _day(_first(row, _DATE_COLS)),
            "source": f"THRESHOLD {table} table",
            "source_url": None,
        }
        for col in cols:
            if col in props or not _safe(col):
                continue
            if col in ("id", "ein", "status", "round_id", "verified") or any(h in col for h in _MONEY_HINTS) \
                    or col in _DATE_COLS or col == "website":
                props[col] = row[col]
        fid = row.get("id") or row.get("ein") or props["name"] or len(out)
        out.append(feature(f"{kind}:{fid}", geom, props))
    return out


def _verified(row: dict, cols: list[str]) -> Optional[bool]:
    if "verified" in cols:
        return bool(row.get("verified"))
    if "status" in cols:
        return str(row.get("status") or "").lower() in ("verified", "approved")
    if "verified_at" in cols:
        return row.get("verified_at") not in (None, "")
    return None  # no way to tell verified from unverified: skip the layer


def _open_pool(row: dict, cols: list[str]) -> Optional[bool]:
    if "status" in cols:
        return str(row.get("status") or "").lower() in ("active", "open")
    if "active" in cols:
        return bool(row.get("active"))
    return True


OPTIONAL_LAYERS = (
    {
        "id": "verified_ngos", "title": "Verified NGOs", "kind": "ngo",
        "description": "NGOs whose sign-up was verified, at their stored location or their region's centre.",
        "modules": ("services.ngo_portal", "services.ngos", "services.ngo"),
        "tables": ("ngos", "ngo_profiles", "ngo_accounts", "ngo_organizations"),
        "keep": _verified,
    },
    {
        "id": "matching_pools", "title": "Matching pools", "kind": "matching_pool",
        "description": "Open donation matching pools, at their region's (or round's region's) centre.",
        "modules": ("services.matching_pools", "services.matching"),
        "tables": ("matching_pools",),
        "keep": _open_pool,
    },
)


def build_optional(db, spec: dict, regions: dict[str, dict]) -> tuple[Optional[list[dict]], Optional[str], str]:
    """(features, reason_if_skipped, source). A service that defines
    ``map_features(db) -> list[GeoJSON Feature]`` wins over the table read."""
    for name in spec["modules"]:
        try:
            module = importlib.import_module(name)
        except ModuleNotFoundError:
            continue
        hook = getattr(module, "map_features", None)
        if callable(hook):
            return list(hook(db) or []), None, f"{name}.map_features"
    for table in spec["tables"]:
        if _has_table(db, table):
            features = _table_features(db, table, spec["kind"], regions, spec["keep"])
            if features is None:
                return None, f"table {table} has no column that marks {spec['id']}", f"THRESHOLD {table} table"
            return features, None, f"THRESHOLD {table} table"
    return None, "feature not installed (no table or service found)", ""


# ── region score history (time slider) ──────────────────────────────────────
def history_range(db) -> dict:
    from ingest.history import TABLE

    empty = {"available": False, "start": None, "end": None, "days": 0, "source": None}
    if not _has_table(db, TABLE):
        return empty
    row = db.execute(text(f"SELECT MIN(date), MAX(date), COUNT(DISTINCT date) FROM {TABLE} "
                          "WHERE threshold_proximity_score IS NOT NULL")).fetchone()
    if not row or not row[2]:
        return empty
    return {
        "available": True, "start": _day(row[0]), "end": _day(row[1]), "days": int(row[2]),
        "source": "region_history: daily score recomputed from NOAA Coral Reef Watch station history "
                  "(SST anomaly, DHW, Bleaching Alert Area only)",
    }


def history_on(db, day: str) -> dict:
    """Each region's stored region_history row on ``day`` (exact date). Regions
    without a row that day are listed with null values."""
    from ingest.history import TABLE

    regions = region_index(db)
    rows: dict[str, dict] = {}
    if _has_table(db, TABLE):
        for r in _rows(db, f"SELECT region_id, date, threshold_proximity_score, data_coverage, dhw_current, "
                           f"bleaching_alert_level, source FROM {TABLE} WHERE date = :d", {"d": day}):
            rows[r["region_id"]] = r
    from score_pipeline import _alert_from_score

    items = []
    for rid, reg in sorted(regions.items()):
        r = rows.get(rid) or {}
        score = _num(r.get("threshold_proximity_score"))
        items.append({
            "region_id": rid,
            "name": reg.get("name"),
            "lat": _num(reg.get("lat")),
            "lon": _num(reg.get("lon")),
            "score": score,
            "level": _alert_from_score(score),
            "data_coverage": _num(r.get("data_coverage")),
            "dhw": _num(r.get("dhw_current")),
            "alert_level": _num(r.get("bleaching_alert_level")),
            "date": _day(r.get("date")),
            "source": r.get("source"),
        })
    return {"date": day, "range": history_range(db), "regions": items}


# ── whole payload ───────────────────────────────────────────────────────────
CORE_LAYERS: tuple[tuple[str, str, str, str, Callable], ...] = (
    ("regions", "Regions", "THRESHOLD score, alert level and 30-day score trend per region.", SCORE_SOURCE, build_regions),
    ("crw_stations", "Coral Reef Watch stations",
     "NOAA Coral Reef Watch virtual stations each region's score uses, with their latest DHW and alert level.",
     "NOAA Coral Reef Watch 5km virtual stations", build_stations),
    ("funding_rounds", "Open funding rounds", "Funding rounds accepting contributions, at their region's centre.",
     "THRESHOLD funding_rounds table", build_rounds),
    ("alerts", "Active alerts",
     "Regions whose score is at watch level or above, and regions under a Coral Reef Watch bleaching alert.",
     "THRESHOLD score and NOAA Coral Reef Watch", build_alerts),
    ("donations", "Recent donations", "The latest paid donations: amount and time only, at their round's region.",
     "THRESHOLD solana_pay_donations and stripe_transactions tables", build_donations),
    ("ocean", "Ocean readings", "Latest stored SST, chlorophyll-a, oxygen and nitrate readings per region.",
     "region_features (NOAA CRW, Open-Meteo, NOAA CoastWatch, CalCOFI)", build_ocean),
    ("bleaching_events", "Past bleaching events", "Agency-reported mass bleaching events used by the backtest.",
     "threshold/data/backtest_events.json", build_events),
)


def build_layers(db) -> dict:
    regions = region_index(db)
    layers: list[dict] = []
    skipped: list[dict] = []
    for lid, title, desc, source, fn in CORE_LAYERS:
        try:
            layers.append(layer(lid, title, desc, fn(db, regions), source))
        except Exception as exc:  # one broken layer never takes the map down
            logger.warning("map layer %s failed: %s", lid, exc)
            db.rollback()
            layers.append(layer(lid, title, desc, [], source, error=f"could not be built: {type(exc).__name__}"))
    for spec in OPTIONAL_LAYERS:
        try:
            features, reason, source = build_optional(db, spec, regions)
        except Exception as exc:
            logger.warning("optional map layer %s failed: %s", spec["id"], exc)
            db.rollback()
            features, reason, source = None, f"could not be built: {type(exc).__name__}", ""
        if features is None:
            skipped.append({"id": spec["id"], "title": spec["title"], "reason": reason})
            continue
        layers.append(layer(spec["id"], spec["title"], spec["description"], features, source, optional=True))
    return {
        "type": PAYLOAD_TYPE,
        "generated_at": utc_now(),
        "cache_seconds": cache_seconds(),
        "nulls": "null means the value is not stored; nothing is filled in. Features with geometry null have no stored position.",
        "layers": layers,
        "skipped": skipped,
        "history": history_range(db),
    }


# ── cache ───────────────────────────────────────────────────────────────────
_cache: dict[str, Any] = {"at": 0.0, "payload": None}
_cache_lock = threading.Lock()


def cache_seconds() -> int:
    return max(0, int(settings.map_layers_cache_seconds))


def clear_cache() -> None:
    with _cache_lock:
        _cache["at"], _cache["payload"] = 0.0, None


def cached_layers(db, now: Callable[[], float] = time.monotonic) -> dict:
    ttl = cache_seconds()
    with _cache_lock:
        if _cache["payload"] is not None and ttl and now() - _cache["at"] < ttl:
            return _cache["payload"]
    payload = build_layers(db)
    with _cache_lock:
        _cache["at"], _cache["payload"] = now(), payload
    return payload
