"""Backtest: crossings and lead times, missing-data paths, the history ingest
(region_history, kept apart from region_features) and the /backtest endpoints.

Station files here are built in the test (synthetic values in CRW's
documented virtual-station layout); nothing touches the network."""
from __future__ import annotations

import json
from datetime import date, timedelta

import httpx
import pytest
from sqlalchemy import create_engine, text

HEADER = "YYYY MM DD SST_MIN SST_MAX SST@90th_HS SSTA@90th_HS 90th_HS>0 DHW_from_90th_HS>1 BAA_7day_max"
ONSET = date(2016, 3, 1)


def _inputs(day: date) -> tuple[float, float, int]:
    """(SSTA, DHW, BAA) step pattern for the Great Barrier Reef (thermal weights):
    score 0 until Dec 1 2015, 4.41 from Dec 1, 6.47 from Jan 10 2016, 10 from Feb 1."""
    ssta = 3.0 if day >= date(2015, 12, 1) else 0.0
    baa = 4 if day >= date(2016, 1, 10) else 0
    dhw = 16.0 if day >= date(2016, 2, 1) else 0.0
    return ssta, dhw, baa


def station_text(start: date, end: date, skip: set[date] = frozenset()) -> str:
    lines = ["Name:", "Synthetic test station (not real data)", "", HEADER]
    day = start
    while day <= end:
        if day not in skip:
            ssta, dhw, baa = _inputs(day)
            lines.append(
                f"{day:%Y %m %d} 26.0000 28.0000 27.5000 {ssta:.4f} 0.0000 {dhw:.4f} {baa}"
            )
        day += timedelta(days=1)
    return "\n".join(lines) + "\n"


def _series(start: date, end: date, score_of, skip=()) -> list[dict]:
    out, day = [], start
    while day <= end:
        if day not in skip:
            s = score_of(day)
            out.append({"date": day.isoformat(), "score": s, "dhw": None if s is None else s * 2, "coverage": 0.68,
                        "source": "noaa_crw:test"})
        day += timedelta(days=1)
    return out


EVENT = {
    "case_id": "t_2016", "region_id": "great_barrier_reef", "event_name": "Test event",
    "onset_date": ONSET.isoformat(), "event_end_date": "2016-03-31", "source": "Test agency",
    "source_url": None,
}


# ── pure computation ────────────────────────────────────────────────────────
def test_crossings_and_lead_times_on_a_ramp() -> None:
    from services.backtest import compute_case

    start = ONSET - timedelta(days=180)
    # +0.05 per day from 0 at window start: 5.0 on day 100, 7.0 on day 140.
    rows = _series(start, date(2016, 3, 31), lambda d: round(min(10.0, (d - start).days * 0.05), 3))
    case = compute_case(EVENT, rows, 180, 5.0, 7.0, include_series=True)
    assert case["status"] == "ok" and case["message"] is None
    assert case["window_start"] == start.isoformat()
    assert case["watch"] == {"threshold": 5.0, "crossed": True, "first_crossed": (start + timedelta(days=100)).isoformat(),
                             "lead_days": 80, "above_at_window_start": False}
    assert case["critical"]["first_crossed"] == (start + timedelta(days=140)).isoformat()
    assert case["critical"]["lead_days"] == 40
    assert case["peak_score"] == 10.0 and case["peak_score_date"] == (start + timedelta(days=200)).isoformat()
    assert case["peak_dhw"] == 20.0 and case["peak_dhw_date"] == case["peak_score_date"]  # first day at the max
    assert case["score_at_onset"] == 9.0
    assert case["days_before_onset"] == 181 and case["days_scored_before_onset"] == 181
    assert case["days_expected"] == len(case["series"]) == 211
    assert case["series"][0].keys() == {"date", "score", "dhw", "baa", "sst_anomaly", "coverage"}


def test_rise_after_onset_is_not_a_warning_and_window_start_flag() -> None:
    from services.backtest import compute_case

    start = ONSET - timedelta(days=180)
    late = compute_case(EVENT, _series(start, date(2016, 3, 31), lambda d: 9.0 if d > ONSET else 2.0), 180, 5.0, 7.0)
    assert late["watch"]["crossed"] is False and late["watch"]["lead_days"] is None
    assert late["critical"]["first_crossed"] is None
    assert late["peak_score"] == 9.0  # the event window still shows the peak

    always = compute_case(EVENT, _series(start, date(2016, 3, 31), lambda d: 6.0), 180, 5.0, 7.0)
    assert always["watch"]["lead_days"] == 180 and always["watch"]["above_at_window_start"] is True
    assert always["critical"]["crossed"] is False

    on_onset = compute_case(EVENT, _series(start, date(2016, 3, 31), lambda d: 8.0 if d >= ONSET else 1.0), 180, 5.0, 7.0)
    assert on_onset["critical"]["lead_days"] == 0


def test_missing_data_paths() -> None:
    from services.backtest import RUN_INGEST_HINT, compute_case

    start = ONSET - timedelta(days=180)
    none = compute_case(EVENT, [], 180, 5.0, 7.0, history_available=False)
    assert none["status"] == "no_history" and none["message"] == RUN_INGEST_HINT
    assert none["peak_dhw"] is None and none["watch"]["lead_days"] is None and none["days_with_data"] == 0

    elsewhere = compute_case(EVENT, _series(date(2020, 1, 1), date(2020, 1, 31), lambda d: 9.0), 180, 5.0, 7.0)
    assert elsewhere["status"] == "no_history" and "no days in this window" in elsewhere["message"]

    unscored = compute_case(EVENT, _series(start, date(2016, 3, 31), lambda d: None), 180, 5.0, 7.0)
    assert unscored["status"] == "no_scores" and unscored["watch"]["crossed"] is False

    gaps = {start + timedelta(days=i) for i in range(0, 180, 2)}  # every other day missing
    partial = compute_case(EVENT, _series(start, date(2016, 3, 31), lambda d: 6.0, skip=gaps), 180, 5.0, 7.0)
    assert partial["status"] == "partial" and "91 of 181" in partial["message"]
    assert partial["watch"]["first_crossed"] == (start + timedelta(days=1)).isoformat()


def test_reference_events_are_dated_sourced_and_have_no_invented_urls() -> None:
    from ingest.config import CRW_STATIONS
    from services.backtest import load_reference

    ref = load_reference()
    assert ref["window_days"] == 180 and ref["watch_score"] == 5.0 and ref["critical_score"] == 7.0
    ids = [e["case_id"] for e in ref["events"]]
    assert len(ids) == len(set(ids)) and {"gbr_2016", "cor_2010"} <= set(ids)
    for e in ref["events"]:
        assert CRW_STATIONS[e["region_id"]], f"{e['case_id']}: region has no CRW station"
        assert e["source"] and e["source_url"] is None
        assert date.fromisoformat(e["onset_date"]) <= date.fromisoformat(e["event_end_date"])


# ── history ingest ──────────────────────────────────────────────────────────
def _station_client(content: str) -> httpx.Client:
    def handler(request):
        assert request.url.host == "coralreefwatch.noaa.gov", request.url
        return httpx.Response(200, text=content)

    return httpx.Client(transport=httpx.MockTransport(handler))


def test_history_ingest_keeps_full_file_in_region_history_only(tmp_path, monkeypatch) -> None:
    import ingest.runner as runner
    from config import settings
    from database import init_db
    from ingest.history import score_row
    from score_pipeline import score_from_features

    eng = create_engine(f"sqlite:///{tmp_path / 'h.db'}")
    init_db(eng)
    monkeypatch.setattr(runner, "crw_stations", lambda: {"great_barrier_reef": ["gbr_test"]})
    monkeypatch.setattr(settings, "ingest_history_days", 30)  # live table: last 30 days only
    content = station_text(date(2015, 8, 1), date(2016, 4, 30))

    with _station_client(content) as http:
        plain = runner.collect(client=http, sources=["noaa_crw"])
    assert plain.crw == [] and plain.crw_history == []  # backtest off: nothing old is kept

    with _station_client(content) as http:
        data = runner.collect(client=http, sources=["noaa_crw"], backtest=True)
    summary = runner.store_all(eng, data)
    assert summary["noaa_crw_history"]["rows"] == 274
    with eng.connect() as conn:
        assert conn.execute(text("SELECT COUNT(*) FROM region_features")).scalar() == 0
        rows = {r.date: r for r in conn.execute(text("SELECT * FROM region_history")).fetchall()}
        meta = conn.execute(text("SELECT value FROM app_meta WHERE key = 'backtest_history_at'")).scalar()
        src = conn.execute(text("SELECT rows FROM data_sources WHERE source = 'noaa_crw_history'")).scalar()
    assert meta == data.fetched_at and src == 274
    jan = rows["2016-01-15"]
    expected = score_from_features(sst_anomaly=3.0, dhw=0.0, alert=4.0, threat="thermal")
    assert jan.threshold_proximity_score == expected.score == 6.471 and jan.data_coverage == expected.coverage == 0.68
    assert jan.o2_current is None and jan.co2_regional_ppm is None and jan.conflict_index is None
    assert jan.source == "noaa_crw:gbr_test"
    assert score_row("great_barrier_reef", {"sst_anomaly": None, "dhw": None, "baa": None}) == (None, 0.0)

    # A second run updates in place (no duplicate rows).
    with _station_client(content) as http:
        runner.store_all(eng, runner.collect(client=http, sources=["noaa_crw"], backtest=True))
    with eng.connect() as conn:
        assert conn.execute(text("SELECT COUNT(*) FROM region_history")).scalar() == 274


def test_run_ingestion_reads_the_env_default(tmp_path, monkeypatch) -> None:
    import ingest.runner as runner
    from config import settings
    from database import init_db

    engine = create_engine(f"sqlite:///{tmp_path / 'e.db'}")
    init_db(engine)

    seen = {}

    def fake_collect(**kwargs):
        seen["backtest"] = kwargs["backtest"]
        raise RuntimeError("stop here")

    monkeypatch.setattr(runner, "collect", fake_collect)
    for env, arg, expected in ((False, None, False), (True, None, True), (False, True, True)):
        monkeypatch.setattr(settings, "ingest_backtest_history", env)
        with pytest.raises(RuntimeError):
            runner.run_ingestion(engine, backtest=arg)
        assert seen["backtest"] is expected


# ── endpoints ───────────────────────────────────────────────────────────────
@pytest.fixture
def clean_history():
    from database import engine

    def wipe():
        with engine.begin() as conn:
            conn.execute(text("DROP TABLE IF EXISTS region_history"))
            conn.execute(text("DELETE FROM app_meta WHERE key = 'backtest_history_at'"))
            conn.execute(text("DELETE FROM data_sources WHERE source = 'noaa_crw_history'"))

    wipe()
    yield engine
    wipe()


def test_endpoints_before_history_is_ingested(client, clean_history) -> None:
    body = client.get("/api/v1/backtest/cases").json()
    assert body["history_available"] is False and body["history_rows"] == 0
    assert "backtest=true" in body["message"]
    assert body["cases"] and all(c["status"] == "no_history" for c in body["cases"])
    assert all(c["watch"]["lead_days"] is None and c["peak_dhw"] is None for c in body["cases"])
    assert {n["case_id"] for n in body["not_backtested"]} >= {"gom_2017", "bal_2018"}
    detail = client.get("/api/v1/backtest/cases/gbr_2016").json()
    assert detail["series"] == [] and detail["status"] == "no_history" and detail["history_available"] is False
    assert client.get("/api/v1/backtest/cases/nope").status_code == 404


def test_endpoints_with_history(client, clean_history) -> None:
    from ingest import crw
    from ingest.history import write_history

    content = station_text(date(2015, 8, 1), date(2016, 4, 30), skip={date(2016, 2, 20)})
    rows = crw.parse(content, "great_barrier_reef", "gbr_test")
    assert write_history(clean_history, rows, "2026-12-30T00:00:00Z") == 273
    with clean_history.begin() as conn:
        conn.execute(text("INSERT INTO app_meta (key, value) VALUES ('backtest_history_at', '2026-12-30T00:00:00Z')"))

    body = client.get("/api/v1/backtest/cases").json()
    assert body["history_available"] is True and body["history_rows"] == 273
    assert body["history_fetched_at"] == "2026-12-30T00:00:00Z" and body["message"] is None
    cases = {c["case_id"]: c for c in body["cases"]}
    gbr = cases["gbr_2016"]
    assert gbr["status"] == "ok" and gbr["region_name"] == "Great Barrier Reef"
    assert gbr["watch"]["first_crossed"] == "2016-01-10" and gbr["watch"]["lead_days"] == 51
    assert gbr["critical"]["first_crossed"] == "2016-02-01" and gbr["critical"]["lead_days"] == 29
    assert gbr["peak_dhw"] == 16.0 and gbr["peak_dhw_date"] == "2016-02-01"
    assert gbr["days_with_data"] == gbr["days_expected"] - 1  # the skipped day stays missing
    assert "series" not in gbr
    # Other events have no rows in their windows: reported, not filled.
    assert cases["gbr_2020"]["status"] == "no_history" and "no days in this window" in cases["gbr_2020"]["message"]
    assert cases["cor_2010"]["status"] == "no_history"

    detail = client.get("/api/v1/backtest/cases/gbr_2016").json()
    dates = [p["date"] for p in detail["series"]]
    assert dates[0] == gbr["window_start"] and dates[-1] == "2016-04-30" and "2016-02-20" not in dates
    point = next(p for p in detail["series"] if p["date"] == "2016-01-15")
    assert point == {"date": "2016-01-15", "score": 6.471, "dhw": 0.0, "baa": 4.0, "sst_anomaly": 3.0, "coverage": 0.68}
    json.dumps(detail)  # plain JSON


def test_admin_ingest_backtest_flag_stores_history(client, admin_token, monkeypatch, clean_history) -> None:
    import ingest.runner as runner
    from tests.conftest import fixture_http_client

    monkeypatch.setattr(runner, "make_client", fixture_http_client)
    resp = client.post("/api/v1/admin/ingest?sync=true&backtest=true", headers={"X-Admin-Token": admin_token})
    assert resp.status_code == 200, resp.text
    assert resp.json()["result"]["sources"]["noaa_crw_history"]["rows"] > 0
    assert client.get("/api/v1/backtest/cases").json()["history_available"] is True
    sources = {s["source"]: s for s in client.get("/api/v1/admin/data-sources").json()["sources"]}
    assert sources["noaa_crw_history"]["rows"] > 0
    assert client.post("/api/v1/admin/ingest?backtest=true").status_code == 403  # still admin-only


def test_admin_ingest_backtest_flag_in_background(client, admin_token, monkeypatch) -> None:
    import routers.admin as admin_router

    calls = []
    monkeypatch.setattr(admin_router, "_run_ingest_background", lambda *args: calls.append(args))
    headers = {"X-Admin-Token": admin_token}
    assert client.post("/api/v1/admin/ingest?backtest=true", headers=headers).json()["status"] == "accepted"
    assert client.post("/api/v1/admin/ingest", headers=headers).json()["status"] == "accepted"
    assert calls == [(True,), ()]
