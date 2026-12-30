"""Backtest: how much warning would THRESHOLD's score have given before past events?

For each reference event in ``threshold/data/backtest_events.json`` (agency-
reported coral bleaching onsets in regions with a NOAA Coral Reef Watch
station), read the stored daily history (``region_history``, filled by the
backtest ingest) and report:

- the first day in the ``window_days`` (180) before onset on which the score
  was at or above the watch level (5) and the critical level (7), and the lead
  time in days from that day to onset;
- the peak Degree Heating Weeks and peak score from the start of that window
  to the end of the event;
- the daily series (detail endpoint), for the chart.

Nothing is filled in: days the history lacks stay missing, are counted, and a
case with no history says so instead of showing numbers.
"""
from __future__ import annotations

import json
from datetime import date, timedelta
from functools import lru_cache
from pathlib import Path
from typing import Any, Iterable, Optional

from sqlalchemy import inspect, text

from config import REPO_ROOT
from ingest.history import META_KEY as HISTORY_META_KEY
from ingest.history import TABLE as HISTORY_TABLE

EVENTS_PATH = REPO_ROOT / "data" / "backtest_events.json"

# Below this share of scored days before onset, the case is marked "partial".
PARTIAL_BELOW = 0.8

RUN_INGEST_HINT = (
    "No station history is stored yet. Run the backtest ingest: POST /api/v1/admin/ingest?backtest=true "
    "(X-Admin-Token), or set INGEST_BACKTEST_HISTORY=1, or run `python -m ingest --backtest`."
)


@lru_cache(maxsize=4)
def _load(path: str) -> dict:
    with open(path, encoding="utf-8") as fh:
        data = json.load(fh)
    for event in data.get("events", []):
        for key in ("case_id", "region_id", "event_name", "onset_date", "event_end_date", "source"):
            if not event.get(key):
                raise ValueError(f"backtest event missing {key}: {event}")
        if date.fromisoformat(event["event_end_date"]) < date.fromisoformat(event["onset_date"]):
            raise ValueError(f"backtest event ends before onset: {event['case_id']}")
    return data


def load_reference(path: Optional[Path] = None) -> dict:
    return _load(str(path or EVENTS_PATH))


def _as_date(value: Any) -> date:
    return value if isinstance(value, date) else date.fromisoformat(str(value)[:10])


def first_crossing(series: Iterable[dict], threshold: float) -> Optional[dict]:
    """First row (by date) whose score is at or above ``threshold``; None if none."""
    for row in sorted(series, key=lambda r: r["date"]):
        if row.get("score") is not None and row["score"] >= threshold:
            return row
    return None


def crossing_summary(pre_onset: list[dict], onset: date, threshold: float) -> dict:
    """Crossing of one level in the rows from window start to onset (inclusive)."""
    scored = [r for r in pre_onset if r.get("score") is not None]
    hit = first_crossing(scored, threshold)
    if hit is None:
        return {"threshold": threshold, "crossed": False, "first_crossed": None, "lead_days": None,
                "above_at_window_start": False}
    first_scored = min(scored, key=lambda r: r["date"])
    return {
        "threshold": threshold,
        "crossed": True,
        "first_crossed": hit["date"],
        "lead_days": (onset - _as_date(hit["date"])).days,
        # Already at the level on the first scored day: the true lead is at least lead_days.
        "above_at_window_start": hit["date"] == first_scored["date"],
    }


def _peak(rows: list[dict], key: str) -> tuple[Optional[float], Optional[str]]:
    """Highest value and the first date it was reached."""
    best = None
    for r in sorted(rows, key=lambda r: r["date"]):
        if r.get(key) is not None and (best is None or r[key] > best[key]):
            best = r
    return (best[key], best["date"]) if best else (None, None)


def compute_case(event: dict, rows: list[dict], window_days: int, watch: float, critical: float,
                 history_available: bool = True, include_series: bool = False) -> dict:
    """Backtest one event from its region's history rows (any order, any range)."""
    onset = _as_date(event["onset_date"])
    end = _as_date(event["event_end_date"])
    start = onset - timedelta(days=window_days)
    in_window = sorted((r for r in rows if start <= _as_date(r["date"]) <= end), key=lambda r: r["date"])
    pre_onset = [r for r in in_window if _as_date(r["date"]) <= onset]
    pre_days = window_days + 1  # window start through onset day, inclusive
    scored_pre = [r for r in pre_onset if r.get("score") is not None]

    out: dict[str, Any] = {
        "case_id": event["case_id"],
        "counterfactual_case_id": event.get("counterfactual_case_id"),
        "region_id": event["region_id"],
        "event_name": event["event_name"],
        "onset_date": onset.isoformat(),
        "event_end_date": end.isoformat(),
        "window_start": start.isoformat(),
        "window_days": window_days,
        "date_precision": event.get("date_precision"),
        "onset_basis": event.get("onset_basis"),
        "source": event["source"],
        "source_url": event.get("source_url"),
        "days_expected": (end - start).days + 1,
        "days_with_data": len(in_window),
        "days_scored_before_onset": len(scored_pre),
        "days_before_onset": pre_days,
        "watch": crossing_summary(pre_onset, onset, watch),
        "critical": crossing_summary(pre_onset, onset, critical),
        "peak_dhw": None, "peak_dhw_date": None,
        "peak_score": None, "peak_score_date": None,
        "score_at_onset": next((r["score"] for r in pre_onset if _as_date(r["date"]) == onset), None),
        "mean_coverage": None,
        "stations": None,
        "status": "ok",
        "message": None,
    }
    if include_series:
        out["series"] = [
            {k: r.get(k) for k in ("date", "score", "dhw", "baa", "sst_anomaly", "coverage")} for r in in_window
        ]

    if not in_window:
        out["status"] = "no_history"
        out["message"] = RUN_INGEST_HINT if not history_available else (
            "The stored Coral Reef Watch history has no days in this window for this region "
            "(the station file may start later, or the station is not configured)."
        )
        return out

    out["peak_dhw"], out["peak_dhw_date"] = _peak(in_window, "dhw")
    out["peak_score"], out["peak_score_date"] = _peak(in_window, "score")
    covs = [r["coverage"] for r in in_window if r.get("coverage") is not None]
    out["mean_coverage"] = round(sum(covs) / len(covs), 4) if covs else None
    stations = sorted({r["source"] for r in in_window if r.get("source")})
    out["stations"] = ", ".join(stations) or None

    if not scored_pre:
        out["status"] = "no_scores"
        out["message"] = "History exists in this window, but no day before onset has a score (no CRW heat-stress inputs)."
    elif len(scored_pre) < PARTIAL_BELOW * pre_days:
        out["status"] = "partial"
        out["message"] = (
            f"Only {len(scored_pre)} of {pre_days} days before onset have a score; "
            "a crossing on a missing day would not be seen."
        )
    return out


# ── database access ─────────────────────────────────────────────────────────
def history_available(db) -> dict:
    """{available, fetched_at, rows} for region_history. Works with a Session."""
    bind = db.get_bind()
    if not inspect(bind).has_table(HISTORY_TABLE):
        return {"available": False, "fetched_at": None, "rows": 0}
    rows = db.execute(text(f"SELECT COUNT(*) FROM {HISTORY_TABLE}")).scalar() or 0
    fetched = db.execute(text("SELECT value FROM app_meta WHERE key = :k"), {"k": HISTORY_META_KEY}).scalar()
    return {"available": rows > 0, "fetched_at": fetched, "rows": int(rows)}


def history_rows(db, region_id: str, start: date, end: date) -> list[dict]:
    result = db.execute(
        text(
            f"SELECT date, threshold_proximity_score, dhw_current, bleaching_alert_level, sst_anomaly, "
            f"data_coverage, source FROM {HISTORY_TABLE} "
            "WHERE region_id = :rid AND date >= :s AND date <= :e ORDER BY date"
        ),
        {"rid": region_id, "s": start.isoformat(), "e": end.isoformat()},
    ).fetchall()
    return [
        {
            "date": str(r[0])[:10], "score": r[1], "dhw": r[2], "baa": r[3], "sst_anomaly": r[4],
            "coverage": r[5], "source": r[6],
        }
        for r in result
    ]


def _region_names(db) -> dict[str, str]:
    try:
        return {r[0]: r[1] for r in db.execute(text("SELECT id, name FROM regions")).fetchall()}
    except Exception:
        return {}


def run_case(db, event: dict, ref: dict, status: dict, include_series: bool) -> dict:
    window = int(ref.get("window_days", 180))
    onset = _as_date(event["onset_date"])
    rows = []
    if status["available"]:
        rows = history_rows(db, event["region_id"], onset - timedelta(days=window), _as_date(event["event_end_date"]))
    return compute_case(
        event, rows, window, float(ref.get("watch_score", 5.0)), float(ref.get("critical_score", 7.0)),
        history_available=status["available"], include_series=include_series,
    )


def list_cases(db) -> dict:
    ref = load_reference()
    status = history_available(db)
    names = _region_names(db)
    cases = []
    for event in ref.get("events", []):
        case = run_case(db, event, ref, status, include_series=False)
        case["region_name"] = names.get(event["region_id"])
        cases.append(case)
    return {
        "history_available": status["available"],
        "history_fetched_at": status["fetched_at"],
        "history_rows": status["rows"],
        "window_days": int(ref.get("window_days", 180)),
        "watch_score": float(ref.get("watch_score", 5.0)),
        "critical_score": float(ref.get("critical_score", 7.0)),
        "method": (
            "Daily THRESHOLD score recomputed from NOAA Coral Reef Watch station history (SST anomaly, Degree "
            "Heating Weeks, Bleaching Alert Area; other inputs have no daily history back to these years). "
            "Lead time = event onset minus the first day in the preceding window with a score at or above the level."
        ),
        "message": None if status["available"] else RUN_INGEST_HINT,
        "cases": cases,
        "not_backtested": ref.get("not_backtested", []),
    }


def get_case(db, case_id: str) -> Optional[dict]:
    ref = load_reference()
    event = next((e for e in ref.get("events", []) if e["case_id"] == case_id), None)
    if event is None:
        return None
    status = history_available(db)
    case = run_case(db, event, ref, status, include_series=True)
    case["region_name"] = _region_names(db).get(event["region_id"])
    case["history_available"] = status["available"]
    case["history_fetched_at"] = status["fetched_at"]
    case["watch_score"] = float(ref.get("watch_score", 5.0))
    case["critical_score"] = float(ref.get("critical_score", 7.0))
    return case
