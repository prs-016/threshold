from __future__ import annotations

from sqlalchemy import text

REGION_IDS = {
    "great_barrier_reef", "coral_triangle", "mekong_delta", "arabian_sea",
    "bengal_bay", "california_current", "gulf_of_mexico", "baltic_sea",
}


def test_health_endpoint(client) -> None:
    response = client.get("/api/v1/health")
    assert response.status_code == 200
    payload = response.json()
    assert payload["status"] == "ok"
    assert payload["db_connected"] is True
    assert payload["models_loaded"] is True
    assert payload["database"] == "sqlite"
    assert payload["data_mode"] == "live"  # fixtures were just ingested
    assert payload["last_data_refresh"]
    assert client.get("/health").json() == payload


def test_health_reports_db_down(client, monkeypatch) -> None:
    import main

    monkeypatch.setattr(main, "check_db_connection", lambda: False)
    body = client.get("/health").json()
    assert body["db_connected"] is False
    assert body["status"] == "degraded"


def test_regions_endpoints(client) -> None:
    regions = client.get("/api/v1/regions")
    assert regions.status_code == 200
    data = regions.json()
    assert {r["id"] for r in data} == REGION_IDS
    scores = [r["threshold_proximity_score"] for r in data]
    scored = [s for s in scores if s is not None]
    assert scored == sorted(scored, reverse=True)
    assert scores[: len(scored)] == scored, "regions without data are listed last"
    by_id = {r["id"]: r for r in data}
    # California Current and Baltic Sea have no CRW station: raw SST only, no score.
    for rid in ("california_current", "baltic_sea"):
        assert by_id[rid]["threshold_proximity_score"] is None
        assert by_id[rid]["alert_level"] == "no_data"
        assert by_id[rid]["data_coverage"] is None
        assert by_id[rid]["population_affected"] is None
    gbr = by_id["great_barrier_reef"]
    assert gbr["threshold_proximity_score"] is not None
    assert 0 < gbr["data_coverage"] < 1, "O2, nitrate and chlorophyll are not measured"

    region = client.get("/api/v1/regions/great_barrier_reef")
    assert region.status_code == 200
    body = region.json()
    assert body["primary_threat"] == "thermal"
    assert body["primary_driver"]
    assert body["latest_dhw"] is not None
    assert body["latest_o2_current"] is None and body["latest_chlorophyll_anomaly"] is None
    assert body["data_source"].startswith("noaa_crw:")

    assert client.get("/api/v1/regions/not_a_region").status_code == 404

    trajectory = client.get("/api/v1/regions/great_barrier_reef/trajectory")
    assert trajectory.status_code == 200
    traj = trajectory.json()
    assert len(traj["trajectory"]) == 12
    assert traj["days_to_threshold"] > 0

    signals = client.get("/api/v1/regions/great_barrier_reef/stress-signals")
    assert signals.status_code == 200
    points = signals.json()
    assert len(points) >= 30
    dates = [p["date"] for p in points]
    assert dates == sorted(dates), "signals are returned oldest-first"

    overlay = client.get("/api/v1/regions/bio-overlay")
    assert overlay.status_code == 200
    points = overlay.json()
    assert len(points) == 8, "one point per region with data, no jittered copies"
    assert all(p["o2_current"] is None for p in points)


def test_stress_signals_keep_newest_rows(client) -> None:
    """Regression: ORDER BY date ASC LIMIT dropped the newest rows."""
    from database import engine

    with engine.connect() as conn:
        newest = conn.execute(text("SELECT MAX(date) FROM region_features WHERE region_id = 'baltic_sea'")).scalar()
    points = client.get("/api/v1/regions/baltic_sea/stress-signals").json()
    assert points[-1]["date"] == newest


def test_triage_filters(client) -> None:
    response = client.get(
        "/api/v1/triage",
        params={"threat_type": "thermal", "max_days": 5000, "sort_by": "current_score", "order": "desc"},
    )
    assert response.status_code == 200
    items = response.json()
    assert items
    assert all(item["threat_type"] == "thermal" for item in items)
    assert all(item["days_to_threshold"] <= 5000 for item in items)
    scores = [item["current_score"] for item in items]
    assert scores == sorted(scores, reverse=True)
    assert all(item["impact_value"] is None for item in items), "no population data, no impact value"

    # NULL scores sort last in both directions.
    asc = client.get("/api/v1/triage", params={"sort_by": "current_score", "order": "asc"}).json()
    assert asc[-1]["current_score"] is None


def test_funding_endpoints_and_contribution_flow(client) -> None:
    gap = client.get("/api/v1/funding/gap")
    assert gap.status_code == 200
    gap_rows = gap.json()
    assert len(gap_rows) == 8, "one row per region even with several rounds"
    assert {row["region_id"] for row in gap_rows} == REGION_IDS

    rounds = client.get("/api/v1/funding/rounds")
    assert rounds.status_code == 200
    by_id = {r["id"]: r for r in rounds.json()}
    assert by_id["round_great_barrier_reef"]["partner_name"] == "The Nature Conservancy"

    detail = client.get("/api/v1/funding/rounds/round_great_barrier_reef")
    assert detail.status_code == 200
    before = detail.json()["raised_amount"]
    assert detail.json()["remaining_gap"] >= 0

    contribution = client.post(
        "/api/v1/funding/rounds/round_great_barrier_reef/contribute",
        json={"amount_usd": 50, "donor_email": "donor@example.com"},
    )
    assert contribution.status_code == 200
    payload = contribution.json()
    assert payload["status"] == "demo_pledge"
    assert payload["stripe_status"] == "demo_pledge"
    assert payload["mode"] == "demo"
    assert payload["client_secret"] is None
    assert payload["on_chain"] is False
    assert payload["blockchain_hash"].startswith("mock_")
    assert payload["blockchain_status"] == "mock_not_on_chain"
    assert payload["raised_amount"] == round(before + 50, 2)

    impact = client.get("/api/v1/funding/impact")
    assert impact.status_code == 200
    assert impact.json()


def test_contribution_memo_is_structured_json(client) -> None:
    import json

    from database import engine

    resp = client.post("/api/v1/funding/rounds/round_coral_triangle/contribute", json={"amount_usd": 25})
    assert resp.status_code == 200
    with engine.connect() as conn:
        memo = conn.execute(
            text("SELECT memo FROM solana_transactions WHERE tx_hash = :h"), {"h": resp.json()["blockchain_hash"]}
        ).scalar()
    record = json.loads(memo)
    assert record["app"] == "threshold"
    assert record["round_id"] == "round_coral_triangle"
    assert record["amount_usd"] == 25.0
    assert record["contribution_id"] == resp.json()["contribution_id"]
    assert record["kind"] == "contribution"


def test_news_counterfactual_and_charities(client) -> None:
    attention = client.get("/api/v1/news/attention-gap")
    assert attention.status_code == 200
    rows = attention.json()
    assert {row["region_id"] for row in rows} == REGION_IDS
    gaps = [row["attention_gap"] for row in rows if row["attention_gap"] is not None]
    assert gaps == sorted(gaps, reverse=True)
    assert all(row["article_count"] > 0 and row["source"] == "gdelt_doc_2" for row in rows)
    # No score for the Baltic, so no gap is claimed there.
    assert next(r for r in rows if r["region_id"] == "baltic_sea")["attention_gap"] is None

    news = client.get("/api/v1/news/great_barrier_reef")
    assert news.status_code == 200
    items = news.json()
    assert len(items) == 3, "three valid fixture headlines; the javascript: URL is dropped"
    assert all(item["source_type"] == "gdelt" and item["url"].startswith("https://") for item in items)
    assert all(item["urgency_score"] is None and item["body_summary"] is None for item in items)
    assert client.get("/api/v1/news/mekong_delta").json() == []  # GDELT error -> nothing stored

    cases = client.get("/api/v1/counterfactual/cases")
    assert cases.status_code == 200
    assert any(case["case_id"] == "gbr_2016" for case in cases.json())
    assert all(case["prevention_cost"] is None and case["source_url"] is None for case in cases.json())

    case_detail = client.get("/api/v1/counterfactual/cases/gbr_2016")
    assert case_detail.status_code == 200
    assert case_detail.json()["year_crossed"] == 2016
    assert case_detail.json()["timeline"] == []  # no sourced dates yet

    estimate = client.get("/api/v1/counterfactual/estimate/great_barrier_reef")
    assert estimate.status_code == 200
    assert estimate.json()["available"] is False
    assert estimate.json()["prevention_cost_usd"] is None
    assert estimate.json()["prevention_breakdown"] == {}

    # Only EINs ProPublica confirmed (with a matching IRS name) are listed.
    listed = client.get("/api/v1/charities").json()
    assert {c["ein"] for c in listed} == {"52-1693387", "53-0242652"}
    assert all(c["verified"] and c["overall_score"] is None for c in listed)
    assert client.get("/api/v1/charities", params={"min_score": 85}).json() == []
    assert client.get("/api/v1/charities/52-1498708").status_code == 404  # name mismatch
    assert client.get("/api/v1/charities/95-1831116").status_code == 404  # not in ProPublica

    charity = client.get("/api/v1/charities/52-1693387")
    assert charity.status_code == 200
    body = charity.json()
    assert body["eligible_for_disbursement"] is True
    assert body["name"] == "World Wildlife Fund"
    assert body["verified_name"] == "WORLD WILDLIFE FUND INC"
    assert (body["city"], body["state"], body["ruling_year"]) == ("Washington", "DC", 1961)
    assert body["latest_revenue_year"] == 2023
    assert body["verification_url"].endswith("/521693387")


def test_counterfactual_case_without_year() -> None:
    """Regression: year_crossed NULL (possible in Snowflake) used to raise TypeError -> 500."""
    from routers.counterfactual import get_case

    row_data = {
        "case_id": "c", "region_id": "arabian_sea", "event_name": "e", "year_crossed": None,
        "prevention_cost": 1.0, "recovery_cost": 2.0, "cost_multiplier": 2.0,
        "early_warning_date": None, "threshold_crossed_date": None, "data_source": None,
    }

    class FakeDB:
        def execute(self, *args, **kwargs):
            class Result:
                def fetchone(self_inner):
                    return type("Row", (), {"_mapping": row_data})()

            return Result()

    detail = get_case("c", FakeDB())
    assert detail.year_crossed is None
    assert detail.timeline == []


def test_date_objects_are_coerced_to_strings() -> None:
    """Snowflake returns date objects; response models must accept them."""
    from datetime import date

    from models.region import StressSignalPoint

    point = StressSignalPoint(date=date(2026, 1, 2))
    assert point.date == "2026-01-02"


def test_fund_ledger_endpoints(client) -> None:
    assert client.get("/api/v1/fund/transactions").status_code == 200
    transparency = client.get("/api/v1/fund/transparency")
    assert transparency.status_code == 200
    body = transparency.json()
    # No SOLANA_PROGRAM_ID in tests: no contract address is claimed.
    assert body["smart_contract_address"] is None
    assert body["ledger_mode"] == "mock"
    assert body["total_transactions"] >= 0


def test_tour_without_key_returns_503(client) -> None:
    assert client.get("/api/v1/tour/steps").status_code == 200
    assert client.get("/api/v1/tour/narration", params={"step": 0}).status_code == 503


def test_admin_data_sources_lists_ingestion_status(client) -> None:
    response = client.get("/api/v1/admin/data-sources")
    assert response.status_code == 200
    body = response.json()
    assert body["data_mode"] == "live"
    by_source = {s["source"]: s for s in body["sources"]}
    assert set(by_source) >= {"noaa_crw", "open_meteo_marine", "noaa_gml_co2", "gdelt_doc", "propublica_nonprofits"}
    for key in ("noaa_crw", "open_meteo_marine", "noaa_gml_co2", "gdelt_doc", "propublica_nonprofits"):
        s = by_source[key]
        assert s["last_success"] and s["rows"] > 0 and s["name"] and s["url"].startswith("https://")
    # The session's fixture transport answers ERDDAP with "no matching results"
    # (tests/test_ocean_data.py serves real tables): listed, with the error kept.
    for key in ("noaa_coastwatch_chl", "calcofi_bottle"):
        s = by_source[key]
        assert s["last_success"] is None and "no matching results" in s["last_error"] and s["url"].startswith("https://")
    # Partial failures stay visible next to the success.
    assert by_source["noaa_crw"]["status"] == "partial" and "west_papua" in by_source["noaa_crw"]["last_error"]
    assert by_source["noaa_gml_co2"]["status"] == "live" and by_source["noaa_gml_co2"]["last_error"] is None


def test_solana_status_without_keypair(client) -> None:
    body = client.get("/api/v1/admin/solana-status").json()
    assert body["ready"] is False
    assert body["pubkey"] is None
