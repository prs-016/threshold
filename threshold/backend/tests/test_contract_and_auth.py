"""API contract (every frontend path answers 200 with no redirect), seed, auth and validation."""
from __future__ import annotations

import pytest
from sqlalchemy import text

# Every GET path the frontend calls (frontend/src/utils/api.js and hooks).
FRONTEND_GET_PATHS = [
    "/api/v1/regions",
    "/api/v1/regions/great_barrier_reef",
    "/api/v1/regions/great_barrier_reef/trajectory",
    "/api/v1/regions/great_barrier_reef/stress-signals",
    "/api/v1/regions/great_barrier_reef/score",
    "/api/v1/regions/bio-overlay",
    "/api/v1/triage",
    "/api/v1/triage?sort_by=funding_gap&order=desc",
    "/api/v1/tsunamis",
    "/api/v1/funding/gap",
    "/api/v1/funding/rounds",
    "/api/v1/funding/rounds/round_great_barrier_reef",
    "/api/v1/funding/impact",
    "/api/v1/news/great_barrier_reef",
    "/api/v1/news/attention-gap",
    "/api/v1/counterfactual/cases",
    "/api/v1/counterfactual/cases/gbr_2016",
    "/api/v1/counterfactual/estimate/great_barrier_reef",
    "/api/v1/charities",
    "/api/v1/charities?region_id=great_barrier_reef",
    "/api/v1/charities/52-1693387",
    "/api/v1/fund/transactions",
    "/api/v1/fund/transparency",
    "/api/v1/admin/data-sources",
    "/api/v1/tour/steps",
    "/api/v1/health",
    "/health",
]

LIST_ROUTES = ["/api/v1/regions", "/api/v1/triage", "/api/v1/tsunamis", "/api/v1/charities"]


@pytest.mark.parametrize("path", FRONTEND_GET_PATHS)
def test_frontend_paths_return_200_without_redirect(client, path) -> None:
    response = client.get(path, follow_redirects=False)
    assert response.status_code == 200, (path, response.status_code, response.text[:200])


@pytest.mark.parametrize("path", LIST_ROUTES)
def test_list_routes_accept_trailing_slash_too(client, path) -> None:
    assert client.get(path, follow_redirects=False).status_code == 200
    assert client.get(path + "/", follow_redirects=False).status_code == 200


def test_every_region_detail_page_works(client) -> None:
    for region in client.get("/api/v1/regions").json():
        rid = region["id"]
        for suffix in ("", "/trajectory", "/stress-signals", "/score"):
            assert client.get(f"/api/v1/regions/{rid}{suffix}").status_code == 200, (rid, suffix)
        assert client.get(f"/api/v1/counterfactual/estimate/{rid}").status_code == 200


# ── seed ────────────────────────────────────────────────────────────────────
def test_seed_present_and_idempotent(client) -> None:
    from database import engine
    from seed import seed

    def counts():
        with engine.connect() as conn:
            return {
                t: conn.execute(text(f"SELECT COUNT(*) FROM {t}")).scalar()
                for t in ("regions", "region_features", "counterfactual_cases", "charity_registry", "media_attention", "news_reports")
            }

    before = counts()
    assert before["regions"] == 8
    assert before["region_features"] >= 8 * 90
    assert before["charity_registry"] >= 1
    assert seed(engine)["regions"] == 0  # second run inserts nothing
    assert counts() == before

    with engine.connect() as conn:
        active = conn.execute(
            text("SELECT COUNT(DISTINCT region_id) FROM funding_rounds WHERE status = 'active'")
        ).scalar()
    assert active == 8


def test_seed_is_deterministic() -> None:
    from datetime import date

    from seed import build_features

    a = build_features("gulf_of_mexico", date(2026, 1, 1))
    b = build_features("gulf_of_mexico", date(2026, 1, 1))
    assert a == b and len(a) == 90


# ── Gemini-free behaviour ──────────────────────────────────────────────────
def test_enrich_returns_200_without_gemini_key(client) -> None:
    response = client.post("/api/v1/risk-assessment/enrich", json={"lat": 25.0, "lon": -90.0})
    assert response.status_code == 200
    body = response.json()
    assert body["charities"] == []
    assert body["headlines"] == []
    assert body["errors"] == {"news": None, "charities": None}


def test_quick_risk_assessment(client) -> None:
    response = client.post("/api/v1/risk-assessment/quick", json={"lat": 25.0, "lon": -90.0})
    assert response.status_code == 200
    assert response.json()["disaster"]["disaster_type"] == "flood"


def test_charity_list_has_no_error_strings_or_invented_eins(client) -> None:
    listed = client.get("/api/v1/charities").json()
    assert listed
    for charity in listed:
        assert "ERROR" not in charity["name"].upper()
        assert not str(charity.get("ein") or "").startswith("GEM-")
        if charity["ein"]:
            assert client.get(f"/api/v1/charities/{charity['ein']}").status_code == 200


def test_gemini_helpers_return_empty_without_key() -> None:
    import asyncio

    from services.gemini_service import search_charities, search_news

    assert asyncio.run(search_news("Gulf of Mexico", "hypoxia")) == []
    assert asyncio.run(search_charities("Gulf of Mexico", "hypoxia")) == []


# ── score endpoint ─────────────────────────────────────────────────────────
def test_score_endpoint_uses_heuristic_without_torch(client) -> None:
    body = client.get("/api/v1/regions/gulf_of_mexico/score").json()
    assert body["method"] == "heuristic"
    assert 0 <= body["threshold_proximity_score"] <= 10
    assert body["window_days"] == 30
    assert body["components"]
    assert client.get("/api/v1/regions/nowhere/score").status_code == 404


def test_score_endpoint_reports_threshold_net_when_loaded(client, monkeypatch) -> None:
    from services.ml_service import model_registry

    monkeypatch.setattr(model_registry, "_threshold_net", object())
    monkeypatch.setattr(model_registry, "_threshold_net_score", lambda window, rid: 6.25)
    body = client.get("/api/v1/regions/baltic_sea/score").json()
    assert body["method"] == "threshold_net"
    assert body["threshold_proximity_score"] == 6.25
    assert body["model_available"] is True


# ── auth ───────────────────────────────────────────────────────────────────
ADMIN_WRITES = [
    ("/api/v1/fund/rounds", {"region_id": "bengal_bay", "title": "Bay of Bengal Rapid Response", "target_amount": 150000, "deadline": "2027-09-01"}),
    ("/api/v1/fund/disburse/round_mekong_delta/1", None),
    ("/api/v1/admin/refresh-data", None),
    ("/api/v1/admin/refresh-data/sync", None),
    ("/api/v1/admin/score-update", None),
    ("/api/v1/admin/score-update/sync", None),
]


@pytest.mark.parametrize("path,body", ADMIN_WRITES)
def test_admin_writes_closed_when_admin_token_unset(client, path, body) -> None:
    assert client.post(path, json=body).status_code == 403
    assert client.post(path, json=body, headers={"X-Admin-Token": "anything"}).status_code == 403


@pytest.mark.parametrize("path,body", ADMIN_WRITES)
def test_admin_writes_reject_wrong_token(client, admin_token, path, body) -> None:
    assert client.post(path, json=body).status_code == 403
    assert client.post(path, json=body, headers={"X-Admin-Token": "wrong"}).status_code == 403


def test_create_round_and_disburse_with_token(client, admin_token) -> None:
    headers = {"X-Admin-Token": admin_token}
    create = client.post(
        "/api/v1/fund/rounds",
        json={"region_id": "bengal_bay", "title": "Bay of Bengal Rapid Response", "target_amount": 150000,
              "deadline": "2027-09-01T00:00:00Z", "partner_ein": "95-1831116"},
        headers=headers,
    )
    assert create.status_code == 201
    new_round = create.json()["round_id"]
    assert client.get(f"/api/v1/funding/rounds/{new_round}").status_code == 200

    # Nothing raised yet -> cannot disburse.
    assert client.post(f"/api/v1/fund/disburse/{new_round}/1", headers=headers).status_code == 400

    # Seeded round with funds: tranches must go in order and only once.
    assert client.post("/api/v1/fund/disburse/round_arabian_sea/2", headers=headers).status_code == 409
    first = client.post("/api/v1/fund/disburse/round_arabian_sea/1", headers=headers)
    assert first.status_code == 200
    assert first.json()["solana_tx"].startswith("mock_")
    assert first.json()["amount_usd"] > 0
    assert client.post("/api/v1/fund/disburse/round_arabian_sea/1", headers=headers).status_code == 409
    assert client.post("/api/v1/fund/disburse/round_arabian_sea/4", headers=headers).status_code == 400
    assert client.post("/api/v1/fund/disburse/no_such_round/1", headers=headers).status_code == 404


def test_create_round_validation(client, admin_token) -> None:
    headers = {"X-Admin-Token": admin_token}
    base = {"region_id": "bengal_bay", "title": "Valid title", "target_amount": 1000, "deadline": "2027-01-01"}
    assert client.post("/api/v1/fund/rounds", json={**base, "region_id": "nope"}, headers=headers).status_code == 404
    assert client.post("/api/v1/fund/rounds", json={**base, "deadline": "soon"}, headers=headers).status_code == 422
    assert client.post("/api/v1/fund/rounds", json={**base, "partner_ein": "00-0000000"}, headers=headers).status_code == 422
    assert client.post("/api/v1/fund/rounds", json={**base, "target_amount": -5}, headers=headers).status_code == 422


def test_admin_score_update_with_token_and_no_gdelt(client, admin_token) -> None:
    response = client.post("/api/v1/admin/score-update/sync", headers={"X-Admin-Token": admin_token})
    assert response.status_code == 200
    result = response.json()["result"]
    assert result["gdelt_available"] is False
    assert result["regions_updated"] == 8
    assert client.post("/api/v1/admin/refresh-data", headers={"X-Admin-Token": admin_token}).status_code == 200


# ── contribution validation ────────────────────────────────────────────────
@pytest.mark.parametrize("amount", [0, -10])
def test_contribute_rejects_non_positive_amounts(client, amount) -> None:
    resp = client.post("/api/v1/funding/rounds/round_baltic_sea/contribute", json={"amount_usd": amount})
    assert resp.status_code == 422


def test_contribute_caps_demo_amount(client) -> None:
    ok = client.post("/api/v1/funding/rounds/round_baltic_sea/contribute", json={"amount_usd": 10000})
    assert ok.status_code == 200
    too_big = client.post("/api/v1/funding/rounds/round_baltic_sea/contribute", json={"amount_usd": 10000.01})
    assert too_big.status_code == 422


def test_contribute_unknown_round_is_404(client) -> None:
    assert client.post("/api/v1/funding/rounds/round_missing/contribute", json={"amount_usd": 5}).status_code == 404


def test_contribute_to_closed_round_is_409(client) -> None:
    assert client.post("/api/v1/funding/rounds/round_baltic_sea_2025/contribute", json={"amount_usd": 5}).status_code == 409


def test_stripe_webhook_disabled_without_secret(client) -> None:
    assert client.post("/api/v1/funding/webhooks/stripe", content=b"{}").status_code == 503


def test_stripe_test_key_creates_payment_intent(client, monkeypatch) -> None:
    """With a test key the API returns a client_secret and does not move raised_amount yet."""
    from config import settings
    import services.stripe_service as stripe_mod

    class FakeIntent:
        id = "pi_test_123"
        status = "requires_payment_method"
        client_secret = "pi_test_123_secret_abc"

    class FakeClient:
        def __init__(self, key):
            assert key.startswith("sk_test_")
            self.v1 = type("V1", (), {"payment_intents": type("PI", (), {"create": staticmethod(lambda params, options=None: FakeIntent())})()})()

    monkeypatch.setattr(settings, "stripe_secret_key", "sk_test_dummy")
    monkeypatch.setattr(stripe_mod.stripe, "StripeClient", FakeClient)
    before = client.get("/api/v1/funding/rounds/round_bengal_bay").json()["raised_amount"]
    resp = client.post("/api/v1/funding/rounds/round_bengal_bay/contribute", json={"amount_usd": 20})
    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "requires_payment"
    assert body["client_secret"] == "pi_test_123_secret_abc"
    assert body["blockchain_hash"] is None
    assert body["raised_amount"] == before


def test_live_stripe_key_is_refused(monkeypatch) -> None:
    from config import settings
    from services.stripe_service import stripe_service

    monkeypatch.setattr(settings, "stripe_secret_key", "sk_live_should_not_be_used")
    assert stripe_service.live_mode_enabled is False


# ── config / solana helpers ────────────────────────────────────────────────
def test_cors_origins_from_env(monkeypatch) -> None:
    from config import DEFAULT_CORS_ORIGINS, Settings

    monkeypatch.setenv("CORS_ORIGINS", "https://a.example, https://b.example/")
    assert Settings().cors_origin_list == ["https://a.example", "https://b.example"]
    monkeypatch.setenv("CORS_ORIGINS", "")
    assert Settings().cors_origin_list == list(DEFAULT_CORS_ORIGINS)


def test_solana_keypair_parsing_and_memo() -> None:
    import json

    from solders.keypair import Keypair

    from services.solana_service import build_memo, parse_keypair

    kp = Keypair()
    assert str(parse_keypair(json.dumps(list(bytes(kp)))).pubkey()) == str(kp.pubkey())
    assert str(parse_keypair(str(kp)).pubkey()) == str(kp.pubkey())
    assert parse_keypair("not a key") is None
    memo = json.loads(build_memo(kind="contribution", round_id="r1", amount_usd=12.345, contribution_id="c1"))
    assert memo == {"amount_usd": 12.35, "app": "threshold", "contribution_id": "c1", "kind": "contribution", "round_id": "r1", "tranche": 0, "v": 1}


def test_no_keypair_file_written() -> None:
    from pathlib import Path

    backend = Path(__file__).resolve().parents[1]
    assert not (backend / "services" / ".solana_key").exists()


def test_stripe_webhook_succeeded_applies_contribution(client, monkeypatch) -> None:
    """A signed payment_intent.succeeded event moves raised_amount once (real stripe parsing, no network)."""
    import json
    import time

    import stripe

    from config import settings
    from database import SessionLocal
    from sqlalchemy import text

    secret = "whsec_unit_test"
    monkeypatch.setattr(settings, "stripe_webhook_secret", secret)
    with SessionLocal() as db:
        db.execute(
            text(
                "INSERT INTO stripe_transactions (payment_intent_id, amount_usd, donor_email_hash, round_id, status, created_at)"
                " VALUES ('pi_webhook_1', 15, NULL, 'round_bengal_bay', 'requires_payment_method', '2026-01-01T00:00:00')"
            )
        )
        db.commit()
    before = client.get("/api/v1/funding/rounds/round_bengal_bay").json()["raised_amount"]
    payload = json.dumps({
        "id": "evt_1", "object": "event", "type": "payment_intent.succeeded",
        "data": {"object": {"id": "pi_webhook_1", "object": "payment_intent", "metadata": {"contribution_id": "ctb_x"}}},
    })
    ts = int(time.time())
    sig = stripe.WebhookSignature._compute_signature(f"{ts}.{payload}", secret)
    headers = {"stripe-signature": f"t={ts},v1={sig}", "content-type": "application/json"}
    resp = client.post("/api/v1/funding/webhooks/stripe", content=payload, headers=headers)
    assert resp.status_code == 200, resp.text
    assert resp.json() == {"received": True, "handled": True}
    # Replaying the same event must not double-count.
    client.post("/api/v1/funding/webhooks/stripe", content=payload, headers=headers)
    after = client.get("/api/v1/funding/rounds/round_bengal_bay").json()["raised_amount"]
    assert after == before + 15


def test_solana_writes_refused_off_devnet(monkeypatch) -> None:
    from solders.keypair import Keypair

    from config import settings
    from services.solana_service import rpc_is_devnet_or_local, solana_service

    assert rpc_is_devnet_or_local("https://api.devnet.solana.com")
    assert rpc_is_devnet_or_local("http://127.0.0.1:8899")
    assert not rpc_is_devnet_or_local("https://api.mainnet-beta.solana.com")
    monkeypatch.setattr(solana_service, "keypair", Keypair())
    monkeypatch.setattr(solana_service, "signer_source", "env")
    monkeypatch.setattr(settings, "solana_rpc_url", "https://api.devnet.solana.com")
    assert solana_service.is_ready is True
    monkeypatch.setattr(settings, "solana_rpc_url", "https://api.mainnet-beta.solana.com")
    assert solana_service.is_ready is False
