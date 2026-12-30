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


@pytest.fixture(scope="session")
def client():
    from fastapi.testclient import TestClient

    from main import app

    with TestClient(app) as test_client:
        yield test_client


@pytest.fixture
def admin_token(monkeypatch):
    from config import settings

    monkeypatch.setattr(settings, "admin_token", "test-admin-token")
    return "test-admin-token"
