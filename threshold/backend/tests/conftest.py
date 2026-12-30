"""Test setup: temp SQLite, no external credentials, and no network at all.

Environment variables are set before any app module is imported, because
config.settings is read once at import time.
"""
from __future__ import annotations

import os
import socket
import sys
import tempfile
from pathlib import Path

import pytest

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

_TMP_DIR = tempfile.mkdtemp(prefix="threshold-tests-")
os.environ["DATABASE_URL"] = f"sqlite:///{Path(_TMP_DIR, 'test.db').as_posix()}"

# Empty strings override anything in a developer's threshold/.env file.
for _var in (
    "GEMINI_API_KEY", "GOOGLE_MAPS_API_KEY", "ORTHOGONAL_API_KEY", "ELEVENLABS_API_KEY",
    "STRIPE_SECRET_KEY", "STRIPE_PUBLISHABLE_KEY", "STRIPE_WEBHOOK_SECRET",
    "SNOWFLAKE_ACCOUNT", "SNOWFLAKE_USER", "SNOWFLAKE_PASSWORD", "SNOWFLAKE_WAREHOUSE",
    "SOLANA_KEYPAIR", "SOLANA_PROGRAM_ID", "ADMIN_TOKEN", "CORS_ORIGINS", "CHARITY_WALLETS",
):
    os.environ[_var] = ""
os.environ["SOLANA_AUTO_AIRDROP"] = "0"
os.environ["DEMO_MODE"] = "true"
os.environ["CONTRIBUTE_RATE_LIMIT"] = "5"
os.environ["TRUST_PROXY"] = "0"
# Real-data ingestion: never at startup in tests, no GDELT politeness delay,
# keep all fixture history, and an empty snapshot folder.
os.environ["INGEST_ON_STARTUP"] = "false"
os.environ["INGEST_GDELT_DELAY_S"] = "0"
os.environ["INGEST_HISTORY_DAYS"] = "36500"
os.environ["SNAPSHOT_DIR"] = str(Path(_TMP_DIR, "snapshot"))
os.environ["CRW_STATIONS"] = ""

FIXTURES = Path(__file__).resolve().parent / "fixtures"

_REAL_CONNECT = socket.socket.connect


def _blocked_connect(self, address):  # pragma: no cover - only hit on a leak
    raise RuntimeError(f"Network access is disabled in tests (attempted {address!r})")


@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    """Block sockets and stub every outbound service the routers call."""
    monkeypatch.setattr(socket.socket, "connect", _blocked_connect)

    import routers.risk_assessment as risk
    import services.elevenlabs_service as eleven
    import services.gemini_service as gemini
    import services.nyne_service as nyne
    import services.openmart_service as openmart
    from services.solana_service import solana_service

    async def fake_geocode(lat, lon):
        return {"region_name": "Test County", "country": "Testland", "admin_level": "county", "is_ocean": False}

    async def fake_weather(lat, lon):
        return {"rainfall_mm_last_48h": 60.0, "soil_moisture_pct": 0.5, "wind_speed_gust_ms": 5.0, "temperature_c": 22.0}

    async def fake_headlines(region_name, disaster_type, max_records=5):
        return []

    async def ortho_offline(*args, **kwargs):
        raise RuntimeError("orthogonal offline in tests")

    async def eleven_offline(text, cache_key):
        raise ValueError("ELEVENLABS_API_KEY is not configured.")

    def rpc_offline(call):
        raise RuntimeError("solana RPC offline in tests")

    monkeypatch.setattr(risk, "reverse_geocode", fake_geocode)
    monkeypatch.setattr(risk, "get_weather", fake_weather)
    monkeypatch.setattr(risk, "get_headlines", fake_headlines)
    monkeypatch.setattr(openmart, "ortho_post", ortho_offline)
    monkeypatch.setattr(nyne, "ortho_post", ortho_offline)
    monkeypatch.setattr(gemini, "gemini_enabled", lambda: False)
    monkeypatch.setattr(eleven, "generate_audio", eleven_offline)
    monkeypatch.setattr(solana_service, "_rpc", rpc_offline)

    # Each test starts with an empty contribution rate-limit window.
    from rate_limit import contribute_limiter

    contribute_limiter.reset()
    yield
    contribute_limiter.reset()


def fixture_handler(request):
    """httpx.MockTransport handler serving each source's fixture by URL.

    - CRW: every station gets crw_vs_station.txt except "west_papua" (404)
    - GDELT: Mekong artlist answers GDELT's plain-text error; artlist dates are
      moved to today so the news feed's 30-day window keeps them
    - ProPublica: EINs in propublica_orgs.json, 404 for the rest
    """
    import json
    from datetime import date, timedelta

    import httpx

    host, path = request.url.host, request.url.path
    if host == "coralreefwatch.noaa.gov":
        if "west_papua" in path:
            return httpx.Response(404, text="Not Found")
        return httpx.Response(200, text=(FIXTURES / "crw_vs_station.txt").read_text())
    if host == "marine-api.open-meteo.com":
        return httpx.Response(200, json=json.loads((FIXTURES / "open_meteo_marine.json").read_text()))
    if host == "gml.noaa.gov":
        return httpx.Response(200, text=(FIXTURES / "co2_daily_mlo.csv").read_text())
    if host == "api.gdeltproject.org":
        mode = request.url.params.get("mode")
        query = request.url.params.get("query", "")
        if mode == "artlist":
            if "Mekong" in query:
                return httpx.Response(200, text=(FIXTURES / "gdelt_error.txt").read_text())
            payload = json.loads((FIXTURES / "gdelt_artlist.json").read_text())
            for i, art in enumerate(payload["articles"]):
                art["seendate"] = f"{date.today() - timedelta(days=i):%Y%m%d}T090000Z"
            return httpx.Response(200, json=payload)
        return httpx.Response(200, text=(FIXTURES / f"gdelt_{mode}.json").read_text())
    if host == "projects.propublica.org":
        ein = path.rsplit("/", 1)[-1].removesuffix(".json")
        orgs = json.loads((FIXTURES / "propublica_orgs.json").read_text())
        if ein in orgs:
            return httpx.Response(200, json=orgs[ein])
        return httpx.Response(404, json={"error": "not found"})
    if host == "coastwatch.pfeg.noaa.gov":
        # ERDDAP's answer for an empty query. Ocean-chemistry tests serve real
        # fixture tables through ocean_fixture_handler instead.
        return httpx.Response(404, text=ERDDAP_NO_RESULTS)
    raise AssertionError(f"unexpected outbound request in tests: {request.url}")


ERDDAP_NO_RESULTS = (
    'Error {\n    code=404;\n    message="Not Found: Your query produced no matching results. '
    '(nRows = 0)";\n}\n'
)


def ocean_fixture_handler(request):
    """fixture_handler plus ERDDAP tables: chlorophyll for the Great Barrier
    Reef and California Current boxes, CalCOFI bottles for California."""
    import httpx

    if request.url.host == "coastwatch.pfeg.noaa.gov":
        from urllib.parse import unquote

        path, query = request.url.path, unquote(request.url.query.decode("ascii"))
        if "/griddap/" in path:
            if "(-18.45):1:(-17.95)" in query:
                return httpx.Response(200, text=(FIXTURES / "erddap_chl_griddap.csv").read_text())
            if "(33.75):1:(34.25)" in query:
                return httpx.Response(200, text=(FIXTURES / "erddap_chl_griddap.csv").read_text())
            return httpx.Response(404, text=ERDDAP_NO_RESULTS)
        if "/tabledap/" in path:
            return httpx.Response(200, text=(FIXTURES / "calcofi_bottle_tabledap.csv").read_text())
    return fixture_handler(request)


def ocean_fixture_http_client():
    import httpx

    return httpx.Client(transport=httpx.MockTransport(ocean_fixture_handler), headers={"User-Agent": "threshold-ingest/1.0"})


def fixture_http_client():
    import httpx

    return httpx.Client(transport=httpx.MockTransport(fixture_handler), headers={"User-Agent": "threshold-ingest/1.0"})


@pytest.fixture(scope="session")
def client():
    """App started on an empty DB, then filled by the real ingestion pipeline
    from the fixtures above (mocked HTTP, no network)."""
    from fastapi.testclient import TestClient
    from sqlalchemy import text

    from database import engine
    from ingest.runner import run_ingestion
    from main import app

    with TestClient(app) as test_client:
        with fixture_http_client() as http:
            run_ingestion(engine, client=http, sleep=lambda _s: None)
        # Test-only rows for funding-flow tests: a closed round, and money in two
        # rounds so tranches can be disbursed. Not part of the app's data.
        with engine.begin() as conn:
            conn.execute(text(
                "INSERT INTO funding_rounds (id, region_id, title, target_amount, raised_amount, status, deadline,"
                " cost_multiplier, partner_ein) VALUES ('round_baltic_sea_2025', 'baltic_sea', 'Closed test round',"
                " 1000, 1000, 'closed', '2025-01-01', NULL, NULL) ON CONFLICT (id) DO NOTHING"
            ))
            conn.execute(text(
                "UPDATE funding_rounds SET raised_amount = 50000 WHERE id IN ('round_arabian_sea', 'round_coral_triangle')"
            ))
        yield test_client


@pytest.fixture
def admin_token(monkeypatch):
    from config import settings

    monkeypatch.setattr(settings, "admin_token", "test-admin-token")
    return "test-admin-token"
