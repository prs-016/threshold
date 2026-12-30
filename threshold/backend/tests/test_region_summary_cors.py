"""GET /api/v1/regions/{id}/summary: widget fields, caching, and CORS open to any
origin for that one path only. Every other route keeps the CORS_ORIGINS allow-list."""
from __future__ import annotations

import pytest

from public_cors import is_public_summary_path

ALLOWED = "http://localhost:3000"  # in DEFAULT_CORS_ORIGINS (CORS_ORIGINS is empty in tests)
STRANGER = "https://ngo.example.org"
WIDGET_FIELDS = {"id", "name", "threshold_proximity_score", "alert_level", "data_coverage", "data_as_of"}


def test_summary_returns_exactly_the_widget_fields(client) -> None:
    res = client.get("/api/v1/regions/great_barrier_reef/summary")
    assert res.status_code == 200
    body = res.json()
    assert set(body) == WIDGET_FIELDS
    detail = client.get("/api/v1/regions/great_barrier_reef").json()
    for key in WIDGET_FIELDS:
        assert body[key] == detail[key], key
    assert res.headers["cache-control"] == "public, max-age=300"


def test_summary_keeps_nulls_for_a_region_without_data(client) -> None:
    regions = client.get("/api/v1/regions").json()
    no_data = [r for r in regions if r["threshold_proximity_score"] is None]
    if not no_data:
        pytest.skip("every fixture region has measured data")
    body = client.get(f"/api/v1/regions/{no_data[0]['id']}/summary").json()
    assert body["threshold_proximity_score"] is None
    assert body["alert_level"] == no_data[0]["alert_level"]


def test_summary_unknown_region_404(client) -> None:
    res = client.get("/api/v1/regions/atlantis/summary")
    assert res.status_code == 404
    assert res.json()["detail"] == "Region not found"


def test_summary_allows_any_origin_without_credentials(client) -> None:
    res = client.get("/api/v1/regions/great_barrier_reef/summary", headers={"Origin": STRANGER})
    assert res.status_code == 200
    assert res.headers["access-control-allow-origin"] == "*"
    assert "access-control-allow-credentials" not in res.headers
    # Even a configured origin gets "*" (never a reflected origin plus credentials).
    res = client.get("/api/v1/regions/great_barrier_reef/summary", headers={"Origin": ALLOWED})
    assert res.headers["access-control-allow-origin"] == "*"
    assert "access-control-allow-credentials" not in res.headers


def test_summary_preflight_get_only(client) -> None:
    ok = client.options(
        "/api/v1/regions/great_barrier_reef/summary",
        headers={"Origin": STRANGER, "Access-Control-Request-Method": "GET"},
    )
    assert ok.status_code == 200
    assert ok.headers["access-control-allow-origin"] == "*"
    assert ok.headers["access-control-allow-methods"] == "GET, HEAD"
    assert "access-control-allow-credentials" not in ok.headers

    bad = client.options(
        "/api/v1/regions/great_barrier_reef/summary",
        headers={"Origin": STRANGER, "Access-Control-Request-Method": "POST"},
    )
    assert bad.status_code == 400

    bad_header = client.options(
        "/api/v1/regions/great_barrier_reef/summary",
        headers={"Origin": STRANGER, "Access-Control-Request-Method": "GET", "Access-Control-Request-Headers": "x-admin-token"},
    )
    assert bad_header.status_code == 400


def test_summary_rejects_writes(client) -> None:
    res = client.post("/api/v1/regions/great_barrier_reef/summary", headers={"Origin": STRANGER})
    assert res.status_code == 405
    assert "access-control-allow-origin" not in res.headers


@pytest.mark.parametrize(
    "path",
    [
        "/api/v1/regions",
        "/api/v1/regions/great_barrier_reef",
        "/api/v1/regions/great_barrier_reef/score",
        "/api/v1/regions/great_barrier_reef/stress-signals",
        "/api/v1/funding/rounds",
        "/health",
    ],
)
def test_other_routes_keep_the_allow_list(client, path) -> None:
    stranger = client.get(path, headers={"Origin": STRANGER})
    assert stranger.status_code == 200
    assert "access-control-allow-origin" not in stranger.headers

    allowed = client.get(path, headers={"Origin": ALLOWED})
    assert allowed.headers["access-control-allow-origin"] == ALLOWED
    assert allowed.headers["access-control-allow-credentials"] == "true"


def test_other_routes_preflight_still_rejects_strangers(client) -> None:
    res = client.options(
        "/api/v1/funding/rounds/round_great_barrier_reef/contribute",
        headers={"Origin": STRANGER, "Access-Control-Request-Method": "POST"},
    )
    assert res.status_code == 400
    assert res.headers.get("access-control-allow-origin") != "*"

    ok = client.options(
        "/api/v1/funding/rounds/round_great_barrier_reef/contribute",
        headers={"Origin": ALLOWED, "Access-Control-Request-Method": "POST"},
    )
    assert ok.status_code == 200
    assert ok.headers["access-control-allow-origin"] == ALLOWED


@pytest.mark.parametrize(
    ("path", "expected"),
    [
        ("/api/v1/regions/great_barrier_reef/summary", True),
        ("/api/v1/regions/great_barrier_reef/summary/", True),
        ("/api/v1/regions/summary", False),
        ("/api/v1/regions/a/b/summary", False),
        ("/api/v1/regions/great_barrier_reef/summary/extra", False),
        ("/api/v1/regions/great_barrier_reef", False),
        ("/api/v1/funding/rounds/x/summary", False),
    ],
)
def test_public_path_matcher(path, expected) -> None:
    assert is_public_summary_path(path) is expected
