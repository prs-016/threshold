"""Public status feeds (JSON Feed 1.1, RSS 2.0) and open-data exports.

Endpoint tests run against a temp database with hand-written region_features
rows (so the change rules are checked exactly); one test also checks the feed
against the fixture-ingested session database. CORS for these paths is open to
any origin; every other route keeps the CORS_ORIGINS allow-list.
"""
from __future__ import annotations

import csv
import io
import json
import zipfile
from email.utils import parsedate_to_datetime
from xml.etree import ElementTree as ET

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker

from public_cors import is_open_data_path, is_public_path, is_public_summary_path
from services import open_data as od

STRANGER = "https://ngo.example.org"
ALLOWED = "http://localhost:3000"
ATOM = "{http://www.w3.org/2005/Atom}"

# (date, score, sst_c) for great_barrier_reef. None score = nothing regional measured.
GBR_ROWS = [
    ("2026-01-01", 4.9, 28.1),   # baseline (watch), not an item
    ("2026-01-02", None, None),  # skipped
    ("2026-01-03", 5.1, 28.4),   # watch -> high: item (alert change, delta 0.2)
    ("2026-01-04", 5.4, 28.5),   # +0.3, same level: no item
    ("2026-01-05", 5.9, 28.9),   # +0.5: item
    ("2026-01-06", 5.5, 28.7),   # -0.4: no item
    ("2026-01-07", 7.2, 29.6),   # high -> critical: item
]
REEF_NAME = 'Reef & <Bay> "Test"'


# ---------------------------------------------------------------------------
# Change rules (pure)
# ---------------------------------------------------------------------------
def _rows(rid, seq):
    return [{"region_id": rid, "date": d, "threshold_proximity_score": s, "data_coverage": 0.5} for d, s, *_ in seq]


def test_change_rules_alert_level_or_half_point_move() -> None:
    changes = od.detect_changes(_rows("gbr", GBR_ROWS), {"gbr": "GBR"})
    assert [c.date for c in changes] == ["2026-01-03", "2026-01-05", "2026-01-07"]
    first, second, third = changes
    assert first.alert_changed and (first.previous_alert_level, first.alert_level) == ("watch", "high")
    assert first.previous_date == "2026-01-01"  # the null-score day is skipped, not a change
    assert not second.alert_changed and second.delta == pytest.approx(0.5)
    assert third.alert_level == "critical" and third.previous_score == pytest.approx(5.5)
    assert len({c.guid for c in changes}) == 3
    assert first.guid == "threshold-region-status:gbr:2026-01-03"


def test_change_rules_drops_and_regions_are_separate() -> None:
    rows = _rows("a", [("2026-02-01", 6.0), ("2026-02-02", 5.4)]) + _rows("b", [("2026-02-01", 2.0), ("2026-02-02", 2.3)])
    changes = od.detect_changes(rows, {"a": "Alpha"})
    assert [(c.region_id, c.date) for c in changes] == [("a", "2026-02-02")]
    assert od.change_title(changes[0]) == "Alpha: score fell 0.60 to 5.40 (high)"
    up = od.detect_changes(_rows("a", [("2026-02-01", 3.0), ("2026-02-02", 3.6)]), {"a": "Alpha"})[0]
    assert od.change_title(up) == "Alpha: alert level up to watch (score 3.60)"


def test_no_data_means_no_items() -> None:
    assert od.detect_changes([]) == []
    assert od.detect_changes(_rows("a", [("2026-01-01", None), ("2026-01-02", None)])) == []
    assert od.detect_changes(_rows("a", [("2026-01-01", 9.0)])) == []  # one day: nothing to compare


def test_rss_escapes_text_and_parses() -> None:
    changes = od.detect_changes(_rows("gbr", GBR_ROWS), {"gbr": REEF_NAME})
    body = od.rss_feed(changes, app_url="", feed_url="https://api.example/x?a=1&b=2", site_url="https://api.example",
                       last_refresh=None)
    assert b"&amp;" in body and b"&lt;Bay&gt;" in body
    root = ET.fromstring(body)
    item = root.find("channel/item")
    assert item.findtext("title").startswith(REEF_NAME)
    assert root.find(f"channel/{ATOM}link").get("href") == "https://api.example/x?a=1&b=2"


def test_app_url_must_be_http() -> None:
    assert od.clean_app_url("https://threshold.example.org/") == "https://threshold.example.org"
    assert od.clean_app_url("javascript:alert(1)") == ""
    assert od.clean_app_url("") == ""


def test_date_params() -> None:
    assert od.parse_date_param("2026-01-03", "from") == "2026-01-03"
    assert od.parse_date_param(None, "from") is None
    for bad in ("2026-1-3", "2026-02-30", "yesterday", "2026-01-03' OR 1=1"):
        with pytest.raises(ValueError):
            od.parse_date_param(bad, "from")


# ---------------------------------------------------------------------------
# Endpoints on a temp database
# ---------------------------------------------------------------------------
@pytest.fixture
def od_client(client, tmp_path, monkeypatch):
    from database import get_db, init_db
    from main import app
    from routers import open_data as router
    from seed import seed

    eng = create_engine(f"sqlite:///{tmp_path / 'open_data.db'}")
    init_db(eng)
    seed(eng)
    with eng.begin() as conn:
        conn.execute(text("UPDATE regions SET name = :n WHERE id = 'great_barrier_reef'"), {"n": REEF_NAME})
        conn.execute(
            text(
                "INSERT INTO region_features (region_id, date, sst_c, threshold_proximity_score, data_coverage, "
                "scientific_event_flag, source, fetched_at) VALUES ('great_barrier_reef', :d, :sst, :s, :cov, 0, "
                "'noaa_crw:test_station', '2026-01-08T00:00:00Z')"
            ),
            [{"d": d, "sst": sst, "s": s, "cov": None if s is None else 0.62} for d, s, sst in GBR_ROWS],
        )
        conn.execute(
            text(
                "INSERT INTO region_features (region_id, date, sst_c, scientific_event_flag, source, fetched_at) "
                "VALUES ('baltic_sea', '2026-01-01', 4.2, 0, 'open_meteo_marine', '2026-01-08T00:00:00Z')"
            )
        )
    factory = sessionmaker(bind=eng, autocommit=False, autoflush=False, future=True)

    def override():
        db = factory()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = override
    monkeypatch.setattr(router, "_session_factory", factory)
    monkeypatch.setattr(router.settings, "public_app_url", "")
    yield client, eng
    app.dependency_overrides.pop(get_db, None)
    eng.dispose()


def test_json_feed_items_and_content_type(od_client) -> None:
    client, _ = od_client
    res = client.get("/api/v1/feeds/status.json")
    assert res.status_code == 200
    assert res.headers["content-type"].startswith("application/feed+json")
    assert res.headers["cache-control"] == "public, max-age=300"
    feed = res.json()
    assert feed["version"] == "https://jsonfeed.org/version/1.1"
    assert feed["title"] and feed["feed_url"].endswith("/api/v1/feeds/status.json")
    assert "home_page_url" not in feed
    items = feed["items"]
    assert [i["_threshold"]["date"] for i in items] == ["2026-01-07", "2026-01-05", "2026-01-03"]  # newest first
    for item in items:
        assert item["id"].startswith("threshold-region-status:great_barrier_reef:")
        assert item["title"] and item["content_text"] and item["date_published"].endswith("T00:00:00Z")
        assert "url" not in item  # PUBLIC_APP_URL unset: no links
    assert items[0]["_threshold"] == {
        "region_id": "great_barrier_reef", "date": "2026-01-07", "score": 7.2, "previous_score": 5.5,
        "previous_date": "2026-01-06", "delta": 1.7, "alert_level": "critical", "previous_alert_level": "high",
        "data_coverage": 0.62,
    }
    # Stable ids across requests.
    assert [i["id"] for i in client.get("/api/v1/feeds/status.json").json()["items"]] == [i["id"] for i in items]
    assert client.get("/api/v1/feeds/status.json?limit=1").json()["items"][0]["id"] == items[0]["id"]
    assert client.get("/api/v1/feeds/status.json?region=baltic_sea").json()["items"] == []
    assert client.get("/api/v1/feeds/status.json?region=atlantis").status_code == 404
    assert client.get("/api/v1/feeds/status.json?limit=0").status_code == 422


def test_rss_feed_is_valid_rss2(od_client) -> None:
    client, eng = od_client
    res = client.get("/api/v1/feeds/status.rss")
    assert res.status_code == 200
    assert res.headers["content-type"] == "application/rss+xml; charset=utf-8"
    root = ET.fromstring(res.content)
    assert root.tag == "rss" and root.get("version") == "2.0"
    channel = root.find("channel")
    for tag in ("title", "link", "description"):
        assert channel.findtext(tag), tag
    assert channel.findtext("link") == "http://testserver"  # no PUBLIC_APP_URL: the API's own base
    assert channel.find(f"{ATOM}link").get("rel") == "self"
    # No data refresh recorded: lastBuildDate is the newest item's day.
    assert parsedate_to_datetime(channel.findtext("lastBuildDate")).isoformat() == "2026-01-07T00:00:00+00:00"
    items = channel.findall("item")
    assert len(items) == 3
    for item in items:
        assert item.findtext("title").startswith(REEF_NAME)  # escaped in XML, intact after parsing
        assert item.find("link") is None
        guid = item.find("guid")
        assert guid.get("isPermaLink") == "false" and guid.text.startswith("threshold-region-status:")
        assert parsedate_to_datetime(item.findtext("pubDate")).tzinfo is not None
    from database import set_app_meta

    set_app_meta(eng, "last_data_refresh", "2026-01-08T06:30:00Z")
    channel = ET.fromstring(client.get("/api/v1/feeds/status.rss").content).find("channel")
    assert channel.findtext("lastBuildDate") == "Thu, 08 Jan 2026 06:30:00 GMT"


def test_feeds_link_to_the_frontend_when_public_app_url_is_set(od_client, monkeypatch) -> None:
    client, _ = od_client
    from routers import open_data as router

    monkeypatch.setattr(router.settings, "public_app_url", "https://threshold.example.org/")
    feed = client.get("/api/v1/feeds/status.json").json()
    assert feed["home_page_url"] == "https://threshold.example.org"
    assert {i["url"] for i in feed["items"]} == {"https://threshold.example.org/region/great_barrier_reef"}
    channel = ET.fromstring(client.get("/api/v1/feeds/status.rss").content).find("channel")
    assert channel.findtext("link") == "https://threshold.example.org"
    assert channel.find("item").findtext("link") == "https://threshold.example.org/region/great_barrier_reef"


def test_empty_database_gives_empty_feeds(client, tmp_path, monkeypatch) -> None:
    from database import get_db, init_db
    from main import app
    from seed import seed

    eng = create_engine(f"sqlite:///{tmp_path / 'empty.db'}")
    init_db(eng)
    seed(eng)
    factory = sessionmaker(bind=eng, future=True)
    app.dependency_overrides[get_db] = lambda: (yield factory())
    try:
        assert client.get("/api/v1/feeds/status.json").json()["items"] == []
        channel = ET.fromstring(client.get("/api/v1/feeds/status.rss").content).find("channel")
        assert channel.findall("item") == [] and channel.find("lastBuildDate") is None
        res = client.get("/api/v1/export/regions/great_barrier_reef.csv")
        assert res.status_code == 200 and len(res.text.strip().splitlines()) == 1  # header only
    finally:
        app.dependency_overrides.pop(get_db, None)
        eng.dispose()


def _csv(text_: str) -> list[list[str]]:
    return list(csv.reader(io.StringIO(text_)))


def test_region_csv_has_every_column_and_blank_nulls(od_client) -> None:
    client, eng = od_client
    res = client.get("/api/v1/export/regions/great_barrier_reef.csv")
    assert res.status_code == 200
    assert res.headers["content-type"] == "text/csv; charset=utf-8"
    assert res.headers["content-disposition"] == 'attachment; filename="threshold_great_barrier_reef.csv"'
    assert 'rel="describedby"' in res.headers["link"] and "/great_barrier_reef/meta.json" in res.headers["link"]
    table = _csv(res.text)
    header, body = table[0], table[1:]
    with eng.connect() as conn:
        table_cols = list(conn.execute(text("SELECT * FROM region_features LIMIT 0")).keys())
    assert header[:2] == ["region_id", "date"] and sorted(header) == sorted(table_cols)
    for required in ("threshold_proximity_score", "data_coverage", "source", "fetched_at", "sst_c", "o2_ml_l"):
        assert required in header
    assert [r[header.index("date")] for r in body] == [d for d, *_ in GBR_ROWS]
    by_date = {r[header.index("date")]: dict(zip(header, r)) for r in body}
    assert by_date["2026-01-02"]["threshold_proximity_score"] == ""  # null stays empty, never 0
    assert by_date["2026-01-02"]["sst_c"] == ""
    assert by_date["2026-01-03"]["threshold_proximity_score"] == "5.1"
    assert by_date["2026-01-03"]["o2_ml_l"] == ""  # never measured here
    assert by_date["2026-01-03"]["source"] == "noaa_crw:test_station"


def test_region_export_date_filters(od_client) -> None:
    client, _ = od_client
    res = client.get("/api/v1/export/regions/great_barrier_reef.csv?from=2026-01-03&to=2026-01-05")
    assert [r[1] for r in _csv(res.text)[1:]] == ["2026-01-03", "2026-01-04", "2026-01-05"]
    assert "from-2026-01-03_to-2026-01-05.csv" in res.headers["content-disposition"]
    assert len(_csv(client.get("/api/v1/export/regions/great_barrier_reef.csv?from=2026-01-07").text)) == 2
    assert len(_csv(client.get("/api/v1/export/regions/great_barrier_reef.csv?to=2026-01-01").text)) == 2
    for bad in ("from=2026-13-01", "to=nope", "from=2026-01-05&to=2026-01-03"):
        assert client.get(f"/api/v1/export/regions/great_barrier_reef.csv?{bad}").status_code == 422, bad
    assert client.get("/api/v1/export/regions/atlantis.csv").status_code == 404
    assert client.get("/api/v1/export/regions/atlantis.json").status_code == 404
    assert client.get("/api/v1/export/regions/atlantis/meta.json").status_code == 404


def test_region_json_export_and_meta(od_client) -> None:
    client, _ = od_client
    res = client.get("/api/v1/export/regions/great_barrier_reef.json?from=2026-01-02&to=2026-01-03")
    assert res.status_code == 200 and res.headers["content-type"] == "application/json"
    body = res.json()
    assert [r["date"] for r in body["rows"]] == ["2026-01-02", "2026-01-03"]
    assert body["rows"][0]["threshold_proximity_score"] is None and body["rows"][0]["o2_ml_l"] is None
    assert body["rows"][1]["threshold_proximity_score"] == 5.1
    assert set(body["rows"][0]) == set(body["columns"])
    meta = body["meta"]
    assert meta["region"]["id"] == "great_barrier_reef" and meta["region"]["name"] == REEF_NAME
    assert meta["filters"] == {"from": "2026-01-02", "to": "2026-01-03"} and meta["rows"] == 2
    assert "not measured" in meta["nulls"]
    assert meta["row_sources"] == ["noaa_crw:test_station"]
    assert [c["name"] for c in meta["columns"]] == body["columns"]
    sources = {s["source"]: s for s in meta["sources"]}
    assert set(sources) == set(od.FEATURE_SOURCES)
    assert "public domain" in sources["noaa_crw"]["licence"]
    assert "GDELT terms apply" in sources["gdelt_doc"]["licence"]
    assert sources["calcofi_bottle"]["licence"] == "see provider terms"
    assert all(s["url"] for s in meta["sources"])
    assert "sst_anomaly" in sources["noaa_crw"]["columns"]
    standalone = client.get("/api/v1/export/regions/great_barrier_reef/meta.json").json()
    assert standalone["rows"] == len(GBR_ROWS) and standalone["columns"] == meta["columns"]


def _zip(client) -> zipfile.ZipFile:
    res = client.get("/api/v1/export/all.zip")
    assert res.status_code == 200
    assert res.headers["content-type"] == "application/zip"
    assert res.headers["content-disposition"] == 'attachment; filename="threshold_open_data.zip"'
    zf = zipfile.ZipFile(io.BytesIO(res.content))
    assert zf.testzip() is None
    return zf


def test_zip_has_every_region_and_a_manifest(od_client) -> None:
    client, eng = od_client
    zf = _zip(client)
    with eng.connect() as conn:
        region_ids = sorted(r[0] for r in conn.execute(text("SELECT id FROM regions")).fetchall())
    names = zf.namelist()
    assert names[-1] == "manifest.json"
    assert sorted(names[:-1]) == [f"regions/{rid}.csv" for rid in region_ids]
    manifest = json.loads(zf.read("manifest.json"))
    assert manifest["truncated"] is False and manifest["skipped_regions"] == []
    files = {f["region_id"]: f for f in manifest["files"]}
    assert files["great_barrier_reef"]["rows"] == len(GBR_ROWS)
    assert files["great_barrier_reef"]["first_date"] == "2026-01-01" and files["great_barrier_reef"]["last_date"] == "2026-01-07"
    assert files["baltic_sea"]["rows"] == 1 and files["arabian_sea"]["rows"] == 0
    assert "not measured" in manifest["nulls"] and len(manifest["sources"]) == len(od.FEATURE_SOURCES)
    gbr = _csv(zf.read("regions/great_barrier_reef.csv").decode("utf-8"))
    assert gbr[0] == [c["name"] for c in manifest["columns"]] and len(gbr) == len(GBR_ROWS) + 1
    assert gbr[0] == _csv(client.get("/api/v1/export/regions/great_barrier_reef.csv").text)[0]


def test_zip_size_cap_truncates_at_whole_rows(od_client, monkeypatch) -> None:
    client, _ = od_client
    from routers import open_data as router

    monkeypatch.setattr(router.settings, "export_zip_max_mb", 1200 / (1024 * 1024))  # ~1.2 KB of CSV
    zf = _zip(client)
    manifest = json.loads(zf.read("manifest.json"))
    assert manifest["truncated"] is True and manifest["size_cap_bytes"] == 1200
    assert manifest["skipped_regions"]
    written = sum(len(zf.read(f["file"])) for f in manifest["files"])
    assert written <= 1200 + sum(len(zf.read(f["file"]).splitlines()[0]) + 2 for f in manifest["files"])
    for f in manifest["files"]:
        rows = _csv(zf.read(f["file"]).decode("utf-8"))
        assert len(rows) == f["rows"] + 1  # header plus whole rows only
        assert all(len(r) == len(rows[0]) for r in rows)
    assert any(f["truncated"] for f in manifest["files"])


# ---------------------------------------------------------------------------
# Feeds against the fixture-ingested session database
# ---------------------------------------------------------------------------
def test_feed_matches_ingested_history(client) -> None:
    from database import engine

    with engine.connect() as conn:
        rows = [dict(r._mapping) for r in conn.execute(text(
            "SELECT region_id, date, threshold_proximity_score, data_coverage FROM region_features"
        )).fetchall()]
    expected = od.newest_first(od.detect_changes(rows), 500)
    feed = client.get("/api/v1/feeds/status.json?limit=500").json()
    assert [i["id"] for i in feed["items"]] == [c.guid for c in expected]
    root = ET.fromstring(client.get("/api/v1/feeds/status.rss?limit=500").content)
    assert len(root.findall("channel/item")) == len(expected)
    csv_rows = _csv(client.get("/api/v1/export/regions/great_barrier_reef.csv").text)[1:]
    signals = client.get("/api/v1/regions/great_barrier_reef/stress-signals").json()
    assert len(csv_rows) == len(signals)


# ---------------------------------------------------------------------------
# CORS
# ---------------------------------------------------------------------------
PUBLIC_PATHS = (
    "/api/v1/feeds/status.json",
    "/api/v1/feeds/status.rss",
    "/api/v1/export/regions/great_barrier_reef.csv",
    "/api/v1/export/regions/great_barrier_reef.json",
    "/api/v1/export/regions/great_barrier_reef/meta.json",
    "/api/v1/export/all.zip",
)


def test_public_path_allow_list_is_exact() -> None:
    for path in PUBLIC_PATHS:
        assert is_open_data_path(path) and is_public_path(path), path
    assert is_public_summary_path("/api/v1/regions/great_barrier_reef/summary")
    assert is_public_path("/api/v1/regions/great_barrier_reef/summary")
    for path in (
        "/api/v1/feeds/status.xml", "/api/v1/feeds/other", "/api/v1/export/regions/a/b.csv",
        "/api/v1/export/all.tar", "/api/v1/export/regions/x.csv/extra", "/api/v1/regions",
        "/api/v1/regions/great_barrier_reef", "/api/v1/admin/data-sources", "/api/v1/alerts/subscribe",
        "/api/v1/funding/rounds/r1/contribute", "/api/v1/export/regions/gbr.csv.exe/x",
    ):
        assert not is_public_path(path), path


def test_open_data_paths_allow_any_origin_without_credentials(client) -> None:
    for path in PUBLIC_PATHS:
        res = client.get(path, headers={"Origin": STRANGER})
        assert res.status_code == 200, path
        assert res.headers["access-control-allow-origin"] == "*", path
        assert "access-control-allow-credentials" not in res.headers, path
        assert res.headers["access-control-expose-headers"] == "Content-Disposition, Link", path
        pre = client.options(path, headers={"Origin": STRANGER, "Access-Control-Request-Method": "GET"})
        assert pre.status_code == 200 and pre.headers["access-control-allow-origin"] == "*", path
        bad = client.options(path, headers={"Origin": STRANGER, "Access-Control-Request-Method": "POST"})
        assert bad.status_code == 400, path
        post = client.post(path, headers={"Origin": STRANGER})
        assert post.status_code == 405 and "access-control-allow-origin" not in post.headers, path


def test_other_routes_keep_the_allow_list(client) -> None:
    for path in ("/api/v1/regions", "/api/v1/regions/great_barrier_reef", "/api/v1/triage"):
        stranger = client.get(path, headers={"Origin": STRANGER})
        assert stranger.status_code == 200
        assert "access-control-allow-origin" not in stranger.headers, path
        allowed = client.get(path, headers={"Origin": ALLOWED})
        assert allowed.headers["access-control-allow-origin"] == ALLOWED
        assert allowed.headers["access-control-allow-credentials"] == "true"
    pre = client.options(
        "/api/v1/alerts/subscribe", headers={"Origin": STRANGER, "Access-Control-Request-Method": "POST"}
    )
    assert pre.headers.get("access-control-allow-origin") != "*"
    # The widget summary is unchanged: "*" and no expose header.
    summary = client.get("/api/v1/regions/great_barrier_reef/summary", headers={"Origin": STRANGER})
    assert summary.headers["access-control-allow-origin"] == "*"
    assert "access-control-expose-headers" not in summary.headers
