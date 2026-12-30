"""Static reference data for a fresh (non-Snowflake) database.

Runs from the app lifespan on every start (every insert is idempotent,
``ON CONFLICT DO NOTHING``), or by hand with ``python seed.py``.

Only real, static facts and the project's own configuration live here:

- the 8 monitored regions: names and coordinates (ids match
  score_pipeline.REGION_META). Scores, drivers and trends start NULL and are
  computed from ingested measurements (backend/ingest).
- one funding round per region with the project's target amount, raised
  amount 0 and no contributions.
- charity candidates: real organisations and their EINs. They are hidden
  until ProPublica's Nonprofit Explorer confirms the EIN (ingest/propublica).
- counterfactual case studies: real historical events and their years. Cost
  fields, dates and source URLs are NULL until a sourced figure is added.

No measurement, score, cost, raised amount, headline or attention figure is
generated here.
"""
from __future__ import annotations

import logging
from datetime import date, datetime, timedelta, timezone
from typing import Any, Optional

from sqlalchemy import text
from sqlalchemy.engine import Engine

from score_pipeline import NO_DATA_ALERT, REGION_META

logger = logging.getLogger(__name__)

SEED_VERSION = "2-real-data"

# id -> name and the coordinates the globe uses for the region centre.
REGIONS: dict[str, dict[str, Any]] = {
    "great_barrier_reef": {"name": "Great Barrier Reef", "lat": -18.2, "lon": 147.7},
    "coral_triangle": {"name": "Coral Triangle", "lat": -2.4, "lon": 122.2},
    "mekong_delta": {"name": "Mekong Delta", "lat": 10.0, "lon": 105.8},
    "arabian_sea": {"name": "Arabian Sea", "lat": 15.5, "lon": 65.2},
    "bengal_bay": {"name": "Bay of Bengal", "lat": 14.5, "lon": 88.3},
    "california_current": {"name": "California Current", "lat": 34.0, "lon": -120.0},
    "gulf_of_mexico": {"name": "Gulf of Mexico", "lat": 25.3, "lon": -90.4},
    "baltic_sea": {"name": "Baltic Sea", "lat": 58.6, "lon": 19.3},
}

# Funding targets are the project's own goals (configuration, not measurements).
ROUND_TARGETS_USD: dict[str, float] = {
    "great_barrier_reef": 10_500_000.0,
    "coral_triangle": 14_500_000.0,
    "mekong_delta": 8_750_000.0,
    "arabian_sea": 6_750_000.0,
    "bengal_bay": 16_000_000.0,
    "california_current": 4_500_000.0,
    "gulf_of_mexico": 7_750_000.0,
    "baltic_sea": 5_500_000.0,
}
ROUND_DURATION_DAYS = 180

# Real organisations and EINs. Shown only after ProPublica verifies the EIN.
# active_regions is THRESHOLD's own mapping of where each is a candidate partner.
CHARITIES = [
    {"ein": "52-1693387", "name": "World Wildlife Fund", "region_id": "coral_triangle", "active": "global,coral_triangle,baltic_sea"},
    {"ein": "53-0242652", "name": "The Nature Conservancy", "region_id": "great_barrier_reef", "active": "great_barrier_reef,california_current,gulf_of_mexico"},
    {"ein": "52-1498708", "name": "Conservation International Foundation", "region_id": "coral_triangle", "active": "coral_triangle,great_barrier_reef"},
    {"ein": "23-7245152", "name": "Ocean Conservancy", "region_id": "gulf_of_mexico", "active": "gulf_of_mexico,california_current"},
    {"ein": "95-1831116", "name": "Direct Relief", "region_id": "bengal_bay", "active": "bengal_bay,mekong_delta,arabian_sea"},
    {"ein": "53-0196605", "name": "American National Red Cross", "region_id": "gulf_of_mexico", "active": "gulf_of_mexico"},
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

# Real historical events (name + year). No sourced cost figures are in hand,
# so costs, dates and source_url stay NULL rather than being estimated.
CASES = [
    {"case_id": "gbr_2016", "region_id": "great_barrier_reef", "event_name": "Great Barrier Reef mass bleaching", "year": 2016},
    {"case_id": "cor_2010", "region_id": "coral_triangle", "event_name": "Southeast Asia coral bleaching", "year": 2010},
    {"case_id": "cal_2015", "region_id": "california_current", "event_name": "Northeast Pacific marine heatwave", "year": 2015},
    {"case_id": "gom_2017", "region_id": "gulf_of_mexico", "event_name": "Record Gulf of Mexico hypoxic zone", "year": 2017},
    {"case_id": "mek_2016", "region_id": "mekong_delta", "event_name": "Mekong Delta drought and saltwater intrusion", "year": 2016},
    {"case_id": "ben_2020", "region_id": "bengal_bay", "event_name": "Cyclone Amphan storm surge", "year": 2020},
    {"case_id": "bal_2018", "region_id": "baltic_sea", "event_name": "Baltic Sea summer heatwave and hypoxia", "year": 2018},
]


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
    """Insert the static reference data. Idempotent. Refuses to write to Snowflake."""
    if engine.dialect.name == "snowflake":
        logger.info("Snowflake backend detected: reference seed skipped")
        return {}
    today = today or datetime.now(timezone.utc).date()
    counts = {k: 0 for k in ("regions", "funding_rounds", "counterfactual_cases", "charity_registry")}

    with engine.begin() as conn:
        for c in CHARITIES:
            counts["charity_registry"] += _insert(conn, "charity_registry", {
                "ein": c["ein"], "region_id": c["region_id"], "name": c["name"], "overall_score": None,
                "active_regions": c["active"], "verified": 0,
            }, "ein")

        for idx, (region_id, info) in enumerate(REGIONS.items()):
            target = ROUND_TARGETS_USD[region_id]
            counts["regions"] += _insert(conn, "regions", {
                "id": region_id, "name": info["name"], "lat": info["lat"], "lon": info["lon"],
                "current_score": None, "days_to_threshold": None, "funding_gap": target,
                "primary_threat": REGION_META[region_id]["threat"], "alert_level": NO_DATA_ALERT,
                "population_affected": None, "primary_driver": None, "trend_summary": None,
                "data_coverage": None, "data_as_of": None,
            }, "id")
            counts["funding_rounds"] += _insert(conn, "funding_rounds", {
                "id": f"round_{region_id}", "region_id": region_id,
                "title": f"{info['name']} Resilience Round", "target_amount": target,
                "raised_amount": 0.0, "status": "active",
                "deadline": (today + timedelta(days=ROUND_DURATION_DAYS)).isoformat(),
                "cost_multiplier": None, "partner_ein": ROUND_PARTNERS[region_id],
            }, "id")

        for case in CASES:
            counts["counterfactual_cases"] += _insert(conn, "counterfactual_cases", {
                "case_id": case["case_id"], "region_id": case["region_id"], "event_name": case["event_name"],
                "year_crossed": case["year"], "prevention_cost": None, "recovery_cost": None,
                "cost_multiplier": None, "early_warning_date": None, "threshold_crossed_date": None,
                "data_source": None, "source_url": None,
            }, "case_id")

        conn.execute(
            text("INSERT INTO app_meta (key, value) VALUES ('seed_version', :v) ON CONFLICT(key) DO UPDATE SET value = excluded.value"),
            {"v": SEED_VERSION},
        )

    if any(counts.values()):
        logger.info("Reference seed inserted: %s", counts)
    return counts


def purge_demo_seed(engine: Engine) -> bool:
    """Remove the synthetic rows an older build wrote (app_meta.data_mode = 'demo_seed').

    Deletes every generated feature, news and media row, the made-up closed
    round, placeholder charity scores and illustrative case costs, and resets
    seeded rounds' raised amounts (they were generated, not contributed).
    Returns True when something was purged.
    """
    if engine.dialect.name == "snowflake":
        return False
    with engine.begin() as conn:
        mode = conn.execute(text("SELECT value FROM app_meta WHERE key = 'data_mode'")).scalar()
        if mode != "demo_seed":
            return False
        conn.execute(text("DELETE FROM region_features"))
        conn.execute(text("DELETE FROM media_attention"))
        conn.execute(text("DELETE FROM news_reports WHERE id LIKE 'seed_%'"))
        conn.execute(text("DELETE FROM funding_rounds WHERE id = 'round_baltic_sea_2025'"))
        conn.execute(text(
            "UPDATE funding_rounds SET raised_amount = 0, cost_multiplier = NULL WHERE id IN ("
            + ", ".join(f"'round_{rid}'" for rid in REGIONS) + ")"
        ))
        conn.execute(text(
            "UPDATE charity_registry SET overall_score = NULL, financial_score = NULL, "
            "accountability_score = NULL, program_expense_ratio = NULL"
        ))
        conn.execute(text(
            "UPDATE counterfactual_cases SET prevention_cost = NULL, recovery_cost = NULL, cost_multiplier = NULL, "
            "early_warning_date = NULL, threshold_crossed_date = NULL, data_source = NULL "
            "WHERE data_source LIKE '%demo seed%'"
        ))
        conn.execute(text(
            "UPDATE regions SET current_score = NULL, days_to_threshold = NULL, population_affected = NULL, "
            "primary_driver = NULL, trend_summary = NULL, data_coverage = NULL, data_as_of = NULL, alert_level = :a"
        ), {"a": NO_DATA_ALERT})
        conn.execute(text("DELETE FROM app_meta WHERE key IN ('data_mode', 'last_data_refresh')"))
    logger.warning("Removed synthetic demo-seed rows written by an older build")
    return True


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    from database import engine, init_db

    init_db()
    print(seed(engine))
