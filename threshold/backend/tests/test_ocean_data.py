"""Ocean chemistry: ERDDAP chlorophyll and CalCOFI O2/nitrate parsers on
documented-format fixtures, anomaly maths, the sparse-value window used in
scoring, runner/snapshot integration with mocked HTTP, and check_sources."""
from __future__ import annotations

import sys
from datetime import date
from pathlib import Path

import httpx
import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.orm import Session

from tests.conftest import ERDDAP_NO_RESULTS, FIXTURES, ocean_fixture_http_client

BACKEND = Path(__file__).resolve().parents[1]


def _fixture(name: str) -> str:
    return (FIXTURES / name).read_text()


def _chl_value(year: int, month: int) -> float:
    """The fixture's per-month box mean (see tests/fixtures/README.md)."""
    return round(0.2 + 0.01 * month + 0.05 * (year - 2022), 4)


# ── climatology ────────────────────────────────────────────────────────────
def test_anomalies_need_three_other_years_and_weigh_years_equally() -> None:
    from ingest.climatology import anomalies, month_of, quarter_of

    pts = [(date(2020, 1, 5), 1.0), (date(2021, 1, 5), 2.0), (date(2022, 1, 5), 3.0), (date(2023, 1, 5), 10.0)]
    out = anomalies(pts, month_of)
    assert out[3] == pytest.approx(10.0 - 2.0)          # vs mean of 2020-2022
    assert out[0] == pytest.approx(1.0 - 5.0)           # vs mean of 2021-2023
    assert anomalies(pts[:3], month_of) == [None, None, None]  # only two other years each
    # Two samples in 2021 count as one yearly mean of 3.0, not twice.
    pts2 = [(date(2020, 2, 1), 1.0), (date(2021, 2, 1), 2.0), (date(2021, 3, 1), 4.0), (date(2022, 1, 1), 5.0),
            (date(2023, 2, 1), 9.0)]
    assert anomalies(pts2, quarter_of)[-1] == pytest.approx(9.0 - (1.0 + 3.0 + 5.0) / 3)


# ── chlorophyll (ERDDAP griddap) ───────────────────────────────────────────
def test_chl_request_url_is_encoded_and_configurable(monkeypatch) -> None:
    from urllib.parse import unquote

    from config import settings
    from ingest import chlorophyll

    url = chlorophyll.request_url(-18.2, 147.7)
    assert url.startswith("https://coastwatch.pfeg.noaa.gov/erddap/griddap/nesdisVHNSQchlaMonthly.csv?")
    assert "[" not in url and "%5B" in url
    assert unquote(url).endswith(
        "chlor_a[(2015-01-01T00:00:00Z):1:(last)][(0.0)][(-18.45):1:(-17.95)][(147.45):1:(147.95)]"
    )
    assert "[(-17.95):1:(-18.45)]" in unquote(chlorophyll.request_url(-18.2, 147.7, lat_descending=True))
    monkeypatch.setattr(settings, "erddap_chl_altitude", "")
    monkeypatch.setattr(settings, "erddap_chl_dataset", "erdMH1chlamday")
    monkeypatch.setattr(settings, "erddap_chl_variable", "chlorophyll")
    monkeypatch.setattr(settings, "erddap_base_url", "https://example.org/erddap/")
    url = unquote(chlorophyll.request_url(34.0, -121.0))
    assert url.startswith("https://example.org/erddap/griddap/erdMH1chlamday.csv?chlorophyll[(")
    assert "[(0.0)]" not in url and "[(33.75):1:(34.25)][(-121.25):1:(-120.75)]" in url


def test_chl_parser_averages_cells_per_time_step() -> None:
    from ingest import chlorophyll

    rows = chlorophyll.parse(_fixture("erddap_chl_griddap.csv"), "great_barrier_reef")
    assert len(rows) == 58  # 59 monthly steps, one fully cloudy (all NaN) is dropped
    assert "2023-03-16" not in {r["date"] for r in rows}
    first = rows[0]
    assert first == {"region_id": "great_barrier_reef", "date": "2022-01-16",
                     "chlorophyll_mg_m3": _chl_value(2022, 1), "cells": 3}
    june = next(r for r in rows if r["date"] == "2024-06-16")
    assert june["cells"] == 3 and june["chlorophyll_mg_m3"] == pytest.approx(_chl_value(2024, 6))  # 250 is out of range
    assert rows[-1]["date"] == "2026-11-16"


def test_chl_anomaly_vs_same_month_in_other_years() -> None:
    from ingest import chlorophyll

    rows = chlorophyll.add_anomalies(chlorophyll.parse(_fixture("erddap_chl_griddap.csv"), "great_barrier_reef"))
    by_date = {r["date"]: r for r in rows}
    # Nov 2026 vs Nov 2022-2025: 0.05 * (4 - 1.5)
    assert by_date["2026-11-16"]["chlorophyll_anomaly"] == pytest.approx(0.125, abs=1e-4)
    assert by_date["2022-01-16"]["chlorophyll_anomaly"] == pytest.approx(-0.125, abs=1e-4)
    # March 2023 is missing: March 2022 still has three other years (2024-2026).
    assert by_date["2022-03-16"]["chlorophyll_anomaly"] == pytest.approx(0.05 * 0 - 0.05 * 3, abs=1e-4)
    # Not enough history: raw value kept, anomaly None.
    recent = chlorophyll.add_anomalies([dict(r) for r in rows if r["date"] >= "2025-06-01"])
    assert all(r["chlorophyll_anomaly"] is None and r["chlorophyll_mg_m3"] is not None for r in recent)


def test_chl_fetch_retries_descending_latitude_and_reports_empty_box() -> None:
    from urllib.parse import unquote

    from ingest import chlorophyll
    from ingest.common import SourceError

    seen = []

    def handler(request):
        query = unquote(request.url.query.decode())
        seen.append(query)
        if "(-18.45):1:(-17.95)" in query:
            return httpx.Response(400, text='Error { code=400; message="Bad Request: Query error: start > stop" }')
        return httpx.Response(200, text=_fixture("erddap_chl_griddap.csv"))

    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        assert chlorophyll.parse(chlorophyll.fetch(client, -18.2, 147.7), "great_barrier_reef")
    assert len(seen) == 2 and "(-17.95):1:(-18.45)" in seen[1]

    with httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(404, text=ERDDAP_NO_RESULTS))) as client:
        with pytest.raises(SourceError, match="no matching results"):
            chlorophyll.fetch(client, 58.6, 19.3)


def test_erddap_parsers_reject_unusable_answers() -> None:
    from ingest import calcofi, chlorophyll
    from ingest.common import SourceError

    for bad in ("<html>Not Found</html>", "", ERDDAP_NO_RESULTS, "time,foo\nUTC,m\n"):
        with pytest.raises(SourceError):
            chlorophyll.parse(bad, "great_barrier_reef")
        with pytest.raises(SourceError):
            calcofi.parse(bad)


# ── CalCOFI (ERDDAP tabledap) ──────────────────────────────────────────────
def test_calcofi_request_url_uses_region_box_and_depth_band() -> None:
    from urllib.parse import unquote

    from ingest import calcofi

    url = calcofi.request_url()
    assert ">" not in url and "time%3E=1990" in url and "depthm%3C=50" in url
    assert unquote(url) == (
        "https://coastwatch.pfeg.noaa.gov/erddap/tabledap/siocalcofiHydroBottle.csv?"
        "time,latitude,longitude,depthm,o2ml_l,no3um&time>=1990-01-01T00:00:00Z&latitude>=30&latitude<=48"
        "&longitude>=-130&longitude<=-117&depthm>=0&depthm<=50"
    )


def test_calcofi_parse_groups_cruises_and_averages_band() -> None:
    from ingest import calcofi

    bottles = calcofi.parse(_fixture("calcofi_bottle_tabledap.csv"))
    # 20 cruises x 3 casts x 5 usable bottles (fill row and the 75 m bottle dropped)
    assert len(bottles) == 300
    assert max(b["depth_m"] for b in bottles) == 50.0
    cruises = calcofi.cruises(bottles)
    assert len(cruises) == 20
    oct26 = cruises[-1]
    assert oct26["date"] == "2026-10-17" and oct26["start_date"] == "2026-10-08" and oct26["bottles"] == 15
    assert oct26["o2_ml_l"] == pytest.approx(5.6 - 0.4 - 0.2, abs=1e-3)
    assert oct26["nitrate_umol_l"] == pytest.approx(1.0 + 2.0 + 1.0, abs=1e-3)  # NaN nitrate bottles skipped


def test_calcofi_nitrate_anomaly_by_quarter_and_latest_cruises() -> None:
    from ingest import calcofi

    rows = calcofi.add_anomalies(calcofi.cruises(calcofi.parse(_fixture("calcofi_bottle_tabledap.csv"))))
    by_date = {r["date"]: r for r in rows}
    assert by_date["2026-10-17"]["nitrate_anomaly"] == pytest.approx(0.25 * (4 - 1.5), abs=1e-3)
    assert by_date["2022-01-17"]["nitrate_anomaly"] == pytest.approx(-0.25 * 2.5, abs=1e-3)
    short = calcofi.add_anomalies([dict(r) for r in rows if r["date"] >= "2025-01-01"])
    assert all(r["nitrate_anomaly"] is None for r in short)
    assert [r["date"] for r in calcofi.latest(rows, 4)] == ["2026-01-17", "2026-04-17", "2026-07-17", "2026-10-17"]
    assert calcofi.latest(rows, 0) == []


def test_calcofi_depth_band_is_configurable(monkeypatch) -> None:
    from config import settings
    from ingest import calcofi

    monkeypatch.setattr(settings, "calcofi_depth_max_m", 10.0)
    bottles = calcofi.parse(_fixture("calcofi_bottle_tabledap.csv"))
    assert {b["depth_m"] for b in bottles} == {0.0, 10.0}


# ── sparse window in scoring ───────────────────────────────────────────────
def test_sparse_window_uses_latest_value_within_window_only() -> None:
    from score_pipeline import apply_sparse_window

    rows = [
        {"date": "2026-01-01", "o2_current": None, "nitrate_anomaly": None, "chlorophyll_anomaly": None},
        {"date": "2026-02-01", "o2_current": 4.0, "nitrate_anomaly": 1.0, "chlorophyll_anomaly": None},
        {"date": "2026-03-01", "o2_current": None, "nitrate_anomaly": None, "chlorophyll_anomaly": 0.3},
        {"date": "2026-06-01", "o2_current": None, "nitrate_anomaly": None, "chlorophyll_anomaly": None},  # 120 d
        {"date": "2026-06-02", "o2_current": None, "nitrate_anomaly": None, "chlorophyll_anomaly": None},  # 121 d
    ]
    carried = apply_sparse_window(rows, 120)
    assert rows[0]["o2_current"] is None  # never carried backwards
    assert rows[2]["o2_current"] == 4.0 and rows[2]["sparse_as_of"]["o2_current"] == "2026-02-01"
    assert rows[2]["sparse_as_of"]["chlorophyll_anomaly"] == "2026-03-01"
    assert rows[3]["o2_current"] == 4.0 and rows[3]["nitrate_anomaly"] == 1.0
    assert rows[4]["o2_current"] is None and rows[4]["nitrate_anomaly"] is None
    assert rows[4]["chlorophyll_anomaly"] == 0.3  # 93 days old
    assert carried == 2 + 3 + 1  # row 2: o2+no3; row 3: o2+no3+chl; row 4: chl


def test_primary_driver_names_the_measurement_date() -> None:
    from score_pipeline import primary_driver_text

    row = {"date": "2026-11-29", "o2_current": 1.2, "nitrate_anomaly": None, "chlorophyll_anomaly": None,
           "sparse_as_of": {"o2_current": "2026-10-17"}}
    assert primary_driver_text("hypoxia", row) == "Dissolved oxygen 1.20 ml/L (as of 2026-10-17)"
    row = {"date": "2026-10-17", "nitrate_anomaly": 7.5, "sparse_as_of": {"nitrate_anomaly": "2026-10-17"}}
    assert primary_driver_text("hypoxia", row) == "Nutrient loading nitrate +7.50 µmol/L"


# ── runner, store, scoring and API on a temp database ─────────────────────
@pytest.fixture
def ocean_db(tmp_path):
    from database import init_db
    from ingest.runner import run_ingestion
    from seed import seed

    eng = create_engine(f"sqlite:///{tmp_path / 'ocean.db'}")
    init_db(eng)
    seed(eng)
    with ocean_fixture_http_client() as http:
        result = run_ingestion(eng, client=http, sleep=lambda _s: None)
    yield eng, result
    eng.dispose()


def test_runner_stores_ocean_rows_on_their_own_dates(ocean_db) -> None:
    eng, result = ocean_db
    assert result["sources"]["noaa_coastwatch_chl"]["rows"] == 2 * 58
    assert "baltic_sea: SourceError" in result["sources"]["noaa_coastwatch_chl"]["error"]  # empty box, kept visible
    assert result["sources"]["calcofi_bottle"] == {"rows": 4, "error": None}
    with eng.connect() as conn:
        cc = conn.execute(text(
            "SELECT date, o2_ml_l, o2_current, nitrate_umol_l, nitrate_anomaly, chlorophyll_mg_m3, "
            "chlorophyll_anomaly, sst_c, threshold_proximity_score, source FROM region_features "
            "WHERE region_id = 'california_current' ORDER BY date"
        )).fetchall()
        with_o2 = [r for r in cc if r.o2_ml_l is not None]
        assert [r.date for r in with_o2] == ["2026-01-17", "2026-04-17", "2026-07-17", "2026-10-17"]
        assert all(r.o2_current == r.o2_ml_l and r.source == "calcofi_bottle" for r in with_o2)
        assert with_o2[-1].nitrate_anomaly == pytest.approx(0.625, abs=1e-3)
        # Not forward-filled: the Open-Meteo days after the last cruise keep NULL O2/nitrate.
        later = [r for r in cc if r.date > "2026-10-17" and r.chlorophyll_mg_m3 is None]
        assert later and all(r.o2_current is None and r.nitrate_umol_l is None for r in later)
        assert all(r.sst_c is not None for r in later)
        chl = {r.date: r for r in cc if r.chlorophyll_mg_m3 is not None}
        assert len(chl) == 58 and chl["2026-11-16"].chlorophyll_anomaly == pytest.approx(0.125, abs=1e-4)
        # ...but those days are scored with the latest O2/chlorophyll inside the 120-day window.
        assert all(r.threshold_proximity_score is not None for r in later)
        region = conn.execute(text(
            "SELECT current_score, data_coverage, alert_level, primary_driver, data_as_of FROM regions "
            "WHERE id = 'california_current'"
        )).fetchone()
        assert region.current_score is not None and region.alert_level != "no_data"
        assert region.data_as_of == "2026-11-29"
        # GBR: CRW rows keep their source; chlorophyll joins on the composite date.
        gbr = conn.execute(text(
            "SELECT source, chlorophyll_mg_m3, sst_c FROM region_features "
            "WHERE region_id = 'great_barrier_reef' AND date = '2026-10-16'"
        )).fetchone()
        assert gbr.source.startswith("noaa_crw:") and gbr.chlorophyll_mg_m3 == pytest.approx(_chl_value(2026, 10))
        sources = {r.source: r for r in conn.execute(text("SELECT * FROM data_sources")).fetchall()}
        assert sources["noaa_coastwatch_chl"].last_success and sources["calcofi_bottle"].rows == 4
    assert result["score_update"]["sparse_values_carried"] > 0
    assert result["score_update"]["sparse_window_days"] == 120


def test_scoring_ignores_sparse_values_older_than_window(ocean_db, monkeypatch) -> None:
    from config import settings
    from score_pipeline import run_score_update

    eng, _ = ocean_db
    monkeypatch.setattr(settings, "ocean_sparse_window_days", 5)
    run_score_update(eng)
    with eng.connect() as conn:
        late = conn.execute(text(
            "SELECT threshold_proximity_score FROM region_features WHERE region_id = 'california_current' "
            "AND date = '2026-11-29'"
        )).scalar()
        assert late is None  # O2 is 43 days old and chlorophyll 13: outside a 5-day window, nothing measured
        on_cruise = conn.execute(text(
            "SELECT threshold_proximity_score FROM region_features WHERE region_id = 'california_current' "
            "AND date = '2026-10-17'"
        )).scalar()
        assert on_cruise is not None


def test_api_shows_raw_values_and_input_dates(ocean_db) -> None:
    from routers.regions import get_stress_signals
    from services.ml_service import model_registry

    eng, _ = ocean_db
    with Session(eng) as db:
        signals = get_stress_signals("california_current", db=db)
        cruise = next(s for s in signals if str(s.date) == "2026-10-17")
        assert cruise.o2_ml_l == pytest.approx(5.0, abs=1e-3) and cruise.nitrate_umol_l == pytest.approx(4.0, abs=1e-3)
        assert next(s for s in signals if str(s.date) == "2026-11-16").chlorophyll_mg_m3 == pytest.approx(
            _chl_value(2026, 11)
        )
        score = model_registry.score_region(db, "california_current")
    assert str(score["as_of"]) == "2026-11-29"
    assert score["inputs_as_of"] == {
        "o2_current": "2026-10-17", "nitrate_anomaly": "2026-10-17", "chlorophyll_anomaly": "2026-11-16",
    }
    assert score["threshold_proximity_score"] is not None and "dissolved oxygen" not in score["missing_inputs"]
    oxygen = next(c for c in score["components"] if c["key"] == "oxygen")
    assert oxygen["detail"] == "5.00 ml/L (as of 2026-10-17)"


def test_snapshot_round_trip_keeps_ocean_files(tmp_path) -> None:
    from database import init_db
    from ingest.runner import collect
    from ingest.snapshot import load_snapshot, write_snapshot
    from seed import seed

    with ocean_fixture_http_client() as http:
        data = collect(client=http, sources=["noaa_coastwatch_chl", "calcofi_bottle", "open_meteo_marine"],
                       sleep=lambda _s: None)
    manifest = write_snapshot(data, tmp_path / "snap")
    assert manifest["sources"]["noaa_coastwatch_chl"]["files"]["noaa_coastwatch_chl.csv"] == 2 * 58
    assert manifest["sources"]["calcofi_bottle"]["files"]["calcofi_bottle.csv"] == 4
    assert manifest["sources"]["calcofi_bottle"]["urls"][0].startswith("https://coastwatch.pfeg.noaa.gov/erddap/tabledap/")

    eng = create_engine(f"sqlite:///{tmp_path / 'snap.db'}")
    init_db(eng)
    seed(eng)
    load_snapshot(eng, tmp_path / "snap")
    with eng.connect() as conn:
        row = conn.execute(text(
            "SELECT o2_ml_l, nitrate_anomaly FROM region_features WHERE region_id = 'california_current' "
            "AND date = '2026-10-17'"
        )).fetchone()
        assert row.o2_ml_l == pytest.approx(5.0, abs=1e-3) and row.nitrate_anomaly == pytest.approx(0.625, abs=1e-3)
        assert conn.execute(text(
            "SELECT COUNT(*) FROM region_features WHERE chlorophyll_mg_m3 IS NOT NULL"
        )).scalar() == 2 * 58
    eng.dispose()


def test_collect_keeps_chlorophyll_inside_history_window(monkeypatch) -> None:
    from datetime import timedelta

    from config import settings
    from ingest.runner import collect

    monkeypatch.setattr(settings, "ingest_history_days", 400)
    with ocean_fixture_http_client() as http:
        data = collect(client=http, sources=["noaa_coastwatch_chl"], sleep=lambda _s: None)
    cutoff = (date.today() - timedelta(days=400)).isoformat()
    assert data.chlorophyll and all(r["date"] >= cutoff for r in data.chlorophyll)
    # Anomalies were computed from the full history before the cut.
    assert any(r["chlorophyll_anomaly"] is not None for r in data.chlorophyll)


def test_check_sources_lists_ocean_sources(monkeypatch, capsys) -> None:
    sys.path.insert(0, str(BACKEND.parent / "scripts"))
    try:
        import check_sources
    finally:
        sys.path.pop(0)

    monkeypatch.setattr(check_sources, "make_client", ocean_fixture_http_client)
    assert check_sources.main(["--sources", "calcofi_bottle"]) == 0
    out = capsys.readouterr().out
    assert "== calcofi_bottle" in out and "calcofi: 4 rows" in out and "OK" in out
    assert check_sources.main(["--sources", "noaa_coastwatch_chl"]) == 1  # empty boxes are reported
    out = capsys.readouterr().out
    assert "chlorophyll: 116 rows" in out and "no matching results" in out
