"""NGO portal: sign-up with a ProPublica EIN check and a wallet proof, admin review,
public directory, wallet-signed dashboard sessions, donations received, CSV and
payout wallets. No network: ProPublica answers from tests/fixtures through an
httpx.MockTransport and nothing touches the chain.
"""
from __future__ import annotations

import csv
import io
import json
import uuid
from datetime import datetime, timedelta, timezone

import httpx
import pytest
from solders.keypair import Keypair
from solders.pubkey import Pubkey
from solders.signature import Signature
from sqlalchemy import text

from config import settings
from database import engine
from services import ngos as svc
from services import voting
from tests.conftest import fixture_http_client
from tests.test_chain_and_limits import chain  # noqa: F401  (fixture)

WWF_EIN = "52-1693387"  # in tests/fixtures/propublica_orgs.json as WORLD WILDLIFE FUND INC
TNC_EIN = "53-0242652"  # THE NATURE CONSERVANCY
OTHER_EIN = "52-1498708"  # SOME OTHER ORGANIZATION NAME
UNKNOWN_EIN = "11-1111111"  # 404 from the fixture handler
ADMIN = "/api/v1/admin/ngos"


@pytest.fixture(autouse=True)
def _isolated(monkeypatch):
    """ProPublica from fixtures, fresh rate limits, and no NGO rows left behind."""
    from routers.ngos import nonce_limiter, register_limiter

    monkeypatch.setattr(svc, "http_client_factory", fixture_http_client)
    monkeypatch.setattr(settings, "ngo_register_rate_limit", 0)  # test_register_rate_limit turns it on
    nonce_limiter.reset()
    register_limiter.reset()
    made: dict[str, list[str]] = {"rounds": [], "refs": []}
    yield made
    with engine.begin() as conn:
        conn.execute(text("DELETE FROM ngos"))
        for round_id in made["rounds"]:
            conn.execute(text("DELETE FROM solana_transactions WHERE round_id = :r"), {"r": round_id})
            conn.execute(text("DELETE FROM solana_pay_donations WHERE round_id = :r"), {"r": round_id})
            conn.execute(text("DELETE FROM funding_rounds WHERE id = :r"), {"r": round_id})
        for ref in made["refs"]:
            conn.execute(text("DELETE FROM solana_pay_donations WHERE reference = :r"), {"r": ref})
        conn.execute(text("DELETE FROM alert_events WHERE subscription_id LIKE 'test_ngo_%'"))


def _sign(kp: Keypair, message: str) -> str:
    return str(kp.sign_message(message.encode("utf-8")))


def register_payload(client, kp: Keypair, *, ein=WWF_EIN, name="World Wildlife Fund", **overrides) -> dict:
    nonce = client.get("/api/v1/ngos/nonce").json()
    message = svc.build_registration_message(svc.normalize_ein(ein), str(kp.pubkey()), nonce["nonce"], nonce["issued"])
    payload = {
        "legal_name": name,
        "ein": ein,
        "website": "https://www.worldwildlife.org",
        "regions": ["great_barrier_reef", "coral_triangle"],
        "contact_email": "grants@example.org",
        "wallet": str(kp.pubkey()),
        "nonce": nonce["nonce"],
        "issued": nonce["issued"],
        "signature": _sign(kp, message),
    }
    payload.update(overrides)
    return payload


def register(client, kp: Keypair, **kwargs):
    return client.post("/api/v1/ngos/register", json=register_payload(client, kp, **kwargs))


def sign_in(client, kp: Keypair):
    nonce = client.get("/api/v1/ngos/nonce").json()
    message = svc.build_signin_message(str(kp.pubkey()), nonce["nonce"], nonce["issued"])
    return client.post(
        "/api/v1/ngos/session",
        json={"wallet": str(kp.pubkey()), "nonce": nonce["nonce"], "issued": nonce["issued"], "signature": _sign(kp, message)},
    )


def verified_ngo(client, admin_token, kp: Keypair | None = None, **kwargs) -> tuple[Keypair, dict]:
    kp = kp or Keypair()
    resp = register(client, kp, **kwargs)
    assert resp.status_code == 201, resp.text
    ngo = resp.json()["ngo"]
    approved = client.post(f"{ADMIN}/{ngo['id']}/approve", headers={"X-Admin-Token": admin_token})
    assert approved.status_code == 200, approved.text
    return kp, approved.json()


def bearer(token: str) -> dict:
    return {"Authorization": f"Bearer {token}"}


# ── sign-up ──────────────────────────────────────────────────────────────────
def test_nonce_lists_both_message_formats(client) -> None:
    body = client.get("/api/v1/ngos/nonce").json()
    assert body["registration_format"].startswith("THRESHOLD NGO registration\nein:")
    assert body["signin_format"].startswith("THRESHOLD NGO sign-in\nwallet:")
    assert len(body["nonce"]) >= 16


def test_register_checks_ein_and_stores_propublica_fields(client) -> None:
    kp = Keypair()
    resp = register(client, kp, ein="521693387")
    assert resp.status_code == 201, resp.text
    ngo = resp.json()["ngo"]
    assert ngo["status"] == "pending" and ngo["ein_check"] == "matched" and ngo["editable"] is True
    assert ngo["ein"] == WWF_EIN
    assert (ngo["irs_name"], ngo["city"], ngo["state"], ngo["ntee_code"]) == ("WORLD WILDLIFE FUND INC", "Washington", "DC", "C32")
    assert ngo["subsection_code"] == 3
    assert ngo["propublica_url"].endswith("/organizations/521693387")
    assert ngo["contact_email"] == "grants@example.org"
    assert [r["id"] for r in ngo["regions"]] == ["great_barrier_reef", "coral_triangle"]
    assert ngo["regions"][0]["name"] == "Great Barrier Reef"
    # The stored proof re-verifies with the wallet's key.
    proof = ngo["wallet_proof"]
    assert Signature.from_string(proof["signature"]).verify(Pubkey.from_string(ngo["wallet"]), proof["message"].encode())
    # Pending: not public yet.
    assert client.get("/api/v1/ngos").json() == []
    assert client.get(f"/api/v1/ngos/{ngo['id']}").status_code == 404


def test_register_rejections(client) -> None:
    kp = Keypair()
    good = register_payload(client, kp)

    bad_sig = dict(good, signature=_sign(Keypair(), "something else"))
    assert client.post("/api/v1/ngos/register", json=bad_sig).status_code == 401
    # The 401 did not burn the nonce: the same signed payload still goes through.
    assert client.post("/api/v1/ngos/register", json=good).status_code == 201
    # Reusing the nonce for another application is refused.
    again = register_payload(client, Keypair(), ein=TNC_EIN, name="The Nature Conservancy")
    again["nonce"], again["issued"] = good["nonce"], good["issued"]
    other_kp = Keypair()
    again["wallet"] = str(other_kp.pubkey())
    again["signature"] = _sign(other_kp, svc.build_registration_message(TNC_EIN, again["wallet"], good["nonce"], good["issued"]))
    assert client.post("/api/v1/ngos/register", json=again).status_code == 409

    # A pending application does not lock its EIN (anyone can read an EIN on ProPublica).
    second = register(client, Keypair())
    assert second.status_code == 201, second.text
    dup_wallet = register(client, kp, ein=TNC_EIN, name="The Nature Conservancy")
    assert dup_wallet.status_code == 409 and "wallet" in dup_wallet.json()["detail"]

    unknown = register(client, Keypair(), ein=UNKNOWN_EIN, name="Made Up Reef Trust")
    assert unknown.status_code == 422 and "no organisation" in unknown.json()["detail"]
    mismatch = register(client, Keypair(), ein=OTHER_EIN, name="Coral Friends of the Sea")
    assert mismatch.status_code == 422 and "SOME OTHER ORGANIZATION NAME" in mismatch.json()["detail"]

    fresh = Keypair()
    assert register(client, fresh, ein=TNC_EIN, name="The Nature Conservancy", regions=["atlantis"]).status_code == 422
    assert register(client, fresh, ein=TNC_EIN, name="The Nature Conservancy", website="ftp://x.org").status_code == 422
    assert register(client, fresh, ein=TNC_EIN, name="The Nature Conservancy", contact_email="nope").status_code == 422
    short_ein = dict(register_payload(client, fresh, ein=TNC_EIN, name="The Nature Conservancy"), ein="12-345678")
    resp = client.post("/api/v1/ngos/register", json=short_ein)
    assert resp.status_code == 422 and "9 digits" in resp.json()["detail"]


def test_register_rate_limit(client, monkeypatch) -> None:
    monkeypatch.setattr(settings, "ngo_register_rate_limit", 1)
    assert register(client, Keypair(), ein=UNKNOWN_EIN, name="Made Up Reef Trust").status_code == 422
    limited = register(client, Keypair())
    assert limited.status_code == 429 and int(limited.headers["retry-after"]) > 0


def test_register_refuses_a_vote_signature_and_an_old_issued_time(client) -> None:
    kp = Keypair()
    payload = register_payload(client, kp)
    vote_text = voting.build_vote_message("prop_x", "opt_y", payload["nonce"], payload["issued"])
    assert client.post("/api/v1/ngos/register", json=dict(payload, signature=_sign(kp, vote_text))).status_code == 401

    old = voting.iso(datetime.now(timezone.utc) - timedelta(hours=1))
    message = svc.build_registration_message(WWF_EIN, str(kp.pubkey()), payload["nonce"], old)
    resp = client.post("/api/v1/ngos/register", json=dict(payload, issued=old, signature=_sign(kp, message)))
    assert resp.status_code == 410 and "registration" in resp.json()["detail"]


def test_propublica_outage_keeps_application_pending_until_recheck(client, admin_token, monkeypatch) -> None:
    def broken():
        return httpx.Client(transport=httpx.MockTransport(lambda req: httpx.Response(503, text="down")))

    monkeypatch.setattr(svc, "http_client_factory", broken)
    resp = register(client, Keypair())
    assert resp.status_code == 201
    ngo = resp.json()["ngo"]
    assert ngo["ein_check"] == "unavailable" and ngo["irs_name"] is None
    assert "could not be reached" in resp.json()["message"]
    headers = {"X-Admin-Token": admin_token}
    blocked = client.post(f"{ADMIN}/{ngo['id']}/approve", headers=headers)
    assert blocked.status_code == 409 and "matched" in blocked.json()["detail"]

    monkeypatch.setattr(svc, "http_client_factory", fixture_http_client)
    rechecked = client.post(f"{ADMIN}/{ngo['id']}/recheck", headers=headers).json()
    assert rechecked["ein_check"] == "matched" and rechecked["ntee_code"] == "C32"
    assert client.post(f"{ADMIN}/{ngo['id']}/approve", headers=headers).json()["status"] == "verified"


# ── admin review ─────────────────────────────────────────────────────────────
def test_admin_endpoints_need_the_token(client, admin_token) -> None:
    ngo = register(client, Keypair()).json()["ngo"]
    assert client.get(ADMIN).status_code == 403
    assert client.post(f"{ADMIN}/{ngo['id']}/approve", headers={"X-Admin-Token": "wrong"}).status_code == 403
    listed = client.get(ADMIN, headers={"X-Admin-Token": admin_token})
    assert listed.status_code == 200 and listed.headers["cache-control"] == "no-store"
    assert [n["id"] for n in listed.json()] == [ngo["id"]]
    assert client.get(f"{ADMIN}?status=verified", headers={"X-Admin-Token": admin_token}).json() == []
    assert client.post(f"{ADMIN}/ngo_missing/approve", headers={"X-Admin-Token": admin_token}).status_code == 404


def test_status_transitions(client, admin_token) -> None:
    headers = {"X-Admin-Token": admin_token}
    a = register(client, Keypair()).json()["ngo"]
    b = register(client, Keypair(), ein=TNC_EIN, name="The Nature Conservancy").json()["ngo"]

    assert client.post(f"{ADMIN}/{a['id']}/revoke", headers=headers).status_code == 409  # not verified yet
    approved = client.post(f"{ADMIN}/{a['id']}/approve", headers=headers).json()
    assert approved["status"] == "verified" and approved["verified_at"]
    assert client.post(f"{ADMIN}/{a['id']}/approve", headers=headers).status_code == 409
    assert client.post(f"{ADMIN}/{a['id']}/reject", headers=headers).status_code == 409

    rejected = client.post(f"{ADMIN}/{b['id']}/reject", headers=headers, json={"reason": "Not ocean work"}).json()
    assert rejected["status"] == "rejected" and rejected["status_reason"] == "Not ocean work"
    assert rejected["editable"] is False
    # A rejected application frees its EIN for a new one.
    assert register(client, Keypair(), ein=TNC_EIN, name="The Nature Conservancy").status_code == 201

    revoked = client.post(f"{ADMIN}/{a['id']}/revoke", headers=headers, json={"reason": "Wallet compromised"}).json()
    assert revoked["status"] == "revoked" and revoked["verified_at"] is None
    assert client.get(f"/api/v1/ngos/{a['id']}").status_code == 404
    # A revoked EIN stays blocked.
    assert register(client, Keypair()).status_code == 409


# ── directory ────────────────────────────────────────────────────────────────
def test_directory_lists_verified_only_without_contact_email(client, admin_token) -> None:
    _, ngo = verified_ngo(client, admin_token)
    register(client, Keypair(), ein=TNC_EIN, name="The Nature Conservancy", regions=["baltic_sea"])

    listing = client.get("/api/v1/ngos").json()
    assert [n["id"] for n in listing] == [ngo["id"]]
    assert "contact_email" not in listing[0] and "status" not in listing[0]
    assert "grants@example.org" not in json.dumps(listing)
    assert [n["id"] for n in client.get("/api/v1/ngos?region_id=coral_triangle").json()] == [ngo["id"]]
    assert client.get("/api/v1/ngos?region_id=baltic_sea").json() == []

    profile = client.get(f"/api/v1/ngos/{ngo['id']}")
    assert profile.status_code == 200
    body = profile.json()
    assert body["name"] == "World Wildlife Fund" and body["website"] == "https://www.worldwildlife.org"
    assert "contact_email" not in body and "grants@example.org" not in profile.text


# ── sessions and the dashboard ───────────────────────────────────────────────
def test_sign_in_and_session_checks(client, admin_token, monkeypatch) -> None:
    kp = Keypair()
    register(client, kp)
    assert sign_in(client, Keypair()).status_code == 404  # no NGO with that wallet

    resp = sign_in(client, kp)
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["token_type"] == "bearer" and body["ngo"]["status"] == "pending"
    token = body["token"]
    me = client.get("/api/v1/ngos/me", headers=bearer(token))
    assert me.status_code == 200 and me.json()["contact_email"] == "grants@example.org"
    assert me.headers["cache-control"] == "no-store"

    assert client.get("/api/v1/ngos/me").status_code == 401
    assert client.get("/api/v1/ngos/me", headers=bearer("v1.abc.def")).status_code == 401
    head, claims, mac = token.split(".")
    forged = json.loads(svc._unb64(claims))
    forged["ngo"] = "ngo_someone_else"
    forged_body = svc._b64(json.dumps(forged).encode())
    assert client.get("/api/v1/ngos/me", headers=bearer(f"{head}.{forged_body}.{mac}")).status_code == 401
    # A token signed with another key is refused.
    monkeypatch.setattr(settings, "ngo_session_secret", "another-key")
    assert client.get("/api/v1/ngos/me", headers=bearer(token)).status_code == 401


def test_session_token_expiry_and_secret() -> None:
    now = datetime.now(timezone.utc)
    token, expires = svc.issue_session_token("ngo_abc", "wallet123", now)
    assert voting.parse_utc(expires) > now
    assert svc.read_session_token(token, now)["ngo"] == "ngo_abc"
    later = now + timedelta(minutes=settings.ngo_session_ttl_minutes, seconds=1)
    with pytest.raises(svc.NgoError) as err:
        svc.read_session_token(token, later)
    assert err.value.status == 401 and "expired" in err.value.detail


def test_edit_profile(client, admin_token) -> None:
    kp = Keypair()
    ngo = register(client, kp).json()["ngo"]
    token = sign_in(client, kp).json()["token"]
    resp = client.patch(
        "/api/v1/ngos/me",
        headers=bearer(token),
        json={"description": "Reef restoration in the Coral Triangle.", "regions": ["coral_triangle", "bengal_bay"]},
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["description"] == "Reef restoration in the Coral Triangle."
    assert [r["id"] for r in body["regions"]] == ["coral_triangle", "bengal_bay"]
    assert body["website"] == "https://www.worldwildlife.org"  # untouched
    assert client.patch("/api/v1/ngos/me", headers=bearer(token), json={"website": "not a url"}).status_code == 422
    assert client.patch("/api/v1/ngos/me", headers=bearer(token), json={"regions": []}).status_code == 422
    assert client.patch("/api/v1/ngos/me", headers=bearer(token), json={"description": ""}).json()["description"] is None
    assert client.patch("/api/v1/ngos/me", json={"description": "x"}).status_code == 401

    client.post(f"{ADMIN}/{ngo['id']}/reject", headers={"X-Admin-Token": admin_token})
    assert client.patch("/api/v1/ngos/me", headers=bearer(token), json={"description": "x"}).status_code == 409


def _partner_round(made, region_id: str, ein: str) -> str:
    round_id = f"round_ngo_test_{uuid.uuid4().hex[:8]}"
    made["rounds"].append(round_id)
    deadline = (datetime.now(timezone.utc) + timedelta(days=60)).date().isoformat()
    with engine.begin() as conn:
        conn.execute(
            text(
                "INSERT INTO funding_rounds (id, region_id, title, target_amount, raised_amount, status, deadline, partner_ein)"
                " VALUES (:id, :r, 'NGO test round', 1000, 0, 'active', :d, :ein)"
            ),
            {"id": round_id, "r": region_id, "d": deadline, "ein": ein},
        )
    return round_id


def _solana_pay_paid(made, round_id: str, recipient: str, amount: float, *, ledger_rows: bool) -> tuple[str, str]:
    """A paid Solana Pay donation as the status endpoint leaves it (optionally with its two ledger rows)."""
    reference = str(Keypair().pubkey())
    made["refs"].append(reference)
    contribution_id = f"ctb_{uuid.uuid4().hex[:16]}"
    transfer_sig = str(Keypair().sign_message(b"transfer"))
    record_hash = f"mock_{uuid.uuid4().hex}"
    now = datetime.now(timezone.utc).isoformat()
    with engine.begin() as conn:
        conn.execute(
            text(
                "INSERT INTO solana_pay_donations (reference, round_id, contribution_id, amount_usd, amount_base_units,"
                " recipient, mint, status, created_at, expires_at, paid_at, tx_signature, payer, record_tx_hash, record_type)"
                " VALUES (:ref, :round, :c, :a, :b, :rec, :mint, 'paid', :t, :t, :t, :sig, :payer, :rh, 'mock')"
            ),
            {
                "ref": reference, "round": round_id, "c": contribution_id, "a": amount, "b": int(amount * 1_000_000),
                "rec": recipient, "mint": settings.solana_usdc_mint, "t": now, "sig": transfer_sig,
                "payer": str(Keypair().pubkey()), "rh": record_hash,
            },
        )
        if ledger_rows:
            rows = (
                (transfer_sig, json.dumps({"app": "threshold", "kind": "solana_pay", "contribution_id": contribution_id}), "solana_pay", "on_chain"),
                (record_hash, json.dumps({"app": "threshold", "kind": "contribution", "contribution_id": contribution_id, "payment_tx": transfer_sig}), "mock", "mock"),
            )
            for tx_hash, memo, record_type, status in rows:
                conn.execute(
                    text(
                        "INSERT INTO solana_transactions (tx_hash, from_wallet, to_wallet, amount_usdc, memo, round_id, tranche,"
                        " timestamp, status, record_type) VALUES (:h, 'payer', :to, :a, :m, :r, 0, :t, :s, :rt)"
                    ),
                    {"h": tx_hash, "to": recipient, "a": amount, "m": memo, "r": round_id, "t": now, "s": status, "rt": record_type},
                )
    return contribution_id, transfer_sig


def test_dashboard_donations_totals_regions_alerts_and_csv(client, admin_token, _isolated, monkeypatch) -> None:
    made = _isolated
    # The seed names WWF as partner of round_baltic_sea, where other tests contribute;
    # set those rounds aside so the totals below are exact.
    with engine.begin() as conn:
        seeded = [r[0] for r in conn.execute(text("SELECT id FROM funding_rounds WHERE partner_ein = :e"), {"e": WWF_EIN})]
        conn.execute(text("UPDATE funding_rounds SET partner_ein = NULL WHERE partner_ein = :e"), {"e": WWF_EIN})
    try:
        _dashboard_checks(client, admin_token, made)
    finally:
        with engine.begin() as conn:
            for round_id in seeded:
                conn.execute(text("UPDATE funding_rounds SET partner_ein = :e WHERE id = :r"), {"e": WWF_EIN, "r": round_id})


def _dashboard_checks(client, admin_token, made) -> None:
    kp, ngo = verified_ngo(client, admin_token)
    gbr_round = _partner_round(made, "great_barrier_reef", WWF_EIN)
    ct_round = _partner_round(made, "coral_triangle", "521693387")  # the EIN without its dash still matches
    unrelated = _partner_round(made, "baltic_sea", TNC_EIN)

    # Round contributions (demo mode: recorded in the ledger, no real payment).
    c1 = client.post(f"/api/v1/funding/rounds/{gbr_round}/contribute", json={"amount_usd": 12.5}).json()
    client.post(f"/api/v1/funding/rounds/{unrelated}/contribute", json={"amount_usd": 99})
    # A Solana Pay donation to a partner round: two ledger rows, one donation.
    sp_id, sp_sig = _solana_pay_paid(made, ct_round, "SomeOtherRecipient1111111111111111111111111", 7.25, ledger_rows=True)
    # A Solana Pay donation sent straight to the NGO's wallet for a round it does not partner.
    direct_id, _ = _solana_pay_paid(made, unrelated, ngo["wallet"], 3, ledger_rows=False)

    with engine.begin() as conn:
        old_level = conn.execute(text("SELECT alert_level FROM regions WHERE id = 'coral_triangle'")).scalar()
        conn.execute(text("UPDATE regions SET alert_level = 'critical' WHERE id = 'coral_triangle'"))
        conn.execute(
            text(
                "INSERT INTO alert_events (id, subscription_id, region_id, channel, score, previous_score, threshold, status, created_at)"
                " VALUES (:id, 'test_ngo_sub', 'great_barrier_reef', 'webhook', 7.4, 6.8, 7.0, 'would_send', :t)"
            ),
            {"id": f"evt_{uuid.uuid4().hex[:8]}", "t": datetime.now(timezone.utc).isoformat()},
        )
    token = sign_in(client, kp).json()["token"]
    try:
        resp = client.get("/api/v1/ngos/me/dashboard", headers=bearer(token))
    finally:
        with engine.begin() as conn:
            conn.execute(text("UPDATE regions SET alert_level = :a WHERE id = 'coral_triangle'"), {"a": old_level})
    assert resp.status_code == 200, resp.text
    assert resp.headers["cache-control"] == "no-store"
    body = resp.json()
    assert body["payout_wallet_active"] is True
    by_id = {d["receipt_id"]: d for d in body["donations"]}
    assert set(by_id) == {c1["contribution_id"], sp_id, direct_id}
    assert by_id[c1["contribution_id"]]["kind"] == "round_contribution"
    assert by_id[c1["contribution_id"]]["region_id"] == "great_barrier_reef"
    assert by_id[sp_id]["kind"] == "solana_pay" and by_id[sp_id]["payment_tx"] == sp_sig
    assert by_id[sp_id]["record_type"] == "mock" and by_id[sp_id]["via"] == "partner_round"
    assert by_id[direct_id]["via"] == "direct_wallet" and by_id[direct_id]["region_id"] == "baltic_sea"
    totals = body["totals"]
    assert totals["count"] == 3 and totals["total_usd"] == pytest.approx(22.75)
    assert {g["region_id"]: g["amount_usd"] for g in totals["by_region"]} == {
        "great_barrier_reef": 12.5, "coral_triangle": 7.25, "baltic_sea": 3.0,
    }
    assert [r["id"] for r in body["regions"]] == ["great_barrier_reef", "coral_triangle"]
    alerts = {a["region_id"]: a for a in body["alerts"]}
    assert alerts["coral_triangle"]["alert_level"] == "critical"
    assert alerts["great_barrier_reef"]["last_crossing_score"] == 7.4

    csv_resp = client.get("/api/v1/ngos/me/donations.csv", headers=bearer(token))
    assert csv_resp.status_code == 200
    assert csv_resp.headers["content-type"].startswith("text/csv")
    assert "attachment" in csv_resp.headers["content-disposition"]
    rows = list(csv.DictReader(io.StringIO(csv_resp.text)))
    assert list(rows[0].keys()) == list(svc.CSV_COLUMNS)
    assert {r["receipt_id"] for r in rows} == set(by_id)
    assert {r["receipt_url"] for r in rows} == {f"/receipt/{rid}" for rid in by_id}
    assert client.get("/api/v1/ngos/me/donations.csv").status_code == 401


def test_csv_cells_cannot_run_as_formulas(monkeypatch) -> None:
    monkeypatch.setattr(settings, "public_app_url", "https://threshold.example/")
    out = svc.donations_csv(
        [
            {
                "at": "2026-12-30T00:00:00Z", "kind": "round_contribution", "amount_usd": 5, "round_id": "r1",
                "round_title": "=HYPERLINK(\"x\")", "region_id": "baltic_sea", "region_name": "Baltic Sea",
                "record_type": "mock", "receipt_id": "ctb_1", "tx_hash": "mock_1", "payment_tx": None,
            }
        ]
    )
    row = next(csv.DictReader(io.StringIO(out)))
    assert row["round_title"].startswith("'=")
    assert row["receipt_url"] == "https://threshold.example/receipt/ctb_1"
    assert row["amount_usd"] == "5.00" and row["payment_tx"] == ""


def test_funding_round_partner_can_be_a_verified_ngo(client, admin_token, _isolated) -> None:
    headers = {"X-Admin-Token": admin_token}
    deadline = (datetime.now(timezone.utc) + timedelta(days=60)).date().isoformat()
    # The registry holds "53-0242652"; the dash-free spelling only matches a verified NGO (by digits).
    round_payload = {"region_id": "coral_triangle", "title": "NGO partner round", "target_amount": 5000, "deadline": deadline, "partner_ein": "530242652"}
    assert client.post("/api/v1/fund/rounds", headers=headers, json=round_payload).status_code == 422  # not verified yet
    verified_ngo(client, admin_token, ein=TNC_EIN, name="The Nature Conservancy")
    created = client.post("/api/v1/fund/rounds", headers=headers, json=round_payload)
    assert created.status_code == 201, created.text
    round_id = created.json()["round_id"]
    _isolated["rounds"].append(round_id)
    detail = client.get(f"/api/v1/funding/rounds/{round_id}").json()
    assert detail["partner_ein"] == "530242652" and detail["partner_name"] == "The Nature Conservancy"


# ── payout wallets ───────────────────────────────────────────────────────────
def test_verified_ngo_wallets_become_round_payout_wallets(client, admin_token, chain, _isolated, monkeypatch) -> None:
    headers = {"X-Admin-Token": admin_token}
    _, gbr_ngo = verified_ngo(client, admin_token)  # great_barrier_reef + coral_triangle
    pending_kp = Keypair()
    register(client, pending_kp, ein=TNC_EIN, name="The Nature Conservancy", regions=["great_barrier_reef"])

    from services.ngos import verified_wallets
    from database import SessionLocal

    with SessionLocal() as db:
        assert verified_wallets(db) == [gbr_ngo["wallet"]]
        assert verified_wallets(db, "baltic_sea") == []

    round_id = _partner_round(_isolated, "great_barrier_reef", WWF_EIN)
    body = client.post(f"/api/v1/admin/chain/init-round/{round_id}", headers=headers).json()
    assert body["charity_wallet_source"] == "ngo"
    assert body["charity_wallets"] == [gbr_ngo["wallet"]]  # the pending NGO is not a payout wallet

    env_wallet = str(Keypair().pubkey())
    monkeypatch.setattr(settings, "charity_wallets", env_wallet)
    round_two = _partner_round(_isolated, "great_barrier_reef", WWF_EIN)
    body = client.post(f"/api/v1/admin/chain/init-round/{round_two}", headers=headers).json()
    assert body["charity_wallet_source"] == "env+ngo"
    assert body["charity_wallets"] == [env_wallet, gbr_ngo["wallet"]]

    # Other regions keep CHARITY_WALLETS alone.
    round_three = _partner_round(_isolated, "baltic_sea", TNC_EIN)
    body = client.post(f"/api/v1/admin/chain/init-round/{round_three}", headers=headers).json()
    assert body["charity_wallet_source"] == "env" and body["charity_wallets"] == [env_wallet]


def test_one_verified_ngo_per_ein_and_no_donations_before_approval(client, admin_token) -> None:
    squatter_kp = Keypair()
    squat = register(client, squatter_kp)
    assert squat.status_code == 201, squat.text
    # The squatter's pending application cannot see the EIN's donations.
    token = sign_in(client, squatter_kp).json()["token"]
    dash = client.get("/api/v1/ngos/me/dashboard", headers=bearer(token))
    assert dash.status_code == 200 and dash.json()["donations"] == []
    # The real charity can still apply and be approved...
    _kp, real = verified_ngo(client, admin_token)
    assert real["status"] == "verified"
    # ...and then the EIN is locked: no new application, and the squatter cannot be approved.
    assert register(client, Keypair()).status_code == 409
    again = client.post(f"{ADMIN}/{squat.json()['ngo']['id']}/approve", headers={"X-Admin-Token": admin_token})
    assert again.status_code == 409
