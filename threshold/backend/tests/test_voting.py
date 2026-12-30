"""Donor voting: wallet signatures (keys generated here with solders), single-use
nonces, expiry, donation weights, closed proposals, VOTING_REQUIRE_DONATION and
admin auth. No network: nothing here touches the chain.
"""
from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone

import pytest
from solders.keypair import Keypair
from sqlalchemy import text

from config import settings
from database import engine
from services import voting as svc

ROUND = "round_great_barrier_reef"


@pytest.fixture(autouse=True)
def _fresh_limits_and_rows():
    from routers.voting import nonce_limiter

    nonce_limiter.reset()
    created_refs: list[str] = []
    yield created_refs
    nonce_limiter.reset()
    if created_refs:
        with engine.begin() as conn:
            for ref in created_refs:
                conn.execute(text("DELETE FROM solana_pay_donations WHERE reference = :r"), {"r": ref})


def _iso(dt: datetime) -> str:
    return svc.iso(dt)


def add_donation(refs: list[str], payer: str, amount: float, *, status: str = "paid", paid_at: datetime | None = None) -> None:
    """A Solana Pay donation row as the status endpoint leaves it after a confirmed transfer."""
    ref = str(Keypair().pubkey())
    refs.append(ref)
    now = datetime.now(timezone.utc)
    paid = (paid_at or now) if status == "paid" else None
    with engine.begin() as conn:
        conn.execute(
            text(
                "INSERT INTO solana_pay_donations (reference, round_id, contribution_id, amount_usd, amount_base_units,"
                " recipient, mint, status, created_at, expires_at, paid_at, tx_signature, payer)"
                " VALUES (:r, :round, :c, :a, :b, :rec, :mint, :s, :t, :e, :p, :sig, :payer)"
            ),
            {
                "r": ref,
                "round": ROUND,
                "c": f"ctb_{uuid.uuid4().hex[:16]}",
                "a": amount,
                "b": int(amount * 1_000_000),
                "rec": str(Keypair().pubkey()),
                "mint": settings.solana_usdc_mint,
                "s": status,
                "t": now.isoformat(),
                "e": (now + timedelta(minutes=30)).isoformat(),
                "p": paid.isoformat() if paid else None,
                "sig": str(Keypair().sign_message(b"tx")) if status == "paid" else None,
                "payer": payer if status == "paid" else None,
            },
        )


def create(client, token, *, options=("Coral Triangle", "Baltic Sea"), minutes=60, opens_in=None):
    now = datetime.now(timezone.utc)
    body = {
        "question": "Which region should the next matching round go to?",
        "options": list(options),
        "closes_at": _iso(now + timedelta(minutes=minutes)),
    }
    if opens_in is not None:
        body["opens_at"] = _iso(now + timedelta(minutes=opens_in))
    resp = client.post("/api/v1/proposals", json=body, headers={"X-Admin-Token": token})
    assert resp.status_code == 201, resp.text
    return resp.json()


def signed_vote(client, proposal_id: str, option_id: str, keypair: Keypair, *, nonce=None, issued=None, tamper=None):
    if nonce is None or issued is None:
        n = client.get("/api/v1/votes/nonce").json()
        nonce = nonce or n["nonce"]
        issued = issued or n["issued"]
    message = svc.build_vote_message(proposal_id, option_id, nonce, issued)
    if tamper:
        message = tamper(message)
    signature = keypair.sign_message(message.encode("utf-8"))
    return {
        "wallet": str(keypair.pubkey()),
        "option_id": option_id,
        "nonce": nonce,
        "issued": issued,
        "signature": str(signature),
    }


def vote(client, proposal_id, payload):
    return client.post(f"/api/v1/proposals/{proposal_id}/vote", json=payload)


# ── pure helpers ─────────────────────────────────────────────────────────────
def test_canonical_message_and_signature_check() -> None:
    kp = Keypair()
    msg = svc.build_vote_message("prop_1", "opt_a", "nonce123", "2026-12-30T10:00:00.000Z")
    assert msg == "THRESHOLD vote\nproposal:prop_1\noption:opt_a\nnonce:nonce123\nissued:2026-12-30T10:00:00.000Z"
    sig = str(kp.sign_message(msg.encode()))
    assert svc.verify_wallet_signature(str(kp.pubkey()), msg, sig) == str(kp.pubkey())
    with pytest.raises(svc.VoteRejected) as bad:
        svc.verify_wallet_signature(str(Keypair().pubkey()), msg, sig)
    assert bad.value.status == 401
    with pytest.raises(svc.VoteRejected) as bad:
        svc.verify_wallet_signature(str(kp.pubkey()), msg.replace("opt_a", "opt_b"), sig)
    assert bad.value.status == 401
    with pytest.raises(svc.VoteRejected) as bad:
        svc.verify_wallet_signature("not-a-key", msg, sig)
    assert bad.value.status == 422
    with pytest.raises(svc.VoteRejected) as bad:
        svc.verify_wallet_signature(str(kp.pubkey()), msg, "abc")
    assert bad.value.status == 422
    with pytest.raises(svc.VoteRejected):
        svc.build_vote_message("prop_1", "opt_a\nproposal:x", "n", "t")


def test_issued_window() -> None:
    now = datetime(2026, 12, 30, 12, 0, tzinfo=timezone.utc)
    svc.check_issued("2026-12-30T11:58:00Z", now)
    with pytest.raises(svc.VoteRejected) as old:
        svc.check_issued("2026-12-30T11:50:00Z", now)
    assert old.value.status == 410
    with pytest.raises(svc.VoteRejected) as future:
        svc.check_issued("2026-12-30T12:05:00Z", now)
    assert future.value.status == 422
    with pytest.raises(svc.VoteRejected):
        svc.check_issued("yesterday", now)


def test_tally_separates_zero_weight_votes() -> None:
    result = svc.tally([("a", "A"), ("b", "B")], [("a", 30.0), ("a", 0.0), ("b", 10.0), ("b", 0.0), ("b", 0.0), ("x", 5)])
    a, b = result
    assert (a.weighted_total, a.weighted_votes, a.zero_weight_votes, a.share) == (30.0, 1, 1, 0.75)
    assert (b.weighted_total, b.weighted_votes, b.zero_weight_votes, b.share) == (10.0, 1, 2, 0.25)
    assert all(t.share is None for t in svc.tally([("a", "A")], [("a", 0.0)]))


# ── admin ────────────────────────────────────────────────────────────────────
def test_admin_token_required(client, monkeypatch) -> None:
    body = {"question": "Which region next?", "options": ["A", "B"], "closes_at": _iso(datetime.now(timezone.utc) + timedelta(hours=1))}
    monkeypatch.setattr(settings, "admin_token", "")
    assert client.post("/api/v1/proposals", json=body).status_code == 403  # closed when unset
    monkeypatch.setattr(settings, "admin_token", "right")
    assert client.post("/api/v1/proposals", json=body).status_code == 403
    assert client.post("/api/v1/proposals", json=body, headers={"X-Admin-Token": "wrong"}).status_code == 403
    assert client.post("/api/v1/proposals", json=body, headers={"X-Admin-Token": "right"}).status_code == 201
    assert client.post("/api/v1/proposals/prop_x/close").status_code == 403


def test_create_validation(client, admin_token) -> None:
    h = {"X-Admin-Token": admin_token}
    soon = _iso(datetime.now(timezone.utc) + timedelta(hours=1))
    past = _iso(datetime.now(timezone.utc) - timedelta(hours=1))
    q = "Which region next?"
    assert client.post("/api/v1/proposals", json={"question": q, "options": ["A"], "closes_at": soon}, headers=h).status_code == 422
    assert client.post("/api/v1/proposals", json={"question": q, "options": list("ABCDEFG"), "closes_at": soon}, headers=h).status_code == 422
    assert client.post("/api/v1/proposals", json={"question": q, "options": ["A", "a"], "closes_at": soon}, headers=h).status_code == 422
    assert client.post("/api/v1/proposals", json={"question": q, "options": ["A", "B"], "closes_at": past}, headers=h).status_code == 422
    assert client.post("/api/v1/proposals", json={"question": q, "options": ["A", "B"], "closes_at": "soon"}, headers=h).status_code == 422
    created = create(client, admin_token, options=("A", "B", "C", "D", "E", "F"))
    assert [o["label"] for o in created["options"]] == list("ABCDEF")
    assert created["status"] == "open" and created["total_votes"] == 0
    assert all(o["share"] is None for o in created["options"])


# ── voting ───────────────────────────────────────────────────────────────────
def test_signed_vote_weight_and_replacement(client, admin_token, _fresh_limits_and_rows) -> None:
    refs = _fresh_limits_and_rows
    prop = create(client, admin_token)
    a, b = (o["id"] for o in prop["options"])
    donor, other_donor, newcomer = Keypair(), Keypair(), Keypair()
    add_donation(refs, str(donor.pubkey()), 25.0)
    add_donation(refs, str(donor.pubkey()), 15.5)
    add_donation(refs, str(donor.pubkey()), 100.0, status="pending")  # not confirmed: no weight
    add_donation(refs, str(other_donor.pubkey()), 10.0)

    first = vote(client, prop["id"], signed_vote(client, prop["id"], a, donor))
    assert first.status_code == 200, first.text
    assert first.json()["weight"] == 40.5 and first.json()["replaced"] is False
    assert vote(client, prop["id"], signed_vote(client, prop["id"], b, other_donor)).json()["weight"] == 10.0
    zero = vote(client, prop["id"], signed_vote(client, prop["id"], b, newcomer))
    assert zero.status_code == 200 and zero.json()["weight"] == 0.0

    results = client.get(f"/api/v1/proposals/{prop['id']}/results").json()
    by_id = {o["id"]: o for o in results["options"]}
    assert by_id[a]["weighted_total"] == 40.5 and by_id[a]["weighted_votes"] == 1
    assert by_id[b]["weighted_total"] == 10.0 and by_id[b]["zero_weight_votes"] == 1
    assert results["total_weight"] == 50.5 and results["total_votes"] == 3 and results["zero_weight_votes"] == 1
    assert by_id[a]["share"] == round(40.5 / 50.5, 4)
    wallets = {v["wallet"]: v for v in results["votes"]}
    assert wallets[str(newcomer.pubkey())]["weight"] == 0.0
    # Each stored vote carries its proof: anyone can re-verify it.
    rec = wallets[str(donor.pubkey())]
    assert svc.verify_wallet_signature(rec["wallet"], rec["message"], rec["signature"])
    assert "email" not in str(results).lower()

    # A later signed vote from the same wallet replaces the earlier one.
    again = vote(client, prop["id"], signed_vote(client, prop["id"], b, donor))
    assert again.status_code == 200 and again.json()["replaced"] is True
    results = client.get(f"/api/v1/proposals/{prop['id']}/results").json()
    assert results["total_votes"] == 3
    by_id = {o["id"]: o for o in results["options"]}
    assert by_id[a]["weighted_total"] == 0.0 and by_id[b]["weighted_total"] == 50.5

    listed = {p["id"]: p for p in client.get("/api/v1/proposals").json()}
    assert listed[prop["id"]]["total_weight"] == 50.5 and "votes" not in listed[prop["id"]]


def test_bad_signatures_rejected_without_burning_nonce(client, admin_token) -> None:
    prop = create(client, admin_token)
    a, b = (o["id"] for o in prop["options"])
    kp = Keypair()
    payload = signed_vote(client, prop["id"], a, kp)
    # Signed for option a, submitted for option b.
    assert vote(client, prop["id"], {**payload, "option_id": b}).status_code == 401
    # Someone else's wallet claiming the signature.
    assert vote(client, prop["id"], {**payload, "wallet": str(Keypair().pubkey())}).status_code == 401
    # Signed text that is not the canonical message.
    tampered = signed_vote(client, prop["id"], a, kp, tamper=lambda m: m.replace("THRESHOLD vote", "THRESHOLD v0te"))
    assert vote(client, prop["id"], tampered).status_code == 401
    assert vote(client, prop["id"], {**payload, "signature": "1" * 70}).status_code == 422
    # The nonce survived those failures, so the honest vote still goes through.
    assert vote(client, prop["id"], payload).status_code == 200
    assert vote(client, prop["id"], {**payload, "option_id": "opt_nope"}).status_code == 422


def test_nonce_is_single_use(client, admin_token) -> None:
    prop = create(client, admin_token)
    a = prop["options"][0]["id"]
    kp = Keypair()
    payload = signed_vote(client, prop["id"], a, kp)
    assert vote(client, prop["id"], payload).status_code == 200
    replay = vote(client, prop["id"], payload)
    assert replay.status_code == 409 and "nonce" in replay.json()["detail"]
    # Same nonce signed by another wallet: still used.
    other = signed_vote(client, prop["id"], a, Keypair(), nonce=payload["nonce"], issued=payload["issued"])
    assert vote(client, prop["id"], other).status_code == 409
    made_up = signed_vote(client, prop["id"], a, kp, nonce="never-issued-nonce", issued=payload["issued"])
    assert vote(client, prop["id"], made_up).status_code == 400


def test_expired_nonce_and_stale_issued(client, admin_token) -> None:
    prop = create(client, admin_token)
    a = prop["options"][0]["id"]
    kp = Keypair()
    n = client.get("/api/v1/votes/nonce").json()
    assert set(n) >= {"nonce", "issued", "expires_at", "message_format"}
    assert n["message_format"].startswith("THRESHOLD vote\nproposal:")
    with engine.begin() as conn:  # the nonce's 5 minutes run out
        conn.execute(
            text("UPDATE vote_nonces SET expires_at = :e WHERE nonce = :n"),
            {"e": _iso(datetime.now(timezone.utc) - timedelta(seconds=1)), "n": n["nonce"]},
        )
    expired = vote(client, prop["id"], signed_vote(client, prop["id"], a, kp, nonce=n["nonce"], issued=n["issued"]))
    assert expired.status_code == 410 and "expired" in expired.json()["detail"]
    # A fresh nonce with an old issued time is refused too.
    fresh = client.get("/api/v1/votes/nonce").json()
    old = _iso(datetime.now(timezone.utc) - timedelta(minutes=10))
    assert vote(client, prop["id"], signed_vote(client, prop["id"], a, kp, nonce=fresh["nonce"], issued=old)).status_code == 410


def test_closed_and_upcoming_proposals_refuse_votes(client, admin_token, _fresh_limits_and_rows) -> None:
    refs = _fresh_limits_and_rows
    prop = create(client, admin_token)
    a = prop["options"][0]["id"]
    donor = Keypair()
    add_donation(refs, str(donor.pubkey()), 20.0)
    assert vote(client, prop["id"], signed_vote(client, prop["id"], a, donor)).status_code == 200
    closed = client.post(f"/api/v1/proposals/{prop['id']}/close", headers={"X-Admin-Token": admin_token})
    assert closed.status_code == 200 and closed.json()["status"] == "closed"
    late = vote(client, prop["id"], signed_vote(client, prop["id"], a, Keypair()))
    assert late.status_code == 409 and "closed" in late.json()["detail"]
    # Donations paid after the close do not move a closed result.
    add_donation(refs, str(donor.pubkey()), 500.0, paid_at=datetime.now(timezone.utc) + timedelta(minutes=1))
    assert client.get(f"/api/v1/proposals/{prop['id']}/results").json()["total_weight"] == 20.0

    upcoming = create(client, admin_token, opens_in=30, minutes=90)
    assert upcoming["status"] == "upcoming"
    early = vote(client, upcoming["id"], signed_vote(client, upcoming["id"], upcoming["options"][0]["id"], Keypair()))
    assert early.status_code == 409
    assert client.post("/api/v1/proposals/prop_missing/vote", json=signed_vote(client, "prop_missing", "o", Keypair())).status_code == 404
    assert client.get("/api/v1/proposals/prop_missing/results").status_code == 404


def test_require_donation_setting(client, admin_token, monkeypatch, _fresh_limits_and_rows) -> None:
    refs = _fresh_limits_and_rows
    monkeypatch.setattr(settings, "voting_require_donation", True)
    prop = create(client, admin_token)
    a = prop["options"][0]["id"]
    assert prop["require_donation"] is True
    refused = vote(client, prop["id"], signed_vote(client, prop["id"], a, Keypair()))
    assert refused.status_code == 403
    donor = Keypair()
    add_donation(refs, str(donor.pubkey()), 5.0)
    assert vote(client, prop["id"], signed_vote(client, prop["id"], a, donor)).status_code == 200


def test_nonce_rate_limit(client, monkeypatch) -> None:
    monkeypatch.setattr(settings, "voting_nonce_rate_limit", 2)
    assert client.get("/api/v1/votes/nonce").status_code == 200
    assert client.get("/api/v1/votes/nonce").status_code == 200
    limited = client.get("/api/v1/votes/nonce")
    assert limited.status_code == 429 and "Retry-After" in limited.headers
