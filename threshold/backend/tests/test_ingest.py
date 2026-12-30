"""Real-data ingestion: parsers on documented-format fixtures, scoring with
missing inputs, schema migration, empty-DB startup, snapshots and admin auth."""
from __future__ import annotations

import json
import os
import subprocess
import sys
import textwrap
from datetime import date
from pathlib import Path

import httpx
import pytest
from sqlalchemy import create_engine, text

from tests.conftest import FIXTURES, fixture_http_client

BACKEND = Path(__file__).resolve().parents[1]


def _fixture(name: str) -> str:
    return (FIXTURES / name).read_text()


# ── CRW ────────────────────────────────────────────────────────────────────
def test_crw_parser_reads_header_and_fill_values() -> None:
    from ingest import crw

    rows = crw.parse(_fixture("crw_vs_station.txt"), "great_barrier_reef", "northern_great_barrier_reef")
    assert len(rows) == 76
    first, last = rows[0], rows[-1]
    assert first == {
        "region_id": "great_barrier_reef", "station": "northern_great_barrier_reef", "date": "2026-09-15",
        "sst_c": 27.0, "sst_anomaly": 0.4, "hotspot": 0.0, "dhw": 0.0, "baa": 0.0,
    }
    # -999 fill values become None; other columns on that row are kept.
    assert last["sst_c"] is None and last["sst_anomaly"] is None and last["dhw"] == pytest.approx(6.0)
    assert crw.parse(_fixture("crw_vs_station.txt"), "x", "s", since=date(2026, 11, 28))[0]["date"] == "2026-11-28"


def test_crw_parser_tolerates_other_column_order_and_names() -> None:
    from ingest import crw

    content = "Date created: 2026-11-04\n" + _fixture("crw_vs_alt_columns.txt")
    rows = crw.parse(content, "great_barrier_reef", "alt")
    assert [r["date"] for r in rows] == ["2026-11-01", "2026-11-02", "2026-11-03"]
    assert rows[0]["baa"] == 3.0 and rows[0]["dhw"] == 9.1 and rows[0]["sst_anomaly"] == 1.25 and rows[0]["sst_c"] == 29.4
    assert rows[0]["hotspot"] is None  # column absent -> None, not 0
    assert rows[2]["sst_anomaly"] is None  # -9999 fill


def test_crw_parser_rejects_unusable_files() -> None:
    from ingest import crw
    from ingest.common import SourceError

    with pytest.raises(SourceError):
        crw.parse("<html>Not Found</html>", "r", "s")
    with pytest.raises(SourceError):
        crw.parse("YYYY MM DD SST_MAX\n", "r", "s")  # header only


def test_crw_combine_stations_mean_and_max() -> None:
    from ingest.crw import combine_stations

    rows = [
        {"region_id": "r", "station": "a", "date": "2026-11-01", "sst_c": 28.0, "sst_anomaly": 1.0, "hotspot": 0.5, "dhw": 4.0, "baa": 1.0},
        {"region_id": "r", "station": "b", "date": "2026-11-01", "sst_c": 29.0, "sst_anomaly": None, "hotspot": 1.5, "dhw": 6.0, "baa": 3.0},
    ]
    (merged,) = combine_stations(rows)
    assert merged["sst_c"] == 28.5 and merged["sst_anomaly"] == 1.0 and merged["dhw"] == 5.0
    assert merged["baa"] == 3.0 and merged["stations"] == "a+b"


# ── CO2 / Open-Meteo / GDELT / ProPublica ──────────────────────────────────
def test_co2_parser_skips_comments_gaps_and_fill() -> None:
    from ingest import co2

    rows = co2.parse("year,month,day,decimal,value\n" + _fixture("co2_daily_mlo.csv"))
    assert rows[0] == {"date": "2026-09-15", "ppm": 423.5}
    assert "2026-09-22" not in {r["date"] for r in rows}  # gap in the file stays a gap
    assert all(r["ppm"] > 0 for r in rows)  # -999.99 dropped
    assert len(rows) == 75 - 7  # 7 gap days in the fixture


def test_open_meteo_parser_daily_means_past_only() -> None:
    from ingest import open_meteo
    from ingest.common import SourceError

    payload = json.loads(_fixture("open_meteo_marine.json"))
    rows = open_meteo.parse(payload, "great_barrier_reef", today=date(2026, 11, 29))
    assert [r["date"] for r in rows] == ["2026-11-26", "2026-11-27", "2026-11-28"]  # today excluded
    assert rows[0]["sst_c"] == pytest.approx(26.115, abs=1e-3)
    assert rows[1]["sst_c"] == pytest.approx(26.1 + sum(h * 0.01 for h in range(6, 24)) / 18, abs=1e-3)
    daily = {"daily": {"time": ["2026-11-01"], "sea_surface_temperature_mean": [25.5]}}
    assert open_meteo.parse(daily, "r", today=date(2026, 12, 1)) == [{"region_id": "r", "date": "2026-11-01", "sst_c": 25.5}]
    with pytest.raises(SourceError):
        open_meteo.parse({"error": True, "reason": "bad coordinates"}, "r")
    params = open_meteo.request_params(1.0, 2.0)
    assert params["hourly"] == "sea_surface_temperature" and params["past_days"] == 92


def test_gdelt_timeline_and_artlist_parsers() -> None:
    from ingest import gdelt

    vol = gdelt.parse_timeline(json.loads(_fixture("gdelt_timelinevolraw.json")), "great_barrier_reef", "timelinevolraw")
    assert vol[0] == {"region_id": "great_barrier_reef", "date": "2026-09-15", "article_count": 20.0, "total_articles": 90000.0}
    tone = gdelt.parse_timeline(json.loads(_fixture("gdelt_timelinetone.json")), "great_barrier_reef", "timelinetone")
    assert tone[0]["avg_tone"] == -2.5
    # 15-minute points are summed (counts) or averaged (tone) per day.
    fine = {"timeline": [{"data": [
        {"date": "20261101T000000Z", "value": 3, "norm": 100}, {"date": "20261101T001500Z", "value": 2, "norm": 50}]}]}
    assert gdelt.parse_timeline(fine, "r", "timelinevolraw")[0]["article_count"] == 5.0
    fine_tone = {"timeline": [{"data": [{"date": "20261101T000000Z", "value": -1}, {"date": "20261101T001500Z", "value": -3}]}]}
    assert gdelt.parse_timeline(fine_tone, "r", "timelinetone")[0]["avg_tone"] == -2.0
    assert gdelt.parse_timeline({}, "r", "timelinetone") == []
    merged = gdelt.merge_daily(vol, tone)
    assert merged[0]["article_count"] == 20.0 and merged[0]["avg_tone"] == -2.5

    arts = gdelt.parse_artlist(json.loads(_fixture("gdelt_artlist.json")), "great_barrier_reef")
    assert len(arts) == 3 and all(a["url"].startswith("https://") for a in arts)
    assert arts[0]["date"] == "2026-11-27" and arts[0]["domain"] == "news.example.org"
    assert gdelt.request_params('"Baltic Sea"', "artlist")["query"].endswith("sourcelang:english")


def test_gdelt_fetch_rejects_plain_text_answers() -> None:
    from ingest import gdelt
    from ingest.common import SourceError

    transport = httpx.MockTransport(lambda req: httpx.Response(200, text=_fixture("gdelt_error.txt")))
    with httpx.Client(transport=transport) as client, pytest.raises(SourceError):
        gdelt.fetch(client, '"x"', "timelinetone")


def test_propublica_parse_and_name_match() -> None:
    from ingest import propublica
    from ingest.common import SourceError

    orgs = json.loads(_fixture("propublica_orgs.json"))
    wwf = propublica.parse(orgs["521693387"], "52-1693387")
    assert wwf == {
        "ein": "52-1693387", "verified_name": "WORLD WILDLIFE FUND INC", "city": "Washington", "state": "DC",
        "ruling_year": 1961, "latest_revenue": 100000000.0, "latest_revenue_year": 2023, "subsection_code": 3,
    }
    assert propublica.parse(orgs["530242652"], "53-0242652")["ruling_year"] == 1954  # "YYYYMM" form
    with pytest.raises(SourceError):
        propublica.parse(orgs["521693387"], "53-0242652")  # payload for another EIN
    assert propublica.names_match("World Wildlife Fund", "WORLD WILDLIFE FUND INC")
    assert propublica.names_match("The Nature Conservancy", "NATURE CONSERVANCY")
    assert not propublica.names_match("Conservation International Foundation", "SOME OTHER ORGANIZATION NAME")
    assert propublica.org_url("52-1693387").endswith("/organizations/521693387.json")
    with pytest.raises(ValueError):
        propublica.ein_digits("12-345")

    transport = httpx.MockTransport(lambda req: httpx.Response(404, json={}))
    with httpx.Client(transport=transport) as client:
        assert propublica.fetch(client, "11-1111111") is None


def test_client_uses_generic_user_agent_and_timeout() -> None:
    from ingest.common import make_client

    with make_client() as client:
        assert client.headers["User-Agent"] == "threshold-ingest/1.0"
        assert client.timeout.read == 20.0


# ── scoring with missing inputs ────────────────────────────────────────────
def test_score_with_no_inputs_is_none() -> None:
    from score_pipeline import score_from_features

    res = score_from_features(threat="thermal")
    assert res.score is None and res.coverage == 0.0 and res.components == {}


def test_score_needs_a_regional_component() -> None:
    from score_pipeline import score_from_features

    res = score_from_features(co2_ppm=425.0, conflict_index=0.5, threat="acidification")
    assert res.score is None
    assert res.coverage == pytest.approx(0.38 + 0.06)


def test_score_renormalises_over_available_components() -> None:
    from score_pipeline import THREAT_WEIGHTS, score_from_features

    only_sst = score_from_features(sst_anomaly=1.5, threat="thermal")
    assert only_sst.score == 5.0  # 1.5/3 = 0.5 of the single available component
    assert only_sst.coverage == pytest.approx(THREAT_WEIGHTS["thermal"]["sst"])

    w = THREAT_WEIGHTS["thermal"]
    res = score_from_features(sst_anomaly=1.5, dhw=8.0, alert=2.0, co2_ppm=420.0, threat="thermal")
    expected = (0.5 * w["sst"] + 0.5 * w["dhw"] + 0.5 * w["alert"] + 0.5 * w["co2"]) / (w["sst"] + w["dhw"] + w["alert"] + w["co2"]) * 10
    assert res.score == pytest.approx(expected, abs=1e-3)
    assert res.coverage == pytest.approx(w["sst"] + w["dhw"] + w["alert"] + w["co2"])

    full = score_from_features(1.5, 2.0, 8.0, 2.0, 420.0, 0.5, 0.5, 0.33, "thermal")
    assert full.coverage == 1.0 and full.score is not None


def test_nutrient_uses_either_input_and_tone_proxy_mapping() -> None:
    from score_pipeline import component_scores, tone_to_conflict_index

    assert "nutrient" not in component_scores()
    assert component_scores(chlor_anomaly=1.0)["nutrient"] == pytest.approx(1 / 3)
    assert component_scores(nitrate_anomaly=-2.5)["nutrient"] == pytest.approx(1.0 / 3.0)
    assert component_scores(chlor_anomaly=1.0, nitrate_anomaly=2.5)["nutrient"] == pytest.approx(2 / 3)
    assert tone_to_conflict_index(None) is None
    assert tone_to_conflict_index(0.0) == pytest.approx(0.3333, abs=1e-4)
    assert tone_to_conflict_index(-10.0) == 1.0 and tone_to_conflict_index(8.0) == 0.0


# ── stored rows from the session's fixture ingestion ───────────────────────
def test_ingestion_stored_real_rows_without_filling(client) -> None:
    from database import engine

    with engine.connect() as conn:
        gbr = conn.execute(text(
            "SELECT date, sst_c, co2_regional_ppm, conflict_index, o2_current, nitrate_anomaly, source "
            "FROM region_features WHERE region_id = 'great_barrier_reef' ORDER BY date"
        )).fetchall()
        assert len(gbr) == 76
        assert all(r.o2_current is None and r.nitrate_anomaly is None for r in gbr)
        by_date = {r.date: r for r in gbr}
        assert by_date["2026-09-22"].co2_regional_ppm is None  # no Mauna Loa value that day: not carried forward
        assert by_date["2026-09-15"].co2_regional_ppm == 423.5
        assert by_date["2026-09-15"].conflict_index == pytest.approx((5 + 2.5) / 15, abs=1e-4)
        # Open-Meteo never overwrites a CRW value on the same day.
        assert by_date["2026-11-26"].source.startswith("noaa_crw:") and by_date["2026-11-26"].sst_c != 26.115
        baltic = conn.execute(text(
            "SELECT sst_c, sst_anomaly, threshold_proximity_score, source FROM region_features WHERE region_id = 'baltic_sea'"
        )).fetchall()
        assert len(baltic) == 4 and all(r.source == "open_meteo_marine" and r.sst_anomaly is None for r in baltic)
        assert all(r.threshold_proximity_score is None for r in baltic)
        assert conn.execute(text("SELECT COUNT(*) FROM co2_daily")).scalar() == 68
        assert conn.execute(text("SELECT COUNT(*) FROM news_reports WHERE source_type = 'gdelt'")).scalar() == 21


def test_record_source_failure_keeps_last_success(tmp_path) -> None:
    from database import init_db
    from ingest.common import record_source

    eng = create_engine(f"sqlite:///{tmp_path / 'ds.db'}")
    init_db(eng)
    record_source(eng, "x", rows=5, url="https://example.org", at="2026-12-01T00:00:00+00:00")
    record_source(eng, "x", error="HTTP 503", at="2026-12-02T00:00:00+00:00")
    with eng.connect() as conn:
        row = conn.execute(text("SELECT * FROM data_sources WHERE source = 'x'")).fetchone()._mapping
    assert row["last_success"] == "2026-12-01T00:00:00+00:00" and row["last_error"] == "HTTP 503"
    assert row["rows"] == 5 and row["last_attempt"] == "2026-12-02T00:00:00+00:00"
    eng.dispose()


def test_data_mode_goes_stale(client) -> None:
    from database import SessionLocal, compute_data_mode, engine, get_last_data_refresh, set_app_meta

    with SessionLocal() as db:
        original = get_last_data_refresh(db)
    try:
        set_app_meta(engine, "last_data_refresh", "2020-01-01T00:00:00+00:00")
        with SessionLocal() as db:
            assert compute_data_mode(db) == "stale"
        assert client.get("/health").json()["data_mode"] == "stale"
    finally:
        set_app_meta(engine, "last_data_refresh", original)


# ── migration ──────────────────────────────────────────────────────────────
OLD_SCHEMA = [
    """CREATE TABLE regions (id TEXT PRIMARY KEY, name TEXT NOT NULL, lat REAL NOT NULL, lon REAL NOT NULL,
        current_score REAL NOT NULL, days_to_threshold INTEGER NOT NULL, funding_gap REAL NOT NULL,
        primary_threat TEXT NOT NULL, alert_level TEXT NOT NULL, population_affected INTEGER NOT NULL)""",
    """CREATE TABLE region_features (region_id TEXT NOT NULL, date TEXT NOT NULL, sst_anomaly REAL NOT NULL,
        o2_current REAL NOT NULL, chlorophyll_anomaly REAL NOT NULL, co2_regional_ppm REAL NOT NULL,
        nitrate_anomaly REAL NOT NULL, threshold_proximity_score REAL NOT NULL,
        PRIMARY KEY (region_id, date), FOREIGN KEY(region_id) REFERENCES regions(id))""",
    "ALTER TABLE region_features ADD COLUMN dhw_current REAL NOT NULL DEFAULT 0",
    """CREATE TABLE counterfactual_cases (case_id TEXT PRIMARY KEY, region_id TEXT NOT NULL, event_name TEXT NOT NULL,
        year_crossed INTEGER NOT NULL, prevention_cost REAL NOT NULL, recovery_cost REAL NOT NULL, cost_multiplier REAL NOT NULL)""",
    "INSERT INTO regions VALUES ('baltic_sea', 'Baltic Sea', 58.6, 19.3, 5.1, 150, 1000.0, 'hypoxia', 'high', 10)",
    "INSERT INTO region_features VALUES ('baltic_sea', '2026-01-01', 1.0, 3.0, 0.5, 420.0, 0.2, 4.4, 1.5)",
    "INSERT INTO region_features VALUES ('baltic_sea', '2026-01-02', 1.1, 3.1, 0.6, 421.0, 0.3, 4.5, 1.6)",
    "INSERT INTO counterfactual_cases VALUES ('c1', 'baltic_sea', 'e', 2018, 1.0, 2.0, 2.0)",
]


def test_migration_rebuilds_not_null_tables_and_keeps_rows(tmp_path) -> None:
    from database import NULLABLE_COLUMNS, init_db

    eng = create_engine(f"sqlite:///{tmp_path / 'old.db'}")
    with eng.begin() as conn:
        for stmt in OLD_SCHEMA:
            conn.execute(text(stmt))
    init_db(eng)
    init_db(eng)  # second run is a no-op
    with eng.connect() as conn:
        for table, cols in NULLABLE_COLUMNS.items():
            info = {r[1]: r for r in conn.execute(text(f"PRAGMA table_info({table})")).fetchall()}
            for col in cols:
                if col in info:
                    assert info[col][3] == 0, f"{table}.{col} still NOT NULL"
        rows = conn.execute(text("SELECT date, sst_anomaly, dhw_current FROM region_features ORDER BY date")).fetchall()
        assert [tuple(r) for r in rows] == [("2026-01-01", 1.0, 1.5), ("2026-01-02", 1.1, 1.6)]
        assert conn.execute(text("SELECT current_score, population_affected FROM regions")).fetchone() == (5.1, 10)
        assert conn.execute(text("SELECT prevention_cost FROM counterfactual_cases")).scalar() == 1.0
        # Keys and foreign keys survive the rebuild.
        pk = [r[1] for r in conn.execute(text("PRAGMA table_info(region_features)")).fetchall() if r[5]]
        assert pk == ["region_id", "date"]
        fks = conn.execute(text("PRAGMA foreign_key_list(region_features)")).fetchall()
        assert fks and fks[0][2] == "regions"
        assert not conn.execute(text("SELECT name FROM sqlite_master WHERE name LIKE '%__rebuild'")).fetchall()
    with eng.begin() as conn:
        conn.execute(text("INSERT INTO region_features (region_id, date) VALUES ('baltic_sea', '2026-01-03')"))
        conn.execute(text("UPDATE regions SET current_score = NULL, population_affected = NULL"))
        conn.execute(text("UPDATE counterfactual_cases SET prevention_cost = NULL"))
    eng.dispose()


def test_purge_removes_legacy_demo_seed(tmp_path) -> None:
    from database import init_db, set_app_meta
    from seed import purge_demo_seed, seed

    eng = create_engine(f"sqlite:///{tmp_path / 'legacy.db'}")
    init_db(eng)
    seed(eng)
    with eng.begin() as conn:
        conn.execute(text("INSERT INTO region_features (region_id, date, sst_anomaly, threshold_proximity_score) VALUES ('baltic_sea', '2026-01-01', 1.0, 4.0)"))
        conn.execute(text("INSERT INTO news_reports (id, region_id, title, source_type, source_org, date, url) VALUES ('seed_baltic_sea_0', 'baltic_sea', 't', 'threshold_signal', 'o', '2026-01-01', 'https://x')"))
        conn.execute(text("UPDATE funding_rounds SET raised_amount = 12345"))
        conn.execute(text("UPDATE charity_registry SET overall_score = 92"))
    set_app_meta(eng, "data_mode", "demo_seed")
    assert purge_demo_seed(eng) is True
    assert purge_demo_seed(eng) is False
    with eng.connect() as conn:
        assert conn.execute(text("SELECT COUNT(*) FROM region_features")).scalar() == 0
        assert conn.execute(text("SELECT COUNT(*) FROM news_reports")).scalar() == 0
        assert conn.execute(text("SELECT SUM(raised_amount) FROM funding_rounds")).scalar() == 0
        assert conn.execute(text("SELECT COUNT(*) FROM charity_registry WHERE overall_score IS NOT NULL")).scalar() == 0
    eng.dispose()


# ── snapshot ───────────────────────────────────────────────────────────────
def test_snapshot_round_trip(tmp_path) -> None:
    from database import init_db
    from ingest.runner import collect
    from ingest.snapshot import load_snapshot, write_snapshot
    from seed import seed

    with fixture_http_client() as http:
        data = collect(client=http, sleep=lambda _s: None)
    manifest = write_snapshot(data, tmp_path / "snap")
    assert manifest["fetched_at"] == data.fetched_at
    assert manifest["sources"]["noaa_crw"]["files"]["noaa_crw.csv"] == len(data.crw)
    assert manifest["sources"]["noaa_gml_co2"]["urls"][0].startswith("https://gml.noaa.gov/")
    assert "west_papua" in " ".join(manifest["errors"]["noaa_crw"])

    eng = create_engine(f"sqlite:///{tmp_path / 'snap.db'}")
    init_db(eng)
    seed(eng)
    result = load_snapshot(eng, tmp_path / "snap")
    assert result["score_update"]["regions_scored"] == 6
    with eng.connect() as conn:
        assert conn.execute(text("SELECT COUNT(*) FROM region_features WHERE region_id = 'great_barrier_reef'")).scalar() == 76
        assert conn.execute(text("SELECT COUNT(*) FROM charity_registry WHERE verified = 1")).scalar() == 2
        sources = {r[0] for r in conn.execute(text("SELECT source FROM data_sources")).fetchall()}
        assert "snapshot:noaa_crw" in sources and "noaa_crw" not in sources
        assert conn.execute(text("SELECT value FROM app_meta WHERE key = 'last_data_refresh'")).scalar() == data.fetched_at
    eng.dispose()
    assert load_snapshot(eng, tmp_path / "missing") is None


# ── startup in a fresh process ─────────────────────────────────────────────
_STARTUP_SCRIPT = textwrap.dedent(
    """
    import json, sys
    from fastapi.testclient import TestClient
    from main import app

    paths = [
        "/health", "/api/v1/regions", "/api/v1/triage", "/api/v1/funding/gap", "/api/v1/funding/rounds",
        "/api/v1/funding/impact", "/api/v1/news/attention-gap", "/api/v1/counterfactual/cases",
        "/api/v1/charities", "/api/v1/admin/data-sources", "/api/v1/regions/bio-overlay",
    ]
    for rid in ["great_barrier_reef", "baltic_sea"]:
        paths += [f"/api/v1/regions/{rid}", f"/api/v1/regions/{rid}/score", f"/api/v1/regions/{rid}/trajectory",
                  f"/api/v1/regions/{rid}/stress-signals", f"/api/v1/news/{rid}",
                  f"/api/v1/counterfactual/estimate/{rid}"]
    out = {}
    with TestClient(app) as c:
        for p in paths:
            r = c.get(p)
            out[p] = {"status": r.status_code, "body": r.json()}
    print(json.dumps(out))
    """
)


def _run_fresh_app(tmp_path: Path, snapshot_dir: Path) -> dict:
    env = {k: v for k, v in os.environ.items() if not k.startswith(("STRIPE_", "SOLANA_", "GEMINI", "SNOWFLAKE_"))}
    env.update(
        DATABASE_URL=f"sqlite:///{tmp_path / 'fresh.db'}",
        SNAPSHOT_DIR=str(snapshot_dir),
        INGEST_ON_STARTUP="false",
        ADMIN_TOKEN="",
        PYTHONPATH=str(BACKEND),
    )
    proc = subprocess.run(
        [sys.executable, "-c", _STARTUP_SCRIPT], cwd=BACKEND, env=env, capture_output=True, text=True, timeout=120
    )
    assert proc.returncode == 0, proc.stderr[-2000:]
    return json.loads(proc.stdout.strip().splitlines()[-1])


def test_startup_with_empty_db_returns_empty_but_valid(tmp_path) -> None:
    out = _run_fresh_app(tmp_path, tmp_path / "no-snapshot")
    assert all(v["status"] == 200 for v in out.values()), {k: v["status"] for k, v in out.items()}
    assert out["/health"]["body"]["data_mode"] == "empty"
    regions = out["/api/v1/regions"]["body"]
    assert len(regions) == 8
    assert all(r["threshold_proximity_score"] is None and r["alert_level"] == "no_data" for r in regions)
    assert all(r["data_coverage"] is None and r["population_affected"] is None for r in regions)
    assert out["/api/v1/regions/great_barrier_reef/stress-signals"]["body"] == []
    assert out["/api/v1/regions/great_barrier_reef/trajectory"]["body"]["trajectory"] == []
    assert out["/api/v1/regions/great_barrier_reef/score"]["body"]["threshold_proximity_score"] is None
    assert out["/api/v1/charities"]["body"] == []
    assert out["/api/v1/news/attention-gap"]["body"] == []
    assert all(r["raised_amount"] == 0 for r in out["/api/v1/funding/rounds"]["body"])
    assert {s["status"] for s in out["/api/v1/admin/data-sources"]["body"]["sources"]} == {"never_run"}


def test_startup_loads_snapshot_into_empty_db(tmp_path) -> None:
    from ingest.runner import collect
    from ingest.snapshot import write_snapshot

    with fixture_http_client() as http:
        write_snapshot(collect(client=http, sleep=lambda _s: None), tmp_path / "snap")
    out = _run_fresh_app(tmp_path, tmp_path / "snap")
    assert all(v["status"] == 200 for v in out.values())
    assert out["/health"]["body"]["data_mode"] == "live"  # snapshot fetched seconds ago
    gbr = out["/api/v1/regions/great_barrier_reef"]["body"]
    assert gbr["threshold_proximity_score"] is not None and gbr["data_source"].startswith("noaa_crw:")
    statuses = {s["source"]: s["status"] for s in out["/api/v1/admin/data-sources"]["body"]["sources"]}
    assert statuses["snapshot:noaa_crw"] == "snapshot" and statuses["noaa_crw"] == "never_run"


# ── admin ingest ───────────────────────────────────────────────────────────
def test_admin_ingest_requires_token(client) -> None:
    assert client.post("/api/v1/admin/ingest").status_code == 403
    assert client.post("/api/v1/admin/ingest", headers={"X-Admin-Token": "nope"}).status_code == 403


def test_admin_ingest_sync_runs_with_mocked_http(client, admin_token, monkeypatch) -> None:
    import ingest.runner as runner

    monkeypatch.setattr(runner, "make_client", fixture_http_client)
    monkeypatch.setattr(runner.time, "sleep", lambda _s: None)
    resp = client.post("/api/v1/admin/ingest?sync=true", headers={"X-Admin-Token": admin_token})
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["status"] == "partial"  # west_papua 404 and the Mekong GDELT error
    assert body["result"]["sources"]["noaa_crw"]["rows"] > 0
    assert body["result"]["sources"]["propublica_nonprofits"]["rows"] == 2
    assert "Conservation International" in body["result"]["sources"]["propublica_nonprofits"]["error"]


def test_admin_ingest_conflict_while_running(client, admin_token) -> None:
    import ingest.runner as runner

    assert runner._lock.acquire(blocking=False)
    try:
        headers = {"X-Admin-Token": admin_token}
        assert client.post("/api/v1/admin/ingest", headers=headers).status_code == 409
        assert client.post("/api/v1/admin/ingest?sync=true", headers=headers).status_code == 409
        assert client.get("/api/v1/admin/data-sources").json()["ingest_running"] is True
    finally:
        runner._lock.release()


def test_check_sources_script_reports_failures(monkeypatch, capsys) -> None:
    sys.path.insert(0, str(BACKEND.parent / "scripts"))
    try:
        import check_sources
    finally:
        sys.path.pop(0)

    monkeypatch.setattr(check_sources, "make_client", fixture_http_client)
    code = check_sources.main(["--sources", "noaa_gml_co2,open_meteo_marine,propublica_nonprofits"])
    out = capsys.readouterr().out
    assert code == 0, out
    assert "noaa_gml_co2" in out and "rows" in out
    code = check_sources.main(["--sources", "noaa_crw"])
    assert code == 1  # west_papua 404s in the fixture transport


def test_startup_ingest_runs_in_background_only_when_enabled(monkeypatch) -> None:
    """INGEST_ON_STARTUP starts a daemon thread (never blocks startup); off by default."""
    import asyncio

    import main
    from config import settings

    calls = []
    monkeypatch.setattr(main, "_background_ingest", lambda: calls.append("ran"))
    monkeypatch.setattr(main, "compute_data_mode", lambda db: "stale")

    async def start_once():
        async with main.lifespan(main.app):
            return main.app.state.ingest_thread

    monkeypatch.setattr(settings, "ingest_on_startup", False)
    assert asyncio.run(start_once()) is None and calls == []

    monkeypatch.setattr(settings, "ingest_on_startup", True)
    thread = asyncio.run(start_once())
    thread.join(timeout=5)
    assert thread.daemon and calls == ["ran"]

    monkeypatch.setattr(main, "compute_data_mode", lambda db: "live")
    calls.clear()
    assert asyncio.run(start_once()) is None and calls == []
