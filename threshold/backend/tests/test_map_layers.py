"""GET /api/v1/map/layers and /api/v1/map/history (services/map_layers.py),
and the per-station Coral Reef Watch table the map reads (ingest/stations.py).

The session database is filled by the real ingestion pipeline from fixtures;
the other tests use a temp database with hand-written rows so every value can
be checked exactly. No network anywhere.
"""
from __future__ import annotations

import json
import sys
import types

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker

from tests.conftest import FIXTURES

CORE_IDS = ["regions", "crw_stations", "funding_rounds", "alerts", "donations", "ocean", "bleaching_events"]
PAYER = "PayerWa11etPubkey1111111111111111111111111"
RECIPIENT = "Recipient1111111111111111111111111111111111"


def _layer(body: dict, lid: str) -> dict:
    return next(layer for layer in body["layers"] if layer["id"] == lid)


@pytest.fixture(autouse=True)
def fresh_cache():
    from services import map_layers

    map_layers.clear_cache()
    yield
    map_layers.clear_cache()


@pytest.fixture
def temp_db(client, tmp_path):
    from database import get_db, init_db
    from main import app
    from seed import seed

    eng = create_engine(f"sqlite:///{tmp_path / 'map.db'}")
    init_db(eng)
    seed(eng)
    factory = sessionmaker(bind=eng, autocommit=False, autoflush=False, future=True)

    def override():
        db = factory()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = override
    yield client, eng, factory
    app.dependency_overrides.pop(get_db, None)
    eng.dispose()


# ── station metadata parsing ────────────────────────────────────────────────
def test_parse_meta_reads_name_and_polygon_centre() -> None:
    from ingest import crw

    meta = crw.parse_meta((FIXTURES / "crw_vs_station.txt").read_text())
    assert meta == {"name": "Northern Great Barrier Reef (test fixture)", "lat": -14.5, "lon": 145.3}
    # The alternate-column fixture names no polygon centre: nothing is guessed.
    assert crw.parse_meta((FIXTURES / "crw_vs_alt_columns.txt").read_text()) == {"name": None, "lat": None, "lon": None}
    same_line = "Name: Reef A\nPolygon Middle Latitude: 95.0\nPolygon Middle Longitude: -80.25\n\nYYYY MM DD DHW\n"
    assert crw.parse_meta(same_line) == {"name": "Reef A", "lat": None, "lon": -80.25}  # 95° is not a latitude


def test_latest_per_station_keeps_each_stations_newest_row() -> None:
    from ingest.stations import latest_per_station

    rows = [
        {"region_id": "great_barrier_reef", "station": "a", "date": "2026-01-01", "dhw": 1.0, "baa": 1, "sst_anomaly": 0.2},
        {"region_id": "great_barrier_reef", "station": "a", "date": "2026-01-03", "dhw": None, "baa": 2, "sst_anomaly": 0.4},
        {"region_id": "great_barrier_reef", "station": "b", "date": "2026-01-02", "dhw": 3.0, "baa": 0, "sst_anomaly": 0.1},
        {"region_id": "not_a_region", "station": "c", "date": "2026-01-09", "dhw": 9.0, "baa": 4, "sst_anomaly": 2.0},
    ]
    out = latest_per_station(rows, {"a": {"name": "A reef", "lat": -14.5, "lon": 145.3}})
    assert [(o["station"], o["date"], o["dhw"], o["baa"]) for o in out] == [("a", "2026-01-03", None, 2), ("b", "2026-01-02", 3.0, 0)]
    assert out[0]["name"] == "A reef" and out[1]["lat"] is None and out[1]["url"].endswith("/b.txt")


# ── session database (fixture ingestion) ────────────────────────────────────
def test_layers_from_the_ingested_database(client) -> None:
    res = client.get("/api/v1/map/layers")
    assert res.status_code == 200
    assert res.headers["cache-control"] == "public, max-age=60"
    body = res.json()
    assert body["type"] == "ThresholdMapLayers"
    assert [layer["id"] for layer in body["layers"]][:7] == CORE_IDS
    # NGOs and matching pools are installed now: their layers are present (empty in the fixture db).
    assert body["skipped"] == []
    assert {"verified_ngos", "matching_pools"} <= {layer["id"] for layer in body["layers"]}

    for layer in body["layers"]:
        assert layer["type"] == "FeatureCollection" and layer["error"] is None
        for f in layer["features"]:
            assert f["type"] == "Feature"
            assert "source" in f["properties"] and "date" in f["properties"]
            if f["geometry"] is not None:
                lon, lat = f["geometry"]["coordinates"]
                assert -180 <= lon <= 180 and -90 <= lat <= 90

    stations = _layer(body, "crw_stations")["features"]
    gbr = [s for s in stations if s["properties"]["region_id"] == "great_barrier_reef"]
    assert len(gbr) == 3  # three configured stations, all served the fixture file
    first = gbr[0]
    assert first["geometry"] == {"type": "Point", "coordinates": [145.3, -14.5]}
    assert first["properties"]["name"] == "Northern Great Barrier Reef (test fixture)"
    assert first["properties"]["source"] == "noaa_crw"
    assert first["properties"]["source_url"].startswith("https://coralreefwatch.noaa.gov/product/vs/data/")
    assert first["properties"]["values_are_region_combined"] is False
    assert first["properties"]["date"] is not None and first["properties"]["dhw"] is not None
    # west_papua answered 404 in the fixtures, so it has no station row.
    assert not any(s["properties"]["station"] == "west_papua" for s in stations)

    regions = _layer(body, "regions")["features"]
    assert len(regions) == 8
    baltic = next(r for r in regions if r["properties"]["region_id"] == "baltic_sea")
    assert baltic["properties"]["source"].startswith("THRESHOLD score")

    events = _layer(body, "bleaching_events")["features"]
    assert {e["properties"]["case_id"] for e in events} >= {"gbr_2016"}
    assert all(e["properties"]["position_basis"] == "region centre" for e in events)

    rounds = _layer(body, "funding_rounds")["features"]
    assert rounds and all(r["properties"]["status"] == "active" for r in rounds)
    assert "round_baltic_sea_2025" not in {r["properties"]["round_id"] for r in rounds}  # closed


# ── temp database: exact values ─────────────────────────────────────────────
def test_empty_database_still_answers_with_every_layer(temp_db) -> None:
    client, _eng, _ = temp_db
    body = client.get("/api/v1/map/layers").json()
    assert [layer["id"] for layer in body["layers"]] == CORE_IDS + ["verified_ngos", "matching_pools"]
    assert _layer(body, "verified_ngos")["features"] == [] and _layer(body, "matching_pools")["features"] == []
    regions = _layer(body, "regions")["features"]
    assert all(r["properties"]["score"] is None and r["properties"]["trend"] is None for r in regions)
    assert all(r["properties"]["date"] is None for r in regions)
    for lid in ("crw_stations", "alerts", "donations", "ocean"):
        assert _layer(body, lid)["features"] == [] and _layer(body, lid)["as_of"] is None
    assert body["history"] == {"available": False, "start": None, "end": None, "days": 0, "source": None}


def test_donations_show_amount_and_time_but_no_wallets_or_emails(temp_db) -> None:
    client, eng, _ = temp_db
    with eng.begin() as conn:
        round_id, region_id = conn.execute(text("SELECT id, region_id FROM funding_rounds LIMIT 1")).fetchone()
        base = ("INSERT INTO solana_pay_donations (reference, round_id, contribution_id, amount_usd, amount_base_units, "
                "recipient, mint, status, created_at, expires_at, paid_at, tx_signature, payer) VALUES "
                "(:ref, :rid, :cid, :amt, 1, :to, 'mint', :st, '2026-12-01T00:00:00Z', '2026-12-01T01:00:00Z', :paid, :sig, :payer)")
        conn.execute(text(base), [
            {"ref": "r1", "rid": round_id, "cid": "ctb_paid", "amt": 25.0, "to": RECIPIENT, "st": "paid",
             "paid": "2026-12-02T10:00:00Z", "sig": "sig1", "payer": PAYER},
            {"ref": "r2", "rid": round_id, "cid": "ctb_pending", "amt": 99.0, "to": RECIPIENT, "st": "pending",
             "paid": None, "sig": None, "payer": None},
        ])
        conn.execute(text(
            "INSERT INTO stripe_transactions (payment_intent_id, amount_usd, donor_email_hash, round_id, status, created_at) "
            "VALUES ('pi_1', 40.0, 'emailhash123', :rid, 'succeeded', '2026-12-03T09:00:00Z'), "
            "('pi_2', 70.0, 'emailhash456', :rid, 'failed', '2026-12-04T09:00:00Z')"
        ), {"rid": round_id})
    res = client.get("/api/v1/map/layers")
    raw = res.text
    for secret in (PAYER, RECIPIENT, "emailhash", "pi_1", "sig1"):
        assert secret not in raw
    donations = _layer(res.json(), "donations")["features"]
    assert [(d["properties"]["rail"], d["properties"]["amount_usd"]) for d in donations] == [("stripe", 40.0), ("solana_pay", 25.0)]
    sp = donations[1]["properties"]
    assert sp["receipt_id"] == "ctb_paid" and sp["time"] == "2026-12-02T10:00:00Z" and sp["date"] == "2026-12-02"
    assert sp["region_id"] == region_id and donations[1]["geometry"] is not None
    assert donations[0]["properties"]["receipt_id"] is None and donations[0]["properties"]["time_kind"] == "created"


def test_alerts_trend_ocean_and_station_fallback(temp_db) -> None:
    client, eng, _ = temp_db
    rows = []
    for i in range(60):  # 30 days at 4.0, then 30 at 6.0: rising by 2.0
        rows.append({"d": f"2026-0{1 + i // 30}-{1 + i % 30:02d}", "s": 4.0 if i < 30 else 6.0})
    with eng.begin() as conn:
        conn.execute(text(
            "INSERT INTO region_features (region_id, date, threshold_proximity_score, scientific_event_flag, source) "
            "VALUES ('great_barrier_reef', :d, :s, 0, 'open_meteo_marine')"), rows)
        conn.execute(text(
            "INSERT INTO region_features (region_id, date, dhw_current, bleaching_alert_level, sst_anomaly, sst_c, "
            "scientific_event_flag, source) VALUES ('great_barrier_reef', '2026-03-05', 6.2, 3, 1.4, 29.1, 1, "
            "'noaa_crw:north_gbr+south_gbr')"))
        conn.execute(text(
            "INSERT INTO region_features (region_id, date, chlorophyll_mg_m3, scientific_event_flag, source) "
            "VALUES ('california_current', '2026-02-01', 0.85, 0, 'noaa_coastwatch_chl')"))
        conn.execute(text("UPDATE regions SET current_score = 6.0, alert_level = 'high', data_as_of = '2026-03-05' "
                          "WHERE id = 'great_barrier_reef'"))
    body = client.get("/api/v1/map/layers").json()

    gbr = next(f for f in _layer(body, "regions")["features"] if f["properties"]["region_id"] == "great_barrier_reef")
    assert gbr["properties"]["trend"] == {"direction": "rising", "delta": 2.0, "window_days": 30}
    assert gbr["properties"]["level"] == "high" and gbr["properties"]["date"] == "2026-03-05"

    alerts = {f["id"]: f["properties"] for f in _layer(body, "alerts")["features"]}
    assert alerts["alert:score:great_barrier_reef"]["level"] == "high"
    crw = alerts["alert:crw:great_barrier_reef"]
    assert (crw["level"], crw["label"], crw["dhw"], crw["date"]) == (3.0, "Alert Level 1", 6.2, "2026-03-05")

    # No per-station table yet: names come from the region's latest CRW row,
    # values are the region's combined ones and there is no position.
    stations = _layer(body, "crw_stations")
    assert [f["properties"]["station"] for f in stations["features"]] == ["north_gbr", "south_gbr"]
    assert stations["unplaced"] == 2
    assert all(f["properties"]["values_are_region_combined"] for f in stations["features"])

    ocean = {f["properties"]["region_id"]: f["properties"] for f in _layer(body, "ocean")["features"]}
    chl = ocean["california_current"]["readings"]["chlorophyll_mg_m3"]
    assert chl == {"label": "Chlorophyll-a", "value": 0.85, "unit": "mg/m³", "date": "2026-02-01", "source": "noaa_coastwatch_chl"}
    assert "o2_ml_l" not in ocean["california_current"]["readings"]  # never measured: left out, not zero
    assert ocean["great_barrier_reef"]["readings"]["sst_c"]["source"] == "noaa_crw"


def test_score_trend_needs_two_full_windows() -> None:
    from services.map_layers import score_trend

    assert score_trend([5.0] * 59) is None
    assert score_trend([5.0] * 60) == {"direction": "flat", "delta": 0.0, "window_days": 30}
    assert score_trend([6.0] * 30 + [5.0] * 30)["direction"] == "falling"


def test_verified_ngos_and_live_pools_show_without_private_fields(temp_db) -> None:
    client, eng, _ = temp_db
    now = "2026-12-01T00:00:00Z"
    with eng.begin() as conn:
        rid = conn.execute(text("SELECT id FROM funding_rounds WHERE region_id = 'arabian_sea'")).scalar()
        pool = ("INSERT INTO matching_pools (id, sponsor_name, sponsor_wallet, ngo_wallet, region_id, round_id, ratio, "
                "cap_usd, starts_at, ends_at, status, created_at) VALUES (:id, :name, 'W4ll3tSponsor', NULL, :reg, :rnd, "
                "1.0, :cap, '2026-01-01T00:00:00Z', :ends, :st, :now)")
        conn.execute(text(pool), [
            {"id": "mp1", "name": "Sponsor A", "reg": None, "rnd": rid, "cap": 1000, "ends": "2999-01-01T00:00:00Z",
             "st": "open", "now": now},
            {"id": "mp2", "name": "Sponsor B", "reg": "baltic_sea", "rnd": None, "cap": 500,
             "ends": "2999-01-01T00:00:00Z", "st": "closed", "now": now},
        ])
        ngo = ("INSERT INTO ngos (id, legal_name, ein, website, regions, contact_email, wallet, status, ein_check, "
               "wallet_message, wallet_signature, reviewed_at, created_at, updated_at) VALUES (:id, :name, '12-3456789', "
               "'https://reef.example', :regions, 'x@private.example', 'W4ll3tNgo', :st, 'matched', 'm', 's', :now, :now, :now)")
        conn.execute(text(ngo), [
            {"id": "n1", "name": "Reef Org", "regions": "great_barrier_reef,coral_triangle", "st": "verified", "now": now},
            {"id": "n2", "name": "Pending Org", "regions": "baltic_sea", "st": "pending", "now": now},
        ])
    res = client.get("/api/v1/map/layers")
    body = res.json()
    assert body["skipped"] == []
    pools = _layer(body, "matching_pools")
    assert pools["optional"] is True and pools["count"] == 1
    p = pools["features"][0]["properties"]
    assert (p["sponsor_name"], p["region_id"], p["cap_usd"], p["remaining_usd"], p["position_basis"]) == (
        "Sponsor A", "arabian_sea", 1000.0, 1000.0, "region centre")
    ngos = _layer(body, "verified_ngos")["features"]
    assert sorted(n["properties"]["region_id"] for n in ngos) == ["coral_triangle", "great_barrier_reef"]
    assert {n["properties"]["name"] for n in ngos} == {"Reef Org"}
    for secret in ("W4ll3t", "private.example"):
        assert secret not in res.text


def test_a_service_hook_wins_over_the_table(temp_db, monkeypatch) -> None:
    client, _eng, _ = temp_db
    fake = types.ModuleType("services.matching_pools")
    fake.map_features = lambda db: [{"type": "Feature", "id": "mp:x", "geometry": None,
                                     "properties": {"kind": "matching_pool", "source": "hook", "date": "2026-12-30"}}]
    monkeypatch.setitem(sys.modules, "services.matching_pools", fake)
    layer = _layer(client.get("/api/v1/map/layers").json(), "matching_pools")
    assert layer["source"] == "services.matching_pools.map_features" and layer["count"] == 1 and layer["unplaced"] == 1


def test_a_broken_layer_is_returned_empty_with_an_error(temp_db, monkeypatch) -> None:
    from services import map_layers

    def boom(db, regions):
        raise RuntimeError("bad column")

    core = tuple((lid, t, d, s, boom if lid == "ocean" else fn) for lid, t, d, s, fn in map_layers.CORE_LAYERS)
    monkeypatch.setattr(map_layers, "CORE_LAYERS", core)
    client, _eng, _ = temp_db
    res = client.get("/api/v1/map/layers")
    assert res.status_code == 200
    ocean = _layer(res.json(), "ocean")
    assert ocean["features"] == [] and ocean["error"] == "could not be built: RuntimeError"
    assert _layer(res.json(), "regions")["error"] is None


def test_payload_is_cached_until_the_ttl_passes(temp_db, monkeypatch) -> None:
    from services import map_layers

    _client, _eng, factory = temp_db
    calls = []
    real = map_layers.build_layers
    monkeypatch.setattr(map_layers, "build_layers", lambda db: calls.append(1) or real(db))
    clock = [100.0]
    with factory() as db:
        first = map_layers.cached_layers(db, now=lambda: clock[0])
        clock[0] += 59
        assert map_layers.cached_layers(db, now=lambda: clock[0]) is first
        clock[0] += 2
        assert map_layers.cached_layers(db, now=lambda: clock[0]) is not first
    assert len(calls) == 2
    monkeypatch.setattr(map_layers.settings, "map_layers_cache_seconds", 0)
    with factory() as db:
        map_layers.cached_layers(db)
        map_layers.cached_layers(db)
    assert len(calls) == 4


def test_history_range_and_one_day(temp_db) -> None:
    from ingest.history import ensure_table

    client, eng, _ = temp_db
    assert client.get("/api/v1/map/history").json()["range"]["available"] is False
    ensure_table(eng)
    with eng.begin() as conn:
        conn.execute(text(
            "INSERT INTO region_history (region_id, date, threshold_proximity_score, data_coverage, dhw_current, "
            "bleaching_alert_level, source) VALUES (:r, :d, :s, 0.6, :dhw, 1, 'noaa_crw:x')"), [
            {"r": "great_barrier_reef", "d": "2016-02-01", "s": 7.4, "dhw": 8.0},
            {"r": "great_barrier_reef", "d": "2016-02-02", "s": None, "dhw": None},
            {"r": "coral_triangle", "d": "2016-02-03", "s": 3.0, "dhw": 1.0},
        ])
    body = client.get("/api/v1/map/layers").json()
    assert body["history"]["available"] is True
    assert (body["history"]["start"], body["history"]["end"], body["history"]["days"]) == ("2016-02-01", "2016-02-03", 2)

    day = client.get("/api/v1/map/history", params={"date": "2016-02-01"}).json()
    by_id = {r["region_id"]: r for r in day["regions"]}
    assert len(by_id) == 8
    assert (by_id["great_barrier_reef"]["score"], by_id["great_barrier_reef"]["level"]) == (7.4, "critical")
    assert by_id["coral_triangle"]["score"] is None and by_id["coral_triangle"]["level"] == "no_data"
    assert by_id["coral_triangle"]["date"] is None
    assert client.get("/api/v1/map/history", params={"date": "2016-02-30"}).status_code == 422


def test_payload_is_json_with_no_nan(temp_db) -> None:
    client, _eng, _ = temp_db
    text_body = client.get("/api/v1/map/layers").text
    assert "NaN" not in text_body
    json.loads(text_body)
