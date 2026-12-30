"""Deterministic demo seed for a fresh (non-Snowflake) database.

Runs automatically from the app lifespan when the ``regions`` table is empty,
or by hand with ``python seed.py``. Every insert is idempotent
(``ON CONFLICT DO NOTHING``), so running it twice changes nothing.

What it creates
---------------
- the 8 monitored regions (ids match score_pipeline.REGION_META)
- 90 days of region_features per region from a seeded RNG, scored with the
  same scientific formula as score_pipeline.score_from_features
- one active funding round per region (id ``round_<region_id>``) plus one
  closed historical round
- counterfactual case studies (including ``gbr_2016``)
- a small charity registry (real organisations and EINs, placeholder scores)
- media_attention and news_reports rows

All measurements, costs, scores and populations are SYNTHETIC demo values
chosen to sit in realistic ranges. They are not observations. The app marks
this with app_meta.data_mode = "demo_seed".
"""
from __future__ import annotations

import logging
import math
import random
from datetime import date, datetime, timedelta, timezone
from typing import Any, Optional

from sqlalchemy import text
from sqlalchemy.engine import Engine

from score_pipeline import NEUTRAL_CONFLICT, REGION_META, _alert_from_score, _days_from_score, score_from_features

logger = logging.getLogger(__name__)

SEED = 20260416
SEED_VERSION = "1"
HISTORY_DAYS = 90

# id -> display data. Coordinates are region centres used by the globe.
REGIONS: dict[str, dict[str, Any]] = {
    "great_barrier_reef": {"name": "Great Barrier Reef", "lat": -18.2, "lon": 147.7, "population": 1_100_000, "gap": 42_000_000},
    "coral_triangle": {"name": "Coral Triangle", "lat": -2.4, "lon": 122.2, "population": 3_400_000, "gap": 58_000_000},
    "mekong_delta": {"name": "Mekong Delta", "lat": 10.0, "lon": 105.8, "population": 17_000_000, "gap": 35_000_000},
    "arabian_sea": {"name": "Arabian Sea", "lat": 15.5, "lon": 65.2, "population": 2_600_000, "gap": 27_000_000},
    "bengal_bay": {"name": "Bay of Bengal", "lat": 14.5, "lon": 88.3, "population": 9_800_000, "gap": 64_000_000},
    "california_current": {"name": "California Current", "lat": 34.0, "lon": -120.0, "population": 820_000, "gap": 18_000_000},
    "gulf_of_mexico": {"name": "Gulf of Mexico", "lat": 25.3, "lon": -90.4, "population": 1_900_000, "gap": 31_000_000},
    "baltic_sea": {"name": "Baltic Sea", "lat": 58.6, "lon": 19.3, "population": 1_300_000, "gap": 22_000_000},
}

# (start, end) over the 90-day window, plus noise sd. Units follow region_features:
# sst_anomaly °C, o2_current ml/L, chlorophyll/nitrate anomalies, co2 ppm, dhw °C-weeks, alert 0-4.
PROFILES: dict[str, dict[str, tuple[float, float, float]]] = {
    "great_barrier_reef": {"sst": (1.8, 2.9, 0.12), "o2": (4.6, 4.2, 0.06), "chl": (0.3, 0.5, 0.08), "no3": (0.4, 0.6, 0.1), "co2": (421.0, 423.5, 0.4), "dhw": (6.0, 15.5, 0.5), "alert": (2.0, 4.0, 0.0)},
    "coral_triangle": {"sst": (1.3, 2.2, 0.12), "o2": (4.7, 4.4, 0.06), "chl": (0.4, 0.6, 0.08), "no3": (0.5, 0.8, 0.1), "co2": (421.5, 424.0, 0.4), "dhw": (3.5, 10.5, 0.5), "alert": (1.5, 3.2, 0.0)},
    "bengal_bay": {"sst": (1.0, 1.7, 0.12), "o2": (3.6, 3.1, 0.08), "chl": (0.6, 0.9, 0.1), "no3": (1.0, 1.5, 0.15), "co2": (422.0, 424.0, 0.4), "dhw": (2.0, 6.5, 0.4), "alert": (1.0, 2.2, 0.0)},
    "mekong_delta": {"sst": (0.7, 1.1, 0.1), "o2": (3.0, 2.3, 0.08), "chl": (1.0, 1.5, 0.12), "no3": (2.0, 3.0, 0.2), "co2": (422.0, 424.5, 0.4), "dhw": (0.5, 1.5, 0.2), "alert": (0.0, 1.0, 0.0)},
    "arabian_sea": {"sst": (0.8, 1.2, 0.1), "o2": (2.6, 2.0, 0.08), "chl": (0.9, 1.2, 0.1), "no3": (1.6, 2.2, 0.2), "co2": (421.0, 423.0, 0.4), "dhw": (1.0, 2.5, 0.3), "alert": (0.0, 1.0, 0.0)},
    "gulf_of_mexico": {"sst": (0.9, 1.3, 0.1), "o2": (2.6, 2.0, 0.08), "chl": (1.1, 1.6, 0.12), "no3": (2.2, 3.2, 0.2), "co2": (420.5, 422.5, 0.4), "dhw": (1.0, 3.0, 0.3), "alert": (0.0, 1.5, 0.0)},
    "baltic_sea": {"sst": (0.8, 1.3, 0.1), "o2": (2.9, 2.4, 0.08), "chl": (0.8, 1.2, 0.1), "no3": (1.5, 2.1, 0.2), "co2": (420.0, 421.5, 0.4), "dhw": (0.0, 0.5, 0.1), "alert": (0.0, 0.0, 0.0)},
    "california_current": {"sst": (0.6, 1.0, 0.1), "o2": (4.0, 3.6, 0.07), "chl": (0.4, 0.6, 0.08), "no3": (0.8, 1.1, 0.12), "co2": (436.0, 448.0, 0.8), "dhw": (0.5, 1.5, 0.2), "alert": (0.0, 0.5, 0.0)},
}

DRIVER_LABELS = {
    "sst": ("SST Anomaly", lambda v: f"{v:+.1f}°C"),
    "o2": ("Dissolved O₂", lambda v: f"{v:.1f} ml/L"),
    "dhw": ("Degree Heating Weeks", lambda v: f"{v:.1f} DHW"),
    "co2": ("Regional CO₂", lambda v: f"{v:.0f} ppm"),
    "nutrient": ("Nutrient Loading", lambda v: f"chl {v:+.2f} mg/m³"),
}
PRIMARY_DRIVER = {"thermal": "sst", "hypoxia": "o2", "acidification": "co2"}

# Real organisations and EINs. Scores are demo placeholders, not ratings.
CHARITIES = [
    {"ein": "52-1693387", "name": "World Wildlife Fund", "region_id": "coral_triangle", "overall": 92.0, "fin": 90.0, "acc": 94.0, "per": 0.82, "active": "global,coral_triangle,baltic_sea"},
    {"ein": "53-0242652", "name": "The Nature Conservancy", "region_id": "great_barrier_reef", "overall": 90.0, "fin": 88.0, "acc": 93.0, "per": 0.78, "active": "great_barrier_reef,california_current,gulf_of_mexico"},
    {"ein": "52-1498708", "name": "Conservation International Foundation", "region_id": "coral_triangle", "overall": 89.0, "fin": 86.0, "acc": 91.0, "per": 0.84, "active": "coral_triangle,great_barrier_reef"},
    {"ein": "23-7245152", "name": "Ocean Conservancy", "region_id": "gulf_of_mexico", "overall": 87.0, "fin": 85.0, "acc": 90.0, "per": 0.80, "active": "gulf_of_mexico,california_current"},
    {"ein": "95-1831116", "name": "Direct Relief", "region_id": "bengal_bay", "overall": 95.0, "fin": 96.0, "acc": 95.0, "per": 0.99, "active": "bengal_bay,mekong_delta,arabian_sea"},
    {"ein": "53-0196605", "name": "American National Red Cross", "region_id": "gulf_of_mexico", "overall": 84.0, "fin": 82.0, "acc": 88.0, "per": 0.90, "active": "gulf_of_mexico"},
]

ROUND_PARTNERS = {
    "great_barrier_reef": "53-0242652",
    "coral_triangle": "52-1498708",
    "mekong_delta": "95-1831116",
    "arabian_sea": "95-1831116",
    "bengal_bay": "95-1831116",
    "california_current": "23-7245152",
    "gulf_of_mexico": "23-7245152",
    "baltic_sea": "52-1693387",
}

# Real events; costs are illustrative demo estimates (USD).
CASES = [
    {"case_id": "gbr_2016", "region_id": "great_barrier_reef", "event_name": "Great Barrier Reef mass bleaching", "year": 2016, "warn": "2015-11-01", "crossed": "2016-03-15", "prev": 120_000_000, "rec": 1_380_000_000},
    {"case_id": "cor_2010", "region_id": "coral_triangle", "event_name": "Southeast Asia coral bleaching", "year": 2010, "warn": "2010-03-01", "crossed": "2010-06-01", "prev": 95_000_000, "rec": 870_000_000},
    {"case_id": "cal_2015", "region_id": "california_current", "event_name": "Northeast Pacific marine heatwave", "year": 2015, "warn": "2014-06-01", "crossed": "2015-05-01", "prev": 60_000_000, "rec": 690_000_000},
    {"case_id": "gom_2017", "region_id": "gulf_of_mexico", "event_name": "Record Gulf of Mexico hypoxic zone", "year": 2017, "warn": "2017-06-01", "crossed": "2017-07-30", "prev": 80_000_000, "rec": 820_000_000},
    {"case_id": "mek_2016", "region_id": "mekong_delta", "event_name": "Mekong Delta drought and saltwater intrusion", "year": 2016, "warn": "2015-12-01", "crossed": "2016-03-01", "prev": 70_000_000, "rec": 640_000_000},
    {"case_id": "ben_2020", "region_id": "bengal_bay", "event_name": "Cyclone Amphan storm surge", "year": 2020, "warn": "2020-05-16", "crossed": "2020-05-20", "prev": 150_000_000, "rec": 1_900_000_000},
    {"case_id": "bal_2018", "region_id": "baltic_sea", "event_name": "Baltic Sea summer heatwave and hypoxia", "year": 2018, "warn": "2018-06-15", "crossed": "2018-08-01", "prev": 45_000_000, "rec": 410_000_000},
]

NEWS_SOURCES = {
    "thermal": ("NOAA Coral Reef Watch", "https://coralreefwatch.noaa.gov/"),
    "hypoxia": ("NOAA National Centers for Coastal Ocean Science", "https://coastalscience.noaa.gov/"),
    "acidification": ("NOAA Ocean Acidification Program", "https://oceanacidification.noaa.gov/"),
}


def _series(rng: random.Random, start: float, end: float, sd: float, n: int, lo: float, hi: float) -> list[float]:
    out = []
    for i in range(n):
        frac = i / max(1, n - 1)
        seasonal = math.sin(i / 9.0) * sd * 0.8
        value = start + (end - start) * frac + seasonal + rng.gauss(0.0, sd)
        out.append(round(min(hi, max(lo, value)), 3))
    return out


def build_features(region_id: str, today: date) -> list[dict[str, Any]]:
    rng = random.Random(f"{SEED}:{region_id}")
    p = PROFILES[region_id]
    n = HISTORY_DAYS
    sst = _series(rng, *p["sst"], n, -1.0, 4.0)
    o2 = _series(rng, *p["o2"], n, 0.5, 7.0)
    chl = _series(rng, *p["chl"], n, -1.0, 3.0)
    no3 = _series(rng, *p["no3"], n, -1.0, 5.0)
    co2 = _series(rng, *p["co2"], n, 400.0, 480.0)
    dhw = _series(rng, *p["dhw"], n, 0.0, 20.0)
    alert_start, alert_end, _ = p["alert"]
    threat = REGION_META[region_id]["threat"]
    rows = []
    for i in range(n):
        day = today - timedelta(days=n - 1 - i)
        alert = round(min(4.0, max(0.0, alert_start + (alert_end - alert_start) * i / (n - 1))))
        score = score_from_features(
            sst_anomaly=sst[i], o2_current=o2[i], dhw=dhw[i], alert=float(alert), co2_ppm=co2[i],
            chlor_anomaly=chl[i], nitrate_anomaly=no3[i], conflict_index=NEUTRAL_CONFLICT, threat=threat,
        )
        rows.append({
            "region_id": region_id,
            "date": day.isoformat(),
            "sst_anomaly": sst[i],
            "o2_current": o2[i],
            "chlorophyll_anomaly": chl[i],
            "co2_regional_ppm": co2[i],
            "nitrate_anomaly": no3[i],
            "threshold_proximity_score": score,
            "scientific_event_flag": 1 if score >= 6.5 and i % 11 == 0 else 0,
            "active_situation_reports": int(max(0, round(score - 3 + rng.random()))),
            "dhw_current": dhw[i],
            "bleaching_alert_level": float(alert),
        })
    return rows


def _forecast_days(rows: list[dict[str, Any]], fallback_score: float) -> int:
    try:
        import pandas as pd
        from services.ml_service import _DaysToThresholdForecaster

        if _DaysToThresholdForecaster is not None:
            frame = pd.DataFrame([{"date": r["date"], "threshold_proximity_score": r["threshold_proximity_score"]} for r in rows])
            return int(_DaysToThresholdForecaster().predict(frame)["days_to_threshold"])
    except Exception as exc:  # pragma: no cover - fallback path
        logger.debug("Forecaster unavailable for seed: %s", exc)
    return _days_from_score(fallback_score)


def _primary_driver(threat: str, latest: dict[str, Any]) -> str:
    key = PRIMARY_DRIVER[threat]
    if threat == "thermal" and latest["dhw_current"] >= 8:
        key = "dhw"
    if threat == "hypoxia" and latest["chlorophyll_anomaly"] > 1.3:
        key = "nutrient"
    value = {
        "sst": latest["sst_anomaly"], "o2": latest["o2_current"], "dhw": latest["dhw_current"],
        "co2": latest["co2_regional_ppm"], "nutrient": latest["chlorophyll_anomaly"],
    }[key]
    label, fmt = DRIVER_LABELS[key]
    return f"{label} {fmt(value)}"


def _insert(conn, table: str, row: dict[str, Any], conflict_cols: str) -> int:
    cols = ", ".join(row)
    params = ", ".join(f":{c}" for c in row)
    result = conn.execute(
        text(f"INSERT INTO {table} ({cols}) VALUES ({params}) ON CONFLICT ({conflict_cols}) DO NOTHING"),
        row,
    )
    return result.rowcount or 0


def regions_empty(engine: Engine) -> bool:
    with engine.connect() as conn:
        return (conn.execute(text("SELECT COUNT(*) FROM regions")).scalar() or 0) == 0


def seed(engine: Engine, today: Optional[date] = None) -> dict[str, int]:
    """Insert the demo dataset. Idempotent. Refuses to write to Snowflake."""
    if engine.dialect.name == "snowflake":
        logger.info("Snowflake backend detected: demo seed skipped")
        return {}
    today = today or datetime.now(timezone.utc).date()
    counts = {k: 0 for k in ("regions", "region_features", "funding_rounds", "counterfactual_cases", "charity_registry", "media_attention", "news_reports")}

    with engine.begin() as conn:
        for c in CHARITIES:
            counts["charity_registry"] += _insert(conn, "charity_registry", {
                "ein": c["ein"], "region_id": c["region_id"], "name": c["name"], "overall_score": c["overall"],
                "financial_score": c["fin"], "accountability_score": c["acc"], "program_expense_ratio": c["per"],
                "active_regions": c["active"],
            }, "ein")

        case_multiplier = {case["region_id"]: round(case["rec"] / case["prev"], 2) for case in CASES}

        for idx, (region_id, info) in enumerate(REGIONS.items()):
            threat = REGION_META[region_id]["threat"]
            rows = build_features(region_id, today)
            recent = rows[-30:]
            current = round(sum(r["threshold_proximity_score"] for r in recent) / len(recent), 3)
            days = _forecast_days(rows, current)
            latest = rows[-1]
            first_month = sum(r["threshold_proximity_score"] for r in rows[:30]) / 30
            trend = current - first_month
            direction = "rising" if trend > 0.15 else "falling" if trend < -0.15 else "flat"

            counts["regions"] += _insert(conn, "regions", {
                "id": region_id, "name": info["name"], "lat": info["lat"], "lon": info["lon"],
                "current_score": current, "days_to_threshold": days, "funding_gap": float(info["gap"]),
                "primary_threat": threat, "alert_level": _alert_from_score(current),
                "population_affected": info["population"], "primary_driver": _primary_driver(threat, latest),
                "trend_summary": (
                    f"Threshold proximity {direction} ({trend:+.2f} over 60 days). "
                    f"Projected to reach 8.0 in about {days} days at the current trend."
                ),
            }, "id")

            for r in rows:
                counts["region_features"] += _insert(conn, "region_features", r, "region_id, date")

            raised_share = 0.12 + 0.07 * (idx % 6)
            target = round(info["gap"] * 0.25, -3)
            counts["funding_rounds"] += _insert(conn, "funding_rounds", {
                "id": f"round_{region_id}", "region_id": region_id,
                "title": f"{info['name']} Resilience Round", "target_amount": target,
                "raised_amount": round(target * raised_share, 2), "status": "active",
                "deadline": (today + timedelta(days=60 + 15 * idx)).isoformat(),
                "cost_multiplier": case_multiplier.get(region_id, 8.5), "partner_ein": ROUND_PARTNERS[region_id],
            }, "id")

            attention = round(max(0.5, 7.5 - current * 0.6 - (idx % 3)), 2)
            counts["media_attention"] += _insert(conn, "media_attention", {
                "region_id": region_id, "severity_score": current,
                "normalized_attention_score": attention, "attention_gap": round(current - attention, 2),
            }, "region_id")

            source_org, source_url = NEWS_SOURCES[threat]
            peak = max(rows, key=lambda r: r["threshold_proximity_score"])
            headlines = [
                (f"{info['name']}: threshold proximity at {current:.1f}/10 ({_alert_from_score(current)})",
                 f"30-day mean proximity score {current:.2f}; primary driver {_primary_driver(threat, latest)}."),
                (f"{info['name']}: 90-day peak stress recorded on {peak['date']}",
                 f"Peak score {peak['threshold_proximity_score']:.2f} with SST anomaly {peak['sst_anomaly']:+.2f} °C "
                 f"and dissolved O₂ {peak['o2_current']:.2f} ml/L."),
                (f"{info['name']}: funding gap of ${info['gap'] / 1e6:.0f}M against rising stress",
                 f"Trend {direction} ({trend:+.2f}); about {days} days to the 8.0 threshold at the current rate."),
            ]
            for n, (title, body) in enumerate(headlines):
                counts["news_reports"] += _insert(conn, "news_reports", {
                    "id": f"seed_{region_id}_{n}", "region_id": region_id, "title": title,
                    "source_type": "threshold_signal", "source_org": f"THRESHOLD signal monitor (demo data; reference: {source_org})",
                    "date": (today - timedelta(days=2 + 5 * n)).isoformat(),
                    "body_summary": body + " Generated from THRESHOLD's synthetic demo series.",
                    "url": source_url, "urgency_score": round(min(10.0, current + 1.0 - n * 0.6), 2),
                    "disaster_type": threat,
                }, "id")

        # One closed historical round (for status handling in the UI and tests).
        counts["funding_rounds"] += _insert(conn, "funding_rounds", {
            "id": "round_baltic_sea_2025", "region_id": "baltic_sea", "title": "Baltic Sea Hypoxia Pilot (closed)",
            "target_amount": 1_500_000.0, "raised_amount": 1_500_000.0, "status": "closed",
            "deadline": (today - timedelta(days=120)).isoformat(), "cost_multiplier": case_multiplier.get("baltic_sea", 8.5),
            "partner_ein": "52-1693387",
        }, "id")

        for case in CASES:
            counts["counterfactual_cases"] += _insert(conn, "counterfactual_cases", {
                "case_id": case["case_id"], "region_id": case["region_id"], "event_name": case["event_name"],
                "year_crossed": case["year"], "prevention_cost": float(case["prev"]), "recovery_cost": float(case["rec"]),
                "cost_multiplier": round(case["rec"] / case["prev"], 2), "early_warning_date": case["warn"],
                "threshold_crossed_date": case["crossed"], "data_source": "Illustrative cost estimate (demo seed)",
            }, "case_id")

        now = datetime.now(timezone.utc).isoformat()
        for key, value in (("data_mode", "demo_seed"), ("seed_version", SEED_VERSION), ("last_data_refresh", now)):
            conn.execute(
                text("INSERT INTO app_meta (key, value) VALUES (:k, :v) ON CONFLICT(key) DO UPDATE SET value = excluded.value"),
                {"k": key, "v": value},
            )

    logger.info("Demo seed inserted: %s", counts)
    return counts


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    from database import engine, init_db

    init_db()
    print(seed(engine))
