"""
score_pipeline.py — Scientific threshold proximity scoring.

Replaces the forgotten arbitrary formula with scores grounded in:

  IPCC AR6 WG2 Ch.3  → SST thermal stress  (1 °C = coral bleach threshold, 3 °C = catastrophic)
  EPA / NOAA          → Dissolved-O2 hypoxia (<2 mg/L = <1.4 ml/L = hypoxic zone)
  NOAA CRW            → DHW scale (4 = watch, 8 = Alert-1, 16 = Alert-2 / severe mortality)
  IPCC acidification  → CO2 trajectory (280 ppm pre-industrial → 560 ppm = aragonite dissolution)
  GDELT DOC 2.0      → Per-region news tone, used as a conflict/pressure PROXY
  Nutrient stress     → Chlorophyll and/or nitrate anomaly magnitude

Sparse inputs (dissolved O2, nitrate, chlorophyll: quarterly cruises and
satellite composites) are stored on their measurement date only. When a
row lacks one, scoring uses the region's most recent earlier value that is
at most OCEAN_SPARSE_WINDOW_DAYS old (default 120), and the driver text
names its date. The stored columns are never filled.

Every input may be missing (None). The score is the weighted mean of the
components that are present (weights renormalised), and ``coverage`` is the
share of the total weight that was present. Missing inputs are never filled.

Reads: region_features (measured columns), co2_daily, gdelt_daily.
Writes: region_features.threshold_proximity_score / data_coverage / joined
co2_regional_ppm and conflict_index; regions.current_score, data_coverage,
alert_level, days_to_threshold, primary_driver, trend_summary, funding_gap;
media_attention.
"""
from __future__ import annotations

import logging
from typing import Dict, NamedTuple, Optional

from sqlalchemy import text
from sqlalchemy.engine import Engine

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Region bounding boxes and primary threat type
# ---------------------------------------------------------------------------
REGION_META: Dict[str, dict] = {
    "great_barrier_reef": {"lat": (-25, -10), "lon": (142, 155), "threat": "thermal"},
    "coral_triangle":     {"lat": (-10,  10), "lon": (115, 145), "threat": "thermal"},
    "mekong_delta":       {"lat": (  8,  15), "lon": (103, 110), "threat": "hypoxia"},
    "arabian_sea":        {"lat": (  8,  25), "lon": ( 55,  78), "threat": "hypoxia"},
    "bengal_bay":         {"lat": (  8,  22), "lon": ( 79, 100), "threat": "thermal"},
    "california_current": {"lat": ( 30,  48), "lon": (-130,-117), "threat": "acidification"},
    "gulf_of_mexico":     {"lat": ( 18,  30), "lon": ( -98, -80), "threat": "hypoxia"},
    "baltic_sea":         {"lat": ( 53,  66), "lon": (   9,  30), "threat": "hypoxia"},
}

# ---------------------------------------------------------------------------
# Threat-type weights — each column of weights sums to 1.0
# Based on which stressor is primary for each ecosystem type
# ---------------------------------------------------------------------------
THREAT_WEIGHTS = {
    #                     sst    o2    dhw   alert  co2   nutrient  conflict
    "thermal":      dict(sst=0.30, o2=0.14, dhw=0.24, alert=0.14, co2=0.08, nutrient=0.05, conflict=0.05),
    "hypoxia":      dict(sst=0.12, o2=0.38, dhw=0.04, alert=0.02, co2=0.10, nutrient=0.26, conflict=0.08),
    "acidification":dict(sst=0.18, o2=0.20, dhw=0.04, alert=0.02, co2=0.38, nutrient=0.12, conflict=0.06),
}


# ---------------------------------------------------------------------------
# Step 2: Scientific scoring formula (missing inputs allowed)
# ---------------------------------------------------------------------------
# Components measured in the region itself. A score needs at least one of
# these: CO2 is a global background value and conflict is a media proxy, so
# neither can say anything about one region on its own.
REGIONAL_COMPONENTS = ("sst", "o2", "dhw", "alert", "nutrient")

COMPONENT_LABELS = {
    "sst": "SST anomaly",
    "o2": "Dissolved oxygen",
    "dhw": "Degree heating weeks",
    "alert": "Bleaching alert area (7-day max)",
    "co2": "Atmospheric CO₂ (Mauna Loa, global)",
    "nutrient": "Nutrient loading",
    "conflict": "News-tone pressure proxy (GDELT)",
}


class ScoreResult(NamedTuple):
    score: Optional[float]          # 0-10, None when no regional component is present
    coverage: float                 # 0-1 share of the threat's weight that was available
    components: Dict[str, float]    # component key -> 0-1 sub-score (available ones only)


def _clamp01(x: float) -> float:
    return min(1.0, max(0.0, x))


def component_scores(
    sst_anomaly: Optional[float] = None,
    o2_current: Optional[float] = None,
    dhw: Optional[float] = None,
    alert: Optional[float] = None,
    co2_ppm: Optional[float] = None,
    chlor_anomaly: Optional[float] = None,
    nitrate_anomaly: Optional[float] = None,
    conflict_index: Optional[float] = None,
) -> Dict[str, float]:
    """0-1 sub-scores for each input that is present."""
    out: Dict[str, float] = {}
    if sst_anomaly is not None:
        out["sst"] = _clamp01(sst_anomaly / 3.0)              # +3 °C above climatology = 1
    if o2_current is not None:
        out["o2"] = _clamp01((5.0 - o2_current) / 3.6)        # ≥5 ml/L healthy, ≤1.4 hypoxic
    if dhw is not None:
        out["dhw"] = _clamp01(dhw / 16.0)                     # 16 DHW = severe mortality
    if alert is not None:
        out["alert"] = _clamp01(alert / 4.0)                  # CRW BAA 0-4 (higher levels clamp)
    if co2_ppm is not None:
        out["co2"] = _clamp01((co2_ppm - 280.0) / 280.0)      # 280 → 560 ppm
    # Each term on its own scale (3 mg/m³ chlorophyll, 7.5 µmol/L nitrate = 1);
    # with both present they add, with one present only that term counts.
    if chlor_anomaly is not None or nitrate_anomaly is not None:
        chl_term = abs(chlor_anomaly) if chlor_anomaly is not None else 0.0
        no3_term = abs(nitrate_anomaly) * 0.4 if nitrate_anomaly is not None else 0.0
        out["nutrient"] = _clamp01((chl_term + no3_term) / 3.0)
    if conflict_index is not None:
        out["conflict"] = _clamp01(conflict_index)
    return out


def score_from_features(
    sst_anomaly: Optional[float] = None,
    o2_current: Optional[float] = None,
    dhw: Optional[float] = None,
    alert: Optional[float] = None,
    co2_ppm: Optional[float] = None,
    chlor_anomaly: Optional[float] = None,
    nitrate_anomaly: Optional[float] = None,
    conflict_index: Optional[float] = None,
    threat: str = "hypoxia",
) -> ScoreResult:
    """
    Map physical measurements to a 0–10 threshold proximity score using
    published scientific thresholds, over the inputs that are available.

    References
    ----------
    SST   : IPCC AR6 WG2 Box 3.4  — coral bleaching onset at MMM+1 °C
    O2    : NOAA/EPA — hypoxic zone ≤ 2 mg/L (≈ 1.4 ml/L)
    DHW   : NOAA CRW — alert-2 at 8 DHW, severe mortality at 16 DHW
    CO2   : Caldeira & Wickett 2003 — aragonite dissolution trajectory 280→560 ppm
    Tone  : GDELT DOC average tone, mapped like the Goldstein scale (a proxy)
    """
    comps = component_scores(
        sst_anomaly=sst_anomaly, o2_current=o2_current, dhw=dhw, alert=alert, co2_ppm=co2_ppm,
        chlor_anomaly=chlor_anomaly, nitrate_anomaly=nitrate_anomaly, conflict_index=conflict_index,
    )
    w = THREAT_WEIGHTS.get(threat, THREAT_WEIGHTS["hypoxia"])
    total = sum(w.values())
    available = sum(w[k] for k in comps)
    coverage = round(available / total, 4) if total else 0.0
    if available <= 0 or not any(k in comps for k in REGIONAL_COMPONENTS):
        return ScoreResult(None, coverage, comps)
    raw = sum(comps[k] * w[k] for k in comps) / available * 10.0
    return ScoreResult(round(min(10.0, max(0.0, raw)), 3), coverage, comps)


def tone_to_conflict_index(tone: Optional[float]) -> Optional[float]:
    """GDELT average tone (about -10..+10) to a 0-1 pressure proxy.

    Same mapping the original code used for the Goldstein scale: -10 → 1.0,
    0 → 0.33, +5 and above → 0. A PROXY for media negativity, not a measure
    of conflict.
    """
    if tone is None:
        return None
    return round(_clamp01((5.0 - float(tone)) / 15.0), 4)


# ---------------------------------------------------------------------------
# Step 3: Read features, recompute, write back
# ---------------------------------------------------------------------------
def _days_from_score(s: float) -> int:
    # Full 0–10 scale
    if s >= 9.0: return 14
    if s >= 8.0: return 30
    if s >= 7.0: return 60
    if s >= 6.0: return 90
    if s >= 5.0: return 150
    if s >= 4.0: return 240
    if s >= 3.0: return 365
    if s >= 2.0: return 500
    return 730


NO_DATA_ALERT = "no_data"


def _alert_from_score(s: Optional[float]) -> str:
    if s is None: return NO_DATA_ALERT
    if s >= 7.0: return "critical"
    if s >= 5.0: return "high"
    if s >= 3.5: return "watch"
    return "normal"


SCORE_WINDOW_DAYS = 30


def primary_driver_text(threat: str, row: dict) -> Optional[str]:
    """The component with the largest weighted contribution, with its measured value."""
    comps = component_scores(
        sst_anomaly=row.get("sst_anomaly"), o2_current=row.get("o2_current"), dhw=row.get("dhw_current"),
        alert=row.get("bleaching_alert_level"), co2_ppm=row.get("co2_regional_ppm"),
        chlor_anomaly=row.get("chlorophyll_anomaly"), nitrate_anomaly=row.get("nitrate_anomaly"),
        conflict_index=row.get("conflict_index"),
    )
    regional = {k: v for k, v in comps.items() if k in REGIONAL_COMPONENTS}
    if not regional:
        return None
    w = THREAT_WEIGHTS.get(threat, THREAT_WEIGHTS["hypoxia"])
    key = max(regional, key=lambda k: (regional[k] * w[k], w[k]))
    as_of = row.get("sparse_as_of") or {}

    def dated(col: str, text_: str) -> str:
        when = as_of.get(col)
        return f"{text_} (as of {when})" if when and when != row.get("date") else text_

    def nutrient_text() -> str:
        parts = []
        if row.get("chlorophyll_anomaly") is not None:
            parts.append(dated("chlorophyll_anomaly", f"chl {row['chlorophyll_anomaly']:+.2f} mg/m³"))
        if row.get("nitrate_anomaly") is not None:
            parts.append(dated("nitrate_anomaly", f"nitrate {row['nitrate_anomaly']:+.2f} µmol/L"))
        return ", ".join(parts)

    value_text = {
        "sst": lambda: f"{row['sst_anomaly']:+.2f} °C",
        "o2": lambda: dated("o2_current", f"{row['o2_current']:.2f} ml/L"),
        "dhw": lambda: f"{row['dhw_current']:.1f} °C-weeks",
        "alert": lambda: f"level {row['bleaching_alert_level']:.0f}",
        "nutrient": nutrient_text,
    }[key]()
    return f"{COMPONENT_LABELS[key]} {value_text}"


# Inputs measured rarely (cruises, composites): scoring may use the latest
# earlier value within the window. Order matters only for readability.
SPARSE_COLUMNS = ("o2_current", "nitrate_anomaly", "chlorophyll_anomaly")


def sparse_window_days() -> int:
    from config import settings

    return max(0, int(settings.ocean_sparse_window_days))


def _as_date(value):
    from datetime import date

    return date.fromisoformat(str(value)[:10])


def apply_sparse_window(rows: list[dict], window_days: Optional[int] = None) -> int:
    """For ONE region's rows sorted by date: where a sparse column is NULL,
    use the most recent earlier value at most ``window_days`` old.

    Changes the dicts in place (never the database) and records the date each
    sparse value comes from in ``row["sparse_as_of"]``. Returns how many
    values were taken from an earlier row.
    """
    window = sparse_window_days() if window_days is None else window_days
    last: dict[str, tuple] = {}
    carried = 0
    for row in rows:
        day = _as_date(row["date"])
        as_of = row.setdefault("sparse_as_of", {})
        for col in SPARSE_COLUMNS:
            if row.get(col) is not None:
                last[col] = (row[col], day, str(row["date"])[:10])
                as_of[col] = str(row["date"])[:10]
            elif col in last and 0 <= (day - last[col][1]).days <= window:
                row[col] = last[col][0]
                as_of[col] = last[col][2]
                carried += 1
    return carried


def latest_sparse_values(conn, region_id: str, as_of, window_days: Optional[int] = None) -> dict:
    """{column: (value, date)} for each sparse column's newest value on or
    before ``as_of`` and at most ``window_days`` older. Works with a
    Connection or a Session."""
    window = sparse_window_days() if window_days is None else window_days
    out = {}
    if as_of is None:
        return out
    ref = _as_date(as_of)
    for col in SPARSE_COLUMNS:
        found = conn.execute(
            text(
                f"SELECT date, {col} FROM region_features WHERE region_id = :rid AND {col} IS NOT NULL "
                "AND date <= :d ORDER BY date DESC LIMIT 1"
            ),
            {"rid": region_id, "d": ref.isoformat()},
        ).fetchone()
        if found is not None and (ref - _as_date(found[0])).days <= window:
            out[col] = (float(found[1]), str(found[0])[:10])
    return out


def _forecast_days(scores: list[tuple[str, float]], fallback: float) -> int:
    """Days until the score reaches 8.0, from the forecaster when it can run."""
    try:
        import pandas as pd
        from services.ml_service import _DaysToThresholdForecaster

        if _DaysToThresholdForecaster is not None and len(scores) >= 14:
            frame = pd.DataFrame([{"date": d, "threshold_proximity_score": s} for d, s in scores])
            return int(_DaysToThresholdForecaster().predict(frame)["days_to_threshold"])
    except Exception as exc:  # pragma: no cover - fallback path
        logger.debug("Forecaster unavailable: %s", exc)
    return _days_from_score(fallback)


FEATURE_COLUMNS = (
    "sst_anomaly", "o2_current", "dhw_current", "bleaching_alert_level", "co2_regional_ppm",
    "chlorophyll_anomaly", "nitrate_anomaly", "conflict_index",
)


def run_score_update(engine: Engine) -> dict:
    """Join CO2 and GDELT tone onto feature rows, rescore every row, then
    refresh each region's summary fields and media attention."""
    with engine.begin() as conn:
        # Exact-date joins only: a day without a Mauna Loa value or a GDELT tone stays NULL.
        conn.execute(text(
            "UPDATE region_features SET co2_regional_ppm = "
            "(SELECT ppm FROM co2_daily WHERE co2_daily.date = region_features.date) "
            "WHERE EXISTS (SELECT 1 FROM co2_daily WHERE co2_daily.date = region_features.date)"
        ))
        tones = conn.execute(text(
            "SELECT region_id, date, avg_tone FROM gdelt_daily WHERE avg_tone IS NOT NULL"
        )).fetchall()
        if tones:
            conn.execute(
                text("UPDATE region_features SET conflict_index = :ci WHERE region_id = :rid AND date = :d"),
                [{"ci": tone_to_conflict_index(t.avg_tone), "rid": t.region_id, "d": str(t.date)} for t in tones],
            )

        rows = conn.execute(text(
            f"SELECT region_id, date, {', '.join(FEATURE_COLUMNS)} FROM region_features ORDER BY region_id, date"
        )).fetchall()

        updates = []
        by_region: Dict[str, list[dict]] = {}
        ordered: list[dict] = []
        for r in rows:
            m = dict(r._mapping)
            m["date"] = str(m["date"])
            by_region.setdefault(m["region_id"], []).append(m)
            ordered.append(m)
        window = sparse_window_days()
        carried = sum(apply_sparse_window(ms, window) for ms in by_region.values())
        for m in ordered:
            threat = REGION_META.get(m["region_id"], {}).get("threat", "hypoxia")
            res = score_from_features(
                sst_anomaly=m["sst_anomaly"], o2_current=m["o2_current"], dhw=m["dhw_current"],
                alert=m["bleaching_alert_level"], co2_ppm=m["co2_regional_ppm"],
                chlor_anomaly=m["chlorophyll_anomaly"], nitrate_anomaly=m["nitrate_anomaly"],
                conflict_index=m["conflict_index"], threat=threat,
            )
            m["score"], m["coverage"] = res.score, res.coverage
            flag = 1 if (m["bleaching_alert_level"] is not None and m["bleaching_alert_level"] >= 3) else 0
            updates.append({"sc": res.score, "cov": res.coverage, "flag": flag, "rid": m["region_id"], "d": m["date"]})
        if updates:
            conn.execute(
                text(
                    "UPDATE region_features SET threshold_proximity_score = :sc, data_coverage = :cov, "
                    "scientific_event_flag = :flag WHERE region_id = :rid AND date = :d"
                ),
                updates,
            )

        region_ids = [row[0] for row in conn.execute(text("SELECT id, primary_threat FROM regions")).fetchall()]
        scored_regions = 0
        for rid in region_ids:
            threat = REGION_META.get(rid, {}).get("threat", "hypoxia")
            scored = [m for m in by_region.get(rid, []) if m["score"] is not None]
            recent = scored[-SCORE_WINDOW_DAYS:]
            fields = {
                "score": None, "cov": None, "days": None, "driver": None, "trend": None, "as_of": None,
                "alert": NO_DATA_ALERT,
            }
            if recent:
                scored_regions += 1
                current = round(sum(m["score"] for m in recent) / len(recent), 3)
                days = _forecast_days([(m["date"], m["score"]) for m in scored[-180:]], current)
                trend = None
                if len(scored) >= 2 * SCORE_WINDOW_DAYS:
                    earlier = scored[-2 * SCORE_WINDOW_DAYS:-SCORE_WINDOW_DAYS]
                    delta = current - sum(m["score"] for m in earlier) / len(earlier)
                    direction = "rising" if delta > 0.15 else "falling" if delta < -0.15 else "flat"
                    trend = (
                        f"Threshold proximity {direction} ({delta:+.2f} vs the previous {SCORE_WINDOW_DAYS} days of data). "
                        f"Projected to reach 8.0 in about {days} days at the current trend."
                    )
                fields.update(
                    score=current,
                    cov=round(sum(m["coverage"] for m in recent) / len(recent), 4),
                    days=days,
                    driver=primary_driver_text(threat, recent[-1]),
                    trend=trend,
                    as_of=recent[-1]["date"],
                    alert=_alert_from_score(current),
                )
            conn.execute(
                text(
                    """
                    UPDATE regions SET current_score = :score, data_coverage = :cov, days_to_threshold = :days,
                        alert_level = :alert, primary_driver = :driver, trend_summary = :trend, data_as_of = :as_of,
                        funding_gap = (
                            SELECT SUM(CASE WHEN target_amount > raised_amount THEN target_amount - raised_amount ELSE 0 END)
                            FROM funding_rounds WHERE funding_rounds.region_id = regions.id AND status = 'active'
                        )
                    WHERE id = :rid
                    """
                ),
                {**fields, "rid": rid},
            )

    _record_attestation_runs(engine)
    attention = update_media_attention(engine)
    all_scores = [m["score"] for ms in by_region.values() for m in ms if m["score"] is not None]
    summary = {
        "rows_updated": len(updates),
        "rows_scored": len(all_scores),
        "regions_updated": len(region_ids),
        "regions_scored": scored_regions,
        "gdelt_available": bool(tones),
        "sparse_values_carried": carried,
        "sparse_window_days": window,
        "media_attention_rows": attention,
    }
    if all_scores:
        mean = sum(all_scores) / len(all_scores)
        summary.update(
            score_mean=round(mean, 3),
            score_min=round(min(all_scores), 3),
            score_max=round(max(all_scores), 3),
        )
    logger.info("Score update complete: %s", summary)
    return summary


def _record_attestation_runs(engine: Engine) -> None:
    """regions.attestation_run_id for the scores just written (services/data_attestation.py). Never raises."""
    try:
        from services.data_attestation import record_score_runs

        with engine.begin() as conn:
            record_score_runs(conn)
    except Exception as exc:
        logger.warning("Could not record the attestation run behind the scores: %s", exc)


ATTENTION_WINDOW_DAYS = 30


def update_media_attention(engine: Engine) -> int:
    """media_attention from real GDELT article counts over the 30 days ending at
    the newest stored GDELT day.

    normalized_attention_score is 0-10 on a log scale relative to the
    most-covered region; attention_gap = severity - attention when both exist.
    """
    import math
    from datetime import date, timedelta

    with engine.begin() as conn:
        newest = conn.execute(text("SELECT MAX(date) FROM gdelt_daily")).scalar()
        if not newest:
            return 0
        cutoff = (date.fromisoformat(str(newest)[:10]) - timedelta(days=ATTENTION_WINDOW_DAYS - 1)).isoformat()
        rows = conn.execute(
            text(
                """
                SELECT g.region_id, SUM(g.article_count) AS articles, AVG(g.avg_tone) AS tone,
                       MAX(g.fetched_at) AS fetched_at, MAX(g.source) AS source, COUNT(*) AS days
                FROM gdelt_daily g
                WHERE g.date >= :cutoff
                GROUP BY g.region_id
                """
            ),
            {"cutoff": cutoff},
        ).fetchall()
        rows = [r for r in rows if r.articles is not None or r.tone is not None]
        if not rows:
            return 0
        max_articles = max((float(r.articles or 0) for r in rows), default=0.0)
        severity = dict(conn.execute(text("SELECT id, current_score FROM regions")).fetchall())
        written = 0
        for r in rows:
            attention = None
            if r.articles is not None and max_articles > 0:
                attention = round(10.0 * math.log1p(float(r.articles)) / math.log1p(max_articles), 3)
            sev = severity.get(r.region_id)
            gap = round(sev - attention, 3) if (sev is not None and attention is not None) else None
            params = {
                "rid": r.region_id, "sev": sev, "att": attention, "gap": gap,
                "n": float(r.articles) if r.articles is not None else None,
                "tone": round(float(r.tone), 4) if r.tone is not None else None,
                "win": ATTENTION_WINDOW_DAYS, "src": r.source, "ts": r.fetched_at,
            }
            conn.execute(
                text(
                    """
                    INSERT INTO media_attention (region_id, severity_score, normalized_attention_score, attention_gap,
                        article_count, avg_tone, window_days, source, fetched_at)
                    VALUES (:rid, :sev, :att, :gap, :n, :tone, :win, :src, :ts)
                    ON CONFLICT (region_id) DO UPDATE SET
                        severity_score = excluded.severity_score,
                        normalized_attention_score = excluded.normalized_attention_score,
                        attention_gap = excluded.attention_gap,
                        article_count = excluded.article_count,
                        avg_tone = excluded.avg_tone,
                        window_days = excluded.window_days,
                        source = excluded.source,
                        fetched_at = excluded.fetched_at
                    """
                ),
                params,
            )
            written += 1
    return written


if __name__ == "__main__":
    import sys, os
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    from database import engine
    result = run_score_update(engine)
    print(result)
