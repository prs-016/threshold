"""Sponsor matching pools: pure helpers, the settlement check over getTransaction
fixtures, and the endpoints with the RPC mocked. No network is reached.
"""
from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone

import pytest
from solders.keypair import Keypair
from sqlalchemy import text

from services import matching as svc
from tests.test_chain_and_limits import SIGNER, memo_only  # noqa: F401  (pytest fixture)
from tests.test_solana_pay import FakeRpc, MINT, TREASURY, TX, new_signature

ROUND = "round_great_barrier_reef"
REGION = "great_barrier_reef"
SPONSOR = str(Keypair.from_seed(bytes([31] * 32)).pubkey())
NGO = str(Keypair.from_seed(bytes([32] * 32)).pubkey())


def _iso(delta: timedelta = timedelta()) -> str:
    return (datetime.now(timezone.utc) + delta).isoformat()


# ── pure helpers ─────────────────────────────────────────────────────────────
@pytest.mark.parametrize("value, expected", [(1, 1.0), (2.5, 2.5), ("2", 2.0), ("2:1", 2.0), ("1:2", 0.5), (" 3:1 ", 3.0)])
def test_parse_ratio(value, expected) -> None:
    assert svc.parse_ratio(value) == expected


@pytest.mark.parametrize("value", [0, -1, 11, "abc", "2:0", "x:1", True, float("nan"), None])
def test_parse_ratio_rejects(value) -> None:
    with pytest.raises(ValueError):
        svc.parse_ratio(value)


def test_ratio_label() -> None:
    assert svc.ratio_label(1.0) == "1:1" and svc.ratio_label(2) == "2:1" and svc.ratio_label(1.5) == "1.5:1"


@pytest.mark.parametrize(
    "donation, ratio, remaining, expected",
    [(10, 1, 100, 10.0), (10, 2, 100, 20.0), (10, 2, 15, 15.0), (10, 1, 0, 0.0), (0.33, 1.5, 100, 0.5), (10, 1, 7.999, 7.99)],
)
def test_match_amount(donation, ratio, remaining, expected) -> None:
    assert svc.match_amount(donation, ratio, remaining) == expected


def test_pool_phase() -> None:
    now = datetime(2027, 1, 10, tzinfo=timezone.utc)
    base = dict(starts_at="2027-01-01T00:00:00+00:00", ends_at="2027-02-01T00:00:00+00:00", cap_usd=100, now=now)
    assert svc.pool_phase(status="open", matched_usd=0, **base) == "active"
    assert svc.pool_phase(status="open", matched_usd=100, **base) == "cap_reached"
    assert svc.pool_phase(status="closed", matched_usd=0, **base) == "closed"
    assert svc.pool_phase(status="settled", matched_usd=0, **base) == "settled"
    assert svc.pool_phase(status="open", **{**base, "now": datetime(2026, 12, 1, tzinfo=timezone.utc)}) == "upcoming"
    assert svc.pool_phase(status="open", **{**base, "now": datetime(2027, 2, 1, tzinfo=timezone.utc)}) == "ended"


def test_in_window_honours_close() -> None:
    starts, ends = "2027-01-01T00:00:00+00:00", "2027-02-01T00:00:00+00:00"
    assert svc.in_window("2027-01-05T10:00:00.123456+00:00", starts, ends)
    assert not svc.in_window("2026-12-31T23:59:59+00:00", starts, ends)
    assert not svc.in_window("2027-02-01T00:00:00+00:00", starts, ends)
    assert not svc.in_window("2027-01-20T00:00:00+00:00", starts, ends, closed_at="2027-01-10T00:00:00+00:00")
    assert not svc.in_window(None, starts, ends)


def test_match_memo_is_compact_json() -> None:
    memo = svc.build_match_memo(pool_id="pool_abc", donation_tx=TX["transaction"]["signatures"][0], matched_usd=12.345)
    body = json.loads(memo)
    assert body == {
        "app": "threshold", "v": 1, "kind": "match_pledge", "pool_id": "pool_abc",
        "donation_tx": TX["transaction"]["signatures"][0], "matched_usd": 12.35,
    }
    assert len(memo.encode()) < 566


def test_write_memo_without_signer_is_not_on_chain() -> None:
    tx_hash, status, record_type = svc.write_memo("{}")
    assert tx_hash.startswith("mock_") and status == "mock_not_on_chain" and record_type == "mock"


def test_write_memo_with_signer(memo_only) -> None:
    tx_hash, status, record_type = svc.write_memo('{"app":"threshold"}')
    assert status == "submitted_on_chain" and record_type == "memo" and tx_hash.startswith("Sig")
    ix = memo_only.sent[-1][0]
    assert str(ix.program_id) == "MemoSq4gqABAXKb96qnH8TysNcWxMyWCqXgDLGmfcHr" and bytes(ix.data) == b'{"app":"threshold"}'


def test_write_memo_rpc_failure_is_recorded(memo_only, monkeypatch) -> None:
    from services.solana_service import solana_service

    def boom(_ixs):
        raise RuntimeError("blockhash not found")

    monkeypatch.setattr(solana_service, "_send_instructions", boom)
    tx_hash, status, record_type = svc.write_memo("{}")
    assert tx_hash.startswith("mock_") and status == "mock_rpc_failed" and record_type == "mock"


def test_valid_pubkey() -> None:
    assert svc.valid_pubkey(SPONSOR) and not svc.valid_pubkey("not-a-key") and not svc.valid_pubkey("") and not svc.valid_pubkey(None)


# ── settlement check ─────────────────────────────────────────────────────────
def settlement_tx(*, signature: str, sponsor: str = SPONSOR, ngo: str = NGO, amount: int = 30_000_000, mint: str = MINT,
                  err=None) -> dict:
    """A devnet USDC transfer from the sponsor's token account to the NGO's, as jsonParsed getTransaction."""
    return {
        "slot": 1,
        "blockTime": 1_800_000_000,
        "transaction": {
            "signatures": [signature],
            "message": {
                "accountKeys": [
                    {"pubkey": sponsor, "signer": True, "writable": True},
                    {"pubkey": "SponsorTokenAccount1111111111111111111111111", "signer": False, "writable": True},
                    {"pubkey": "NgoTokenAccount11111111111111111111111111111", "signer": False, "writable": True},
                ],
                "instructions": [],
            },
        },
        "meta": {
            "err": err,
            "preTokenBalances": [
                {"accountIndex": 1, "mint": mint, "owner": sponsor, "uiTokenAmount": {"amount": "500000000"}},
                {"accountIndex": 2, "mint": mint, "owner": ngo, "uiTokenAmount": {"amount": "1000000"}},
            ],
            "postTokenBalances": [
                {"accountIndex": 1, "mint": mint, "owner": sponsor, "uiTokenAmount": {"amount": str(500_000_000 - amount)}},
                {"accountIndex": 2, "mint": mint, "owner": ngo, "uiTokenAmount": {"amount": str(1_000_000 + amount)}},
            ],
        },
    }


def _check(tx, signature, owed=30_000_000, **kw):
    return svc.validate_settlement(
        tx, signature=signature, sponsor_wallet=kw.get("sponsor", SPONSOR), ngo_wallet=kw.get("ngo", NGO), mint=MINT,
        min_base_units=owed,
    )


def test_validate_settlement_accepts_exact_and_extra() -> None:
    sig = new_signature()
    assert _check(settlement_tx(signature=sig), sig) == 30_000_000
    assert _check(settlement_tx(signature=sig, amount=31_000_000), sig) == 31_000_000


@pytest.mark.parametrize(
    "tx_kwargs, check_kwargs, reason",
    [
        ({"amount": 29_999_999}, {}, "amount_short"),
        ({"err": {"InstructionError": [0, "Custom"]}}, {}, "transaction_failed"),
        ({"mint": "So11111111111111111111111111111111111111112"}, {}, "wrong_mint"),
        ({}, {"ngo": str(Keypair().pubkey())}, "ngo_not_credited"),
        ({}, {"sponsor": str(Keypair().pubkey())}, "sponsor_not_debited"),
    ],
)
def test_validate_settlement_rejects(tx_kwargs, check_kwargs, reason) -> None:
    sig = new_signature()
    with pytest.raises(svc.SettlementInvalid) as exc:
        _check(settlement_tx(signature=sig, **tx_kwargs), sig, **check_kwargs)
    assert exc.value.reason == reason


def test_validate_settlement_not_found_and_wrong_tx() -> None:
    sig = new_signature()
    with pytest.raises(svc.SettlementInvalid) as exc:
        _check(None, sig)
    assert exc.value.reason == "not_found"
    with pytest.raises(svc.SettlementInvalid) as exc:
        _check(settlement_tx(signature=new_signature()), sig)
    assert exc.value.reason == "wrong_transaction"


# ── endpoints ────────────────────────────────────────────────────────────────
@pytest.fixture(autouse=True)
def clean_pools(client):
    """Pools are shared state in the session database: remove them after each test."""
    yield
    from database import engine

    with engine.begin() as conn:
        conn.execute(text("DELETE FROM matching_matches"))
        conn.execute(text("DELETE FROM matching_pools"))


@pytest.fixture(autouse=True)
def no_check_throttle(monkeypatch):
    import routers.solana_pay as router

    monkeypatch.setattr(router, "MIN_CHECK_INTERVAL_S", 0.0)
    router._last_check.clear()


@pytest.fixture
def treasury(monkeypatch):
    from config import settings

    monkeypatch.setattr(settings, "solana_pay_recipient", TREASURY)
    monkeypatch.setattr(settings, "solana_rpc_url", "https://api.devnet.solana.com")
    return TREASURY


@pytest.fixture
def rpc(monkeypatch):
    return FakeRpc(monkeypatch)


def H(token):
    return {"X-Admin-Token": token}


def make_pool(client, token, **overrides):
    body = {
        "sponsor_name": "Ocean Sponsor Test",
        "sponsor_wallet": SPONSOR,
        "ngo_wallet": NGO,
        "round_id": ROUND,
        "ratio": "1:1",
        "cap_usd": 30,
        "ends_at": _iso(timedelta(days=7)),
    }
    body.update(overrides)
    body = {k: v for k, v in body.items() if v is not None}
    return client.post("/api/v1/matching/pools", json=body, headers=H(token))


def donate(client, rpc, amount):
    created = client.post(f"/api/v1/funding/rounds/{ROUND}/solana-pay", json={"amount_usd": amount}).json()
    rpc.pay(created)
    status = client.get(f"/api/v1/funding/solana-pay/{created['reference']}").json()
    assert status["status"] == "paid"
    return created, status


def test_admin_endpoints_need_the_token(client, admin_token) -> None:
    assert client.post("/api/v1/matching/pools", json={}).status_code == 403
    assert client.post("/api/v1/matching/pools", json={}, headers=H("wrong")).status_code == 403
    assert client.post("/api/v1/matching/pools/pool_x/close").status_code == 403
    assert client.post("/api/v1/matching/pools/pool_x/sync").status_code == 403
    assert client.post("/api/v1/matching/pools/pool_x/settle", json={"signature": "x" * 88}).status_code == 403
    assert client.post("/api/v1/matching/pools/pool_x/close", headers=H(admin_token)).status_code == 404


def test_admin_endpoints_closed_without_admin_token(client) -> None:
    assert client.post("/api/v1/matching/pools", json={}, headers=H("anything")).status_code == 403


@pytest.mark.parametrize(
    "overrides, code",
    [
        ({"round_id": None}, 422),  # no scope
        ({"region_id": REGION}, 422),  # both scopes
        ({"round_id": "nope"}, 404),
        ({"round_id": None, "region_id": "atlantis"}, 404),
        ({"sponsor_wallet": "x" * 40}, 422),
        ({"ngo_wallet": "y" * 40}, 422),
        ({"ngo_wallet": SPONSOR}, 422),
        ({"ratio": "0:1"}, 422),
        ({"ratio": 11}, 422),
        ({"cap_usd": 0}, 422),
        ({"ends_at": "2020-01-01T00:00:00Z"}, 422),
        ({"ends_at": "not a time"}, 422),
        ({"starts_at": _iso(timedelta(days=9))}, 422),  # ends before it starts
        ({"sponsor_name": " "}, 422),
    ],
)
def test_create_validation(client, admin_token, overrides, code) -> None:
    assert make_pool(client, admin_token, **overrides).status_code == code


def test_create_lists_and_reads_a_pool(client, admin_token) -> None:
    response = make_pool(client, admin_token, ratio=2, cap_usd=100, note="Year-end match")
    assert response.status_code == 201
    pool = response.json()
    assert pool["id"].startswith("pool_") and pool["scope"] == "round"
    assert pool["ratio_label"] == "2:1" and pool["cap_usd"] == 100 and pool["matched_usd"] == 0
    assert pool["remaining_usd"] == 100 and pool["progress"] == 0 and pool["phase"] == "active"
    assert pool["region_id"] == REGION and pool["region_name"] == "Great Barrier Reef" and pool["round_title"]
    assert 6 * 86400 < pool["seconds_left"] <= 7 * 86400 and pool["matches"] == [] and pool["settlement"] is None
    listed = client.get("/api/v1/matching/pools").json()
    assert [p["id"] for p in listed] == [pool["id"]]
    assert [p["id"] for p in client.get("/api/v1/matching/pools", params={"round_id": ROUND}).json()] == [pool["id"]]
    assert [p["id"] for p in client.get("/api/v1/matching/pools", params={"region_id": REGION}).json()] == [pool["id"]]
    assert client.get("/api/v1/matching/pools", params={"region_id": "baltic_sea"}).json() == []
    assert client.get(f"/api/v1/matching/pools/{pool['id']}").json()["note"] == "Year-end match"
    assert client.get("/api/v1/matching/pools/pool_missing").status_code == 404


def test_region_pool_applies_to_its_rounds(client, admin_token) -> None:
    pool = make_pool(client, admin_token, round_id=None, region_id=REGION).json()
    assert pool["scope"] == "region" and pool["round_id"] is None and pool["region_name"] == "Great Barrier Reef"
    assert [p["id"] for p in client.get("/api/v1/matching/pools", params={"round_id": ROUND}).json()] == [pool["id"]]
    assert client.get("/api/v1/matching/pools", params={"round_id": "round_arabian_sea"}).json() == []


def test_upcoming_pool(client, admin_token) -> None:
    pool = make_pool(client, admin_token, starts_at=_iso(timedelta(days=1))).json()
    assert pool["phase"] == "upcoming"
    quote = client.get("/api/v1/matching/quote", params={"round_id": ROUND, "amount_usd": 10}).json()
    assert quote["pools"] == [] and quote["matched_usd"] == 0 and quote["total_usd"] == 10


def test_quote(client, admin_token) -> None:
    make_pool(client, admin_token, ratio="1:1", cap_usd=30, sponsor_name="Sponsor A")
    make_pool(client, admin_token, round_id=None, region_id=REGION, ratio=2, cap_usd=5, sponsor_name="Sponsor B")
    quote = client.get("/api/v1/matching/quote", params={"round_id": ROUND, "amount_usd": 10}).json()
    assert quote["amount_usd"] == 10 and quote["matched_usd"] == 15 and quote["total_usd"] == 25
    assert [(p["sponsor_name"], p["matched_usd"], p["ratio_label"]) for p in quote["pools"]] == [
        ("Sponsor A", 10.0, "1:1"), ("Sponsor B", 5.0, "2:1"),
    ]
    assert "Solana Pay" in quote["note"]
    assert client.get("/api/v1/matching/quote", params={"round_id": "nope", "amount_usd": 10}).status_code == 404
    assert client.get("/api/v1/matching/quote", params={"round_id": ROUND, "amount_usd": 0}).status_code == 422


def test_paid_donations_are_matched_first_come_until_the_cap(client, admin_token, treasury, rpc, db_session) -> None:
    pool = make_pool(client, admin_token, ratio="1:1", cap_usd=30).json()
    raised_before = client.get(f"/api/v1/funding/rounds/{ROUND}").json()["raised_amount"]
    first, first_status = donate(client, rpc, 20)
    second, _ = donate(client, rpc, 15)  # only $10 of the cap is left
    third, _ = donate(client, rpc, 5)  # cap used up

    detail = client.get(f"/api/v1/matching/pools/{pool['id']}").json()
    assert [(m["donation_usd"], m["matched_usd"]) for m in detail["matches"]] == [(20.0, 20.0), (15.0, 10.0)]
    assert detail["matched_usd"] == 30 and detail["remaining_usd"] == 0 and detail["phase"] == "cap_reached"
    assert detail["progress"] == 1 and detail["pledged_usd"] == 30 and detail["paid_usd"] == 0
    match = detail["matches"][0]
    assert match["donation_signature"] == first_status["signature"] and match["contribution_id"] == first["contribution_id"]
    assert match["status"] == "pledged" and match["record_type"] == "mock" and match["on_chain"] is False
    assert match["record_tx_hash"].startswith("mock_") and match["record_explorer_url"] is None
    assert match["donation_explorer_url"].startswith("https://explorer.solana.com/tx/")
    # A pledge is not money in the round: raised counts only the donations.
    raised = client.get(f"/api/v1/funding/rounds/{ROUND}").json()["raised_amount"]
    assert raised == pytest.approx(raised_before + 40)
    # Polling again never matches twice.
    client.get(f"/api/v1/funding/solana-pay/{first['reference']}")
    assert len(client.get(f"/api/v1/matching/pools/{pool['id']}").json()["matches"]) == 2


def test_two_pools_stack(client, admin_token, treasury, rpc) -> None:
    a = make_pool(client, admin_token, ratio=1, cap_usd=100, sponsor_name="Sponsor A").json()
    b = make_pool(client, admin_token, round_id=None, region_id=REGION, ratio=2, cap_usd=100, sponsor_name="Sponsor B").json()
    created, status = donate(client, rpc, 10)
    assert client.get(f"/api/v1/matching/pools/{a['id']}").json()["matched_usd"] == 10
    assert client.get(f"/api/v1/matching/pools/{b['id']}").json()["matched_usd"] == 20
    receipt = client.get(f"/api/v1/receipts/{created['contribution_id']}").json()
    assert sorted((m["sponsor_name"], m["matched_usd"], m["ratio_label"]) for m in receipt["matches"]) == [
        ("Sponsor A", 10.0, "1:1"), ("Sponsor B", 20.0, "2:1"),
    ]
    # The donor's transfer signature finds the same receipt and matches.
    assert len(client.get(f"/api/v1/receipts/{status['signature']}").json()["matches"]) == 2


def test_donations_outside_scope_or_window_are_not_matched(client, admin_token, treasury, rpc) -> None:
    other = make_pool(client, admin_token, round_id="round_arabian_sea").json()
    later = make_pool(client, admin_token, starts_at=_iso(timedelta(hours=1))).json()
    donate(client, rpc, 10)
    assert client.get(f"/api/v1/matching/pools/{other['id']}").json()["matches"] == []
    assert client.get(f"/api/v1/matching/pools/{later['id']}").json()["matches"] == []


def test_receipt_without_match_has_empty_list(client, treasury, rpc) -> None:
    created, _ = donate(client, rpc, 3)
    assert client.get(f"/api/v1/receipts/{created['contribution_id']}").json()["matches"] == []


def test_match_memo_goes_on_devnet_with_a_signer(client, admin_token, memo_only, rpc) -> None:
    pool = make_pool(client, admin_token, ratio=1, cap_usd=50).json()
    created = client.post(f"/api/v1/funding/rounds/{ROUND}/solana-pay", json={"amount_usd": 7}).json()
    signature = rpc.pay(created)
    client.get(f"/api/v1/funding/solana-pay/{created['reference']}")
    match = client.get(f"/api/v1/matching/pools/{pool['id']}").json()["matches"][0]
    assert match["record_type"] == "memo" and match["on_chain"] is True
    assert match["record_explorer_url"] == f"https://explorer.solana.com/tx/{match['record_tx_hash']}?cluster=devnet"
    memos = [json.loads(bytes(ixs[0].data)) for ixs in memo_only.sent if json.loads(bytes(ixs[0].data)).get("kind") == "match_pledge"]
    assert memos == [{"app": "threshold", "v": 1, "kind": "match_pledge", "pool_id": pool["id"], "donation_tx": signature, "matched_usd": 7.0}]


def test_matching_failure_never_undoes_the_donation(client, admin_token, treasury, rpc, monkeypatch) -> None:
    make_pool(client, admin_token)

    def broken(db, reference):
        raise RuntimeError("database is locked")

    monkeypatch.setattr(svc, "match_donation", broken)
    created, status = donate(client, rpc, 4)
    assert status["status"] == "paid"


def test_pool_created_late_and_sync_match_earlier_donations(client, admin_token, treasury, rpc, db_session) -> None:
    started = _iso()
    created, _ = donate(client, rpc, 8)
    # Started before the donation was paid: it falls in the window and is matched at creation.
    pool = make_pool(client, admin_token, starts_at=started, cap_usd=100).json()
    assert [m["donation_usd"] for m in pool["matches"]] == [8.0]
    # Remove the match as if the hook had failed; sync finds it again.
    db_session.execute(text("DELETE FROM matching_matches WHERE pool_id = :p"), {"p": pool["id"]})
    db_session.commit()
    synced = client.post(f"/api/v1/matching/pools/{pool['id']}/sync", headers=H(admin_token)).json()
    assert synced["new_matches"] == 1 and synced["pool"]["matched_usd"] == 8
    assert client.post(f"/api/v1/matching/pools/{pool['id']}/sync", headers=H(admin_token)).json()["new_matches"] == 0


def test_close_stops_new_matches(client, admin_token, treasury, rpc) -> None:
    pool = make_pool(client, admin_token, cap_usd=100).json()
    donate(client, rpc, 5)
    closed = client.post(f"/api/v1/matching/pools/{pool['id']}/close", headers=H(admin_token)).json()
    assert closed["status"] == "closed" and closed["phase"] == "closed" and closed["closed_at"]
    assert closed["matched_usd"] == 5 and closed["seconds_left"] is None
    donate(client, rpc, 5)
    assert client.get(f"/api/v1/matching/pools/{pool['id']}").json()["matched_usd"] == 5
    again = client.post(f"/api/v1/matching/pools/{pool['id']}/close", headers=H(admin_token)).json()
    assert again["closed_at"] == closed["closed_at"]


@pytest.fixture
def settle_rpc(monkeypatch):
    txs: dict[str, dict] = {}
    monkeypatch.setattr(svc, "fetch_transaction", txs.get)
    return txs


def _settle(client, token, pool_id, signature, **extra):
    return client.post(f"/api/v1/matching/pools/{pool_id}/settle", json={"signature": signature, **extra}, headers=H(token))


def test_settlement_is_checked_on_devnet_then_marks_matches_paid(client, admin_token, treasury, rpc, settle_rpc) -> None:
    pool = make_pool(client, admin_token, cap_usd=100).json()
    created, _ = donate(client, rpc, 12.5)
    sig = new_signature()
    settle_rpc[sig] = settlement_tx(signature=sig, amount=12_500_000)

    assert _settle(client, admin_token, pool["id"], sig).status_code == 409  # still active
    client.post(f"/api/v1/matching/pools/{pool['id']}/close", headers=H(admin_token))

    short = new_signature()
    settle_rpc[short] = settlement_tx(signature=short, amount=12_000_000)
    response = _settle(client, admin_token, pool["id"], short)
    assert response.status_code == 422 and "amount_short" in response.json()["detail"]
    assert _settle(client, admin_token, pool["id"], new_signature()).status_code == 422  # not found on chain

    settled = _settle(client, admin_token, pool["id"], sig)
    assert settled.status_code == 200
    body = settled.json()
    assert body["status"] == "settled" and body["phase"] == "settled" and body["paid_usd"] == 12.5 and body["pledged_usd"] == 0
    assert body["settlement"]["tx_signature"] == sig and body["settlement"]["settled_usd"] == 12.5
    assert body["settlement"]["explorer_url"] == f"https://explorer.solana.com/tx/{sig}?cluster=devnet"
    assert body["settlement"]["record_tx_hash"].startswith("mock_") and body["settlement"]["record_on_chain"] is False
    assert all(m["status"] == "paid" and m["paid_at"] for m in body["matches"])
    receipt = client.get(f"/api/v1/receipts/{created['contribution_id']}").json()
    assert receipt["matches"][0]["status"] == "paid"

    assert _settle(client, admin_token, pool["id"], sig).status_code == 409  # already settled
    other = make_pool(client, admin_token, cap_usd=100).json()
    donate(client, rpc, 1)
    client.post(f"/api/v1/matching/pools/{other['id']}/close", headers=H(admin_token))
    assert _settle(client, admin_token, other["id"], sig).status_code == 409  # signature already used


def test_a_recorded_donation_cannot_settle_a_pool(client, admin_token, treasury, rpc, settle_rpc) -> None:
    pool = make_pool(client, admin_token, cap_usd=100).json()
    _, status = donate(client, rpc, 4)
    client.post(f"/api/v1/matching/pools/{pool['id']}/close", headers=H(admin_token))
    paid_sig = status["signature"]
    settle_rpc[paid_sig] = settlement_tx(signature=paid_sig, amount=4_000_000)
    response = _settle(client, admin_token, pool["id"], paid_sig)
    assert response.status_code == 409 and "recorded donation" in response.json()["detail"]
    assert client.get(f"/api/v1/matching/pools/{pool['id']}").json()["status"] == "closed"


def test_settlement_preconditions(client, admin_token, treasury, rpc, settle_rpc, monkeypatch) -> None:
    from config import settings

    empty = make_pool(client, admin_token).json()
    client.post(f"/api/v1/matching/pools/{empty['id']}/close", headers=H(admin_token))
    assert "Nothing to settle" in _settle(client, admin_token, empty["id"], new_signature()).json()["detail"]

    pool = make_pool(client, admin_token, ngo_wallet=None, cap_usd=100).json()
    donate(client, rpc, 2)
    client.post(f"/api/v1/matching/pools/{pool['id']}/close", headers=H(admin_token))
    sig = new_signature()
    settle_rpc[sig] = settlement_tx(signature=sig, amount=2_000_000)
    assert "ngo_wallet is required" in _settle(client, admin_token, pool["id"], sig).json()["detail"]
    monkeypatch.setattr(settings, "solana_rpc_url", "https://api.mainnet-beta.solana.com")
    assert _settle(client, admin_token, pool["id"], sig, ngo_wallet=NGO).status_code == 409
    monkeypatch.setattr(settings, "solana_rpc_url", "https://api.devnet.solana.com")

    def down(_sig):
        raise RuntimeError("429")

    monkeypatch.setattr(svc, "fetch_transaction", down)
    assert _settle(client, admin_token, pool["id"], sig, ngo_wallet=NGO).status_code == 502
    monkeypatch.setattr(svc, "fetch_transaction", settle_rpc.get)
    body = _settle(client, admin_token, pool["id"], sig, ngo_wallet=NGO).json()
    assert body["status"] == "settled" and body["ngo_wallet"] == NGO


def test_settlement_memo_with_a_signer(client, admin_token, memo_only, rpc, settle_rpc) -> None:
    pool = make_pool(client, admin_token, cap_usd=100).json()
    created = client.post(f"/api/v1/funding/rounds/{ROUND}/solana-pay", json={"amount_usd": 3}).json()
    rpc.pay(created)
    client.get(f"/api/v1/funding/solana-pay/{created['reference']}")
    client.post(f"/api/v1/matching/pools/{pool['id']}/close", headers=H(admin_token))
    sig = new_signature()
    settle_rpc[sig] = settlement_tx(signature=sig, amount=3_000_000)
    body = _settle(client, admin_token, pool["id"], sig).json()
    assert body["settlement"]["record_on_chain"] is True and body["settlement"]["record_explorer_url"]
    memo = json.loads(bytes(memo_only.sent[-1][0].data))
    assert memo == {"app": "threshold", "v": 1, "kind": "match_settled", "pool_id": pool["id"], "settlement_tx": sig,
                    "settled_usd": 3.0, "matches": 1}


def test_open_data_export(client, admin_token, treasury, rpc) -> None:
    pool = make_pool(client, admin_token, cap_usd=100).json()
    created, status = donate(client, rpc, 6)
    csv_resp = client.get("/api/v1/export/matching.csv", headers={"Origin": "https://ngo.example"})
    assert csv_resp.status_code == 200 and csv_resp.headers["content-type"].startswith("text/csv")
    assert csv_resp.headers["access-control-allow-origin"] == "*"
    lines = csv_resp.text.strip().splitlines()
    assert lines[0].split(",") == list(svc.EXPORT_COLUMNS) and len(lines) == 2
    assert pool["id"] in lines[1] and status["signature"] in lines[1]
    assert status["payer"] not in csv_resp.text  # donor wallets are left out
    body = client.get("/api/v1/export/matching.json").json()
    assert [p["id"] for p in body["pools"]] == [pool["id"]]
    assert body["matches"][0]["contribution_id"] == created["contribution_id"] and body["matches"][0]["matched_usd"] == 6


def test_empty_export_has_a_header(client) -> None:
    assert client.get("/api/v1/export/matching.csv").text.strip() == ",".join(svc.EXPORT_COLUMNS)


@pytest.fixture
def db_session(client):
    from database import SessionLocal

    session = SessionLocal()
    yield session
    session.rollback()
    session.close()


def test_settlement_tx_fixture_matches_token_delta_helper() -> None:
    """The settlement fixture is shaped like the Solana Pay one, so token_deltas reads it the same way."""
    from services.solana_pay import token_deltas

    tx = settlement_tx(signature=new_signature(), amount=5)
    assert token_deltas(tx["meta"], NGO) == {MINT: 5} and token_deltas(tx["meta"], SPONSOR) == {MINT: -5}
