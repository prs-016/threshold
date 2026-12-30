"""solana_service program/memo/mock paths, admin init-round, /fund/ledger,
contribution rate limiting and deadlines. No RPC is ever reached: every
network-facing method is replaced with a fake.
"""
from __future__ import annotations

import asyncio
import uuid
from datetime import date, datetime, timedelta, timezone

import pytest
from solders.hash import Hash
from solders.keypair import Keypair
from sqlalchemy import text

from services import threshold_program as tp
from services.solana_service import MEMO_PROGRAM_ID, solana_service
from tests.test_threshold_program import CHARITY, PROGRAM_ID, encode_funding_round

SIGNER = Keypair.from_seed(bytes(range(1, 33)))


class FakeChain:
    """Stands in for the RPC: on-chain accounts by address, and sent instructions."""

    def __init__(self) -> None:
        self.accounts: dict[str, bytes] = {}
        self.sent: list[list] = []
        self.fail_program = False

    def fetch(self, address):
        return self.accounts.get(str(address))

    def send(self, instructions):
        if self.fail_program and any(ix.program_id == PROGRAM_ID for ix in instructions):
            raise RuntimeError("simulation failed")
        self.sent.append(list(instructions))
        return f"Sig{len(self.sent)}{uuid.uuid4().hex[:20]}"

    def set_round(self, round_id: str, **fields) -> None:
        address = tp.round_pda(PROGRAM_ID, SIGNER.pubkey(), tp.to_u64_id(round_id))
        fields.setdefault("authority", SIGNER.pubkey())
        self.accounts[str(address)] = encode_funding_round(round_id=tp.to_u64_id(round_id), **fields)


@pytest.fixture
def chain(monkeypatch):
    from config import settings

    fake = FakeChain()
    monkeypatch.setattr(settings, "solana_program_id", str(PROGRAM_ID))
    monkeypatch.setattr(settings, "solana_rpc_url", "https://api.devnet.solana.com")
    monkeypatch.setattr(solana_service, "keypair", SIGNER)
    monkeypatch.setattr(solana_service, "signer_source", "env")
    monkeypatch.setattr(solana_service, "_fetch_account_data", fake.fetch)
    monkeypatch.setattr(solana_service, "_send_instructions", fake.send)
    return fake


@pytest.fixture
def memo_only(monkeypatch):
    """Signer ready, no program id."""
    from config import settings

    fake = FakeChain()
    monkeypatch.setattr(settings, "solana_program_id", "")
    monkeypatch.setattr(solana_service, "keypair", SIGNER)
    monkeypatch.setattr(solana_service, "signer_source", "env")
    monkeypatch.setattr(solana_service, "_send_instructions", fake.send)
    return fake


def _future(days: int = 30) -> int:
    return int((datetime.now(timezone.utc) + timedelta(days=days)).timestamp())


def _record(db_session, **kwargs):
    return solana_service.record(db_session, **kwargs)


@pytest.fixture
def db_session(client):
    from database import SessionLocal

    session = SessionLocal()
    yield session
    session.rollback()
    session.close()


# ── service paths ────────────────────────────────────────────────────────────
def test_mode_flags(chain, monkeypatch) -> None:
    from config import settings

    assert solana_service.program_enabled and solana_service.ledger_mode == "program"
    monkeypatch.setattr(settings, "solana_program_id", "not-a-pubkey")
    assert solana_service.program_id is None and solana_service.ledger_mode == "memo"
    monkeypatch.setattr(settings, "solana_rpc_url", "https://api.mainnet-beta.solana.com")
    assert solana_service.ledger_mode == "mock"  # never write to mainnet


def test_contribution_uses_program_when_round_is_on_chain(chain, db_session) -> None:
    chain.set_round("round_great_barrier_reef", deadline=_future())
    out = _record(db_session, round_id="round_great_barrier_reef", amount_usdc=12.34, tranche=0,
                  kind="contribution", contribution_id="ctb_abc")
    assert out["record_type"] == "program" and out["on_chain"] is True
    assert out["explorer_url"].endswith("?cluster=devnet")
    (ix,) = chain.sent[-1]
    assert ix.program_id == PROGRAM_ID
    data = bytes(ix.data)
    assert data[:8] == tp.DISCRIMINATORS["record_contribution"]
    assert int.from_bytes(data[8:16], "little") == tp.to_u64_id("ctb_abc")
    assert int.from_bytes(data[16:24], "little") == 1234  # cents
    assert data[24:56] == tp.donor_hash_for("ctb_abc")
    stored = db_session.execute(
        text("SELECT record_type, status FROM solana_transactions WHERE tx_hash = :h"), {"h": out["tx_hash"]}
    ).fetchone()
    assert tuple(stored) == ("program", "submitted_on_chain")


def test_contribution_falls_back_to_memo_when_round_not_initialized(chain, db_session) -> None:
    out = _record(db_session, round_id="round_not_on_chain", amount_usdc=5, tranche=0, kind="contribution",
                  contribution_id="ctb_x")
    assert out["record_type"] == "memo"
    assert out["fallback_reason"] == "round_not_initialized_on_chain"
    (ix,) = chain.sent[-1]
    assert ix.program_id == MEMO_PROGRAM_ID
    assert b'"round_id":"round_not_on_chain"' in bytes(ix.data)


@pytest.mark.parametrize(
    "fields,reason",
    [({"status": 1}, "round_funded_on_chain"), ({"deadline": 1_000}, "round_expired_on_chain")],
)
def test_contribution_falls_back_when_chain_state_refuses(chain, db_session, fields, reason) -> None:
    fields.setdefault("deadline", _future())
    chain.set_round("round_state", **fields)
    out = _record(db_session, round_id="round_state", amount_usdc=5, tranche=0, kind="contribution")
    assert out["record_type"] == "memo" and out["fallback_reason"] == reason


def test_program_failure_falls_back_to_memo(chain, db_session) -> None:
    chain.set_round("round_fail", deadline=_future())
    chain.fail_program = True
    out = _record(db_session, round_id="round_fail", amount_usdc=5, tranche=0, kind="contribution")
    assert out["record_type"] == "memo" and out["fallback_reason"] == "program_tx_failed"


def test_memo_path_without_program(memo_only, db_session) -> None:
    out = _record(db_session, round_id="round_m", amount_usdc=5, tranche=0, kind="contribution")
    assert out["record_type"] == "memo" and out["on_chain"] is True
    assert memo_only.sent[-1][0].program_id == MEMO_PROGRAM_ID


def test_mock_path_when_not_ready(db_session) -> None:
    out = _record(db_session, round_id="round_mock", amount_usdc=5, tranche=0, kind="contribution")
    assert out["record_type"] == "mock" and out["on_chain"] is False and out["tx_hash"].startswith("mock_")
    assert out["explorer_url"] is None


def test_disburse_first_tranche_via_program(chain, db_session) -> None:
    chain.set_round("round_d1", status=1, raised=100_000)  # Funded
    out = _record(db_session, round_id="round_d1", amount_usdc=400, tranche=1, kind="disbursement")
    assert out["record_type"] == "program"
    (ix,) = chain.sent[-1]
    assert bytes(ix.data) == tp.DISCRIMINATORS["disburse_tranche"] + b"\x00"


def test_disburse_later_tranche_files_progress_report_first(chain, db_session) -> None:
    chain.set_round("round_d2", status=2, raised=100_000, released=(True, False, False), reports=0)
    out = _record(db_session, round_id="round_d2", amount_usdc=300, tranche=2, kind="disbursement")
    assert out["record_type"] == "program"
    report, disburse = chain.sent[-1]
    assert bytes(report.data)[:8] == tp.DISCRIMINATORS["submit_progress_report"]
    assert tp.report_hash_for("round_d2", 1).encode() in bytes(report.data)
    assert bytes(disburse.data) == tp.DISCRIMINATORS["disburse_tranche"] + b"\x01"

    chain.set_round("round_d3", status=2, raised=100_000, released=(True, False, False), reports=1)
    _record(db_session, round_id="round_d3", amount_usdc=300, tranche=2, kind="disbursement")
    assert len(chain.sent[-1]) == 1  # report already on file


def test_disburse_falls_back_when_round_not_funded_on_chain(chain, db_session) -> None:
    chain.set_round("round_d4", status=0, raised=10)
    out = _record(db_session, round_id="round_d4", amount_usdc=4, tranche=1, kind="disbursement")
    assert out["record_type"] == "memo"
    assert out["fallback_reason"] == "round_open_on_chain_needs_funded"
    chain.set_round("round_d5", status=1, released=(True, False, False))
    out = _record(db_session, round_id="round_d5", amount_usdc=4, tranche=1, kind="disbursement")
    assert out["fallback_reason"] == "tranche_out_of_sync_on_chain"


def test_send_instructions_signs_a_versioned_transaction(monkeypatch) -> None:
    """Exercise the real sender against a fake RPC client (no socket)."""
    from solders.transaction import VersionedTransaction

    captured = {}

    class Resp:
        def __init__(self, value):
            self.value = value

    class BH:
        blockhash = Hash.default()

    class FakeClient:
        async def get_latest_blockhash(self):
            return Resp(BH())

        async def send_transaction(self, tx):
            captured["tx"] = tx
            return Resp(tx.signatures[0])

    monkeypatch.setattr(solana_service, "keypair", SIGNER)
    monkeypatch.setattr(solana_service, "_rpc", lambda call: asyncio.run(call(FakeClient())))
    round_pda = tp.round_pda(PROGRAM_ID, SIGNER.pubkey(), 1)
    ix = tp.disburse_tranche_ix(PROGRAM_ID, SIGNER.pubkey(), round_pda, 0)
    sig = solana_service._send_instructions([ix])
    tx: VersionedTransaction = captured["tx"]
    assert sig == str(tx.signatures[0])
    assert tx.verify_with_results() == [True]
    keys = tx.message.account_keys
    assert keys[0] == SIGNER.pubkey() and PROGRAM_ID in keys and round_pda in keys


def test_fetch_account_data_reads_rpc(monkeypatch) -> None:
    class Info:
        data = b"\x01\x02"

    class FakeClient:
        async def get_account_info(self, address):
            return type("R", (), {"value": Info() if str(address) == str(PROGRAM_ID) else None})()

    monkeypatch.setattr(solana_service, "_rpc", lambda call: asyncio.run(call(FakeClient())))
    assert solana_service._fetch_account_data(PROGRAM_ID) == b"\x01\x02"
    assert solana_service._fetch_account_data(CHARITY) is None


# ── admin init-round ─────────────────────────────────────────────────────────
INIT = "/api/v1/admin/chain/init-round/{}"


def test_init_round_requires_admin(client) -> None:
    assert client.post(INIT.format("round_great_barrier_reef")).status_code == 403


def test_init_round_not_configured_is_409(client, admin_token) -> None:
    resp = client.post(INIT.format("round_great_barrier_reef"), headers={"X-Admin-Token": admin_token})
    assert resp.status_code == 409
    assert "SOLANA_PROGRAM_ID" in resp.json()["detail"]


def test_init_round_errors(client, admin_token, chain) -> None:
    headers = {"X-Admin-Token": admin_token}
    assert client.post(INIT.format("no_such_round"), headers=headers).status_code == 404
    assert client.post(INIT.format("round_baltic_sea_2025"), headers=headers).status_code == 409  # closed
    chain.fail_program = True
    assert client.post(INIT.format("round_coral_triangle"), headers=headers).status_code == 502
    assert chain.sent == []


def test_init_round_sends_initialize_round(client, admin_token, chain, monkeypatch) -> None:
    from config import settings

    other = Keypair().pubkey()
    monkeypatch.setattr(settings, "charity_wallets", f"{CHARITY}, bad-key ,{CHARITY},{other}")
    resp = client.post(INIT.format("round_great_barrier_reef"), headers={"X-Admin-Token": admin_token})
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["status"] == "initialized" and body["record_type"] == "program"
    assert body["charity_wallet_source"] == "env"
    assert body["charity_wallets"] == [str(CHARITY), str(other)]
    assert body["tranche_percentages"] == [40, 30, 30]
    assert body["program_round_id"] == str(tp.to_u64_id("round_great_barrier_reef"))
    assert body["round_pda"] == str(tp.round_pda(PROGRAM_ID, SIGNER.pubkey(), tp.to_u64_id("round_great_barrier_reef")))
    (ix,) = chain.sent[-1]
    data = bytes(ix.data)
    assert data[:8] == tp.DISCRIMINATORS["initialize_round"]
    assert data[-3:] == bytes([40, 30, 30])
    assert b"great_barrier_reef" in data
    now = datetime.now(timezone.utc).timestamp()
    assert now < body["deadline_unix"] <= now + tp.MAX_ROUND_DURATION_SECS


def test_init_round_signer_demo_wallet_and_deadline_clamp(client, admin_token, chain, db_session) -> None:
    far = (date.today() + timedelta(days=900)).isoformat()
    db_session.execute(
        text(
            "INSERT INTO funding_rounds (id, region_id, title, target_amount, raised_amount, status, deadline, cost_multiplier) "
            "VALUES ('round_far_future', 'great_barrier_reef', 'Far future', 1000, 0, 'active', :d, 1.0)"
        ),
        {"d": far},
    )
    db_session.commit()
    resp = client.post(INIT.format("round_far_future"), headers={"X-Admin-Token": admin_token})
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["charity_wallet_source"] == "signer_demo"
    assert body["charity_wallets"] == [str(SIGNER.pubkey())]
    assert body["deadline_clamped"] is True
    assert body["deadline_unix"] <= datetime.now(timezone.utc).timestamp() + tp.MAX_ROUND_DURATION_SECS
    assert body["target_amount_cents"] == 100_000


def test_init_round_is_idempotent(client, admin_token, chain) -> None:
    chain.set_round("round_coral_triangle", deadline=_future(), raised=500)
    resp = client.post(INIT.format("round_coral_triangle"), headers={"X-Admin-Token": admin_token})
    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "already_initialized" and body["tx_hash"] is None
    assert body["raised_amount_cents"] == 500
    assert chain.sent == []


# ── endpoints using the program ──────────────────────────────────────────────
def test_contribute_endpoint_reports_program_path(client, chain) -> None:
    chain.set_round("round_mekong_delta", deadline=_future(), target=10**12)
    resp = client.post("/api/v1/funding/rounds/round_mekong_delta/contribute", json={"amount_usd": 7.5})
    assert resp.status_code == 200
    body = resp.json()
    assert body["record_type"] == "program" and body["on_chain"] is True
    assert body["explorer_url"].startswith("https://explorer.solana.com/tx/")


def test_contribute_endpoint_mock_record_type(client) -> None:
    body = client.post("/api/v1/funding/rounds/round_mekong_delta/contribute", json={"amount_usd": 3}).json()
    assert body["record_type"] == "mock" and body["on_chain"] is False


def test_disburse_endpoint_reports_record_type(client, admin_token) -> None:
    resp = client.post("/api/v1/fund/disburse/round_coral_triangle/1", headers={"X-Admin-Token": admin_token})
    assert resp.status_code in (200, 409)  # 409 if an earlier test already released it
    if resp.status_code == 200:
        assert resp.json()["record_type"] == "mock"


def test_transparency_shows_program_only_when_configured(client, chain) -> None:
    body = client.get("/api/v1/fund/transparency").json()
    assert body["smart_contract_address"] == str(PROGRAM_ID)
    assert body["ledger_mode"] == "program"
    assert body["memo_program"] is None


def test_transparency_memo_mode(client, memo_only) -> None:
    body = client.get("/api/v1/fund/transparency").json()
    assert body["smart_contract_address"] is None
    assert body["ledger_mode"] == "memo"
    assert body["memo_program"] == str(MEMO_PROGRAM_ID)


def test_solana_status_reports_ledger_mode(client) -> None:
    body = client.get("/api/v1/admin/solana-status").json()
    assert body["ledger_mode"] == "mock" and body["program_id"] is None


# ── /fund/ledger ─────────────────────────────────────────────────────────────
def test_ledger_lists_records_with_proof(client, chain) -> None:
    chain.set_round("round_arabian_sea", deadline=_future(), target=10**12)
    client.post("/api/v1/funding/rounds/round_arabian_sea/contribute", json={"amount_usd": 11})
    rows = client.get("/api/v1/fund/ledger", params={"round_id": "round_arabian_sea"}).json()
    assert rows, "expected at least one record"
    newest = rows[0]
    assert set(newest) >= {"tx_hash", "record_type", "on_chain", "explorer_url", "amount_usd", "round_id", "timestamp", "kind"}
    assert newest["record_type"] == "program" and newest["on_chain"] is True
    assert newest["explorer_url"] == f"https://explorer.solana.com/tx/{newest['tx_hash']}?cluster=devnet"
    assert newest["amount_usd"] == 11 and newest["kind"] == "contribution"
    assert all(r["round_id"] == "round_arabian_sea" for r in rows)


def test_ledger_mock_rows_and_limit(client, db_session) -> None:
    client.post("/api/v1/funding/rounds/round_bengal_bay/contribute", json={"amount_usd": 2})
    # A legacy row written before record_type existed.
    db_session.execute(
        text(
            "INSERT INTO solana_transactions (tx_hash, from_wallet, to_wallet, amount_usdc, memo, round_id, tranche, timestamp, status) "
            "VALUES ('LegacySig111', 'a', 'b', 1, '{}', 'round_legacy', 2, '2026-01-01T00:00:00+00:00', 'submitted_on_chain')"
        )
    )
    db_session.commit()
    rows = client.get("/api/v1/fund/ledger", params={"limit": 200}).json()
    mock = next(r for r in rows if r["round_id"] == "round_bengal_bay")
    assert mock["record_type"] == "mock" and mock["on_chain"] is False and mock["explorer_url"] is None
    legacy = next(r for r in rows if r["tx_hash"] == "LegacySig111")
    assert legacy["record_type"] == "memo" and legacy["kind"] == "disbursement" and legacy["on_chain"] is True
    assert len(client.get("/api/v1/fund/ledger", params={"limit": 1}).json()) == 1
    assert client.get("/api/v1/fund/ledger", params={"limit": 0}).status_code == 422


# ── rate limit and deadline ──────────────────────────────────────────────────
CONTRIBUTE = "/api/v1/funding/rounds/round_great_barrier_reef/contribute"


def test_contribute_rate_limited_per_ip(client) -> None:
    for _ in range(5):
        assert client.post(CONTRIBUTE, json={"amount_usd": 1}).status_code == 200
    blocked = client.post(CONTRIBUTE, json={"amount_usd": 1})
    assert blocked.status_code == 429
    assert 1 <= int(blocked.headers["Retry-After"]) <= 60
    # X-Forwarded-For is ignored unless TRUST_PROXY=1.
    assert client.post(CONTRIBUTE, json={"amount_usd": 1}, headers={"X-Forwarded-For": "9.9.9.9"}).status_code == 429


def test_contribute_rate_limit_honours_proxy_first_hop(client, monkeypatch) -> None:
    from config import settings

    monkeypatch.setattr(settings, "trust_proxy", True)
    for _ in range(5):
        assert client.post(CONTRIBUTE, json={"amount_usd": 1}, headers={"X-Forwarded-For": "1.1.1.1, 10.0.0.1"}).status_code == 200
    assert client.post(CONTRIBUTE, json={"amount_usd": 1}, headers={"X-Forwarded-For": "1.1.1.1, 10.0.0.2"}).status_code == 429
    assert client.post(CONTRIBUTE, json={"amount_usd": 1}, headers={"X-Forwarded-For": "2.2.2.2"}).status_code == 200


def test_contribute_rate_limit_configurable(client, monkeypatch) -> None:
    from config import settings

    monkeypatch.setattr(settings, "contribute_rate_limit", 1)
    assert client.post(CONTRIBUTE, json={"amount_usd": 1}).status_code == 200
    assert client.post(CONTRIBUTE, json={"amount_usd": 1}).status_code == 429
    monkeypatch.setattr(settings, "contribute_rate_limit", 0)  # disabled
    assert client.post(CONTRIBUTE, json={"amount_usd": 1}).status_code == 200


def test_sliding_window_frees_slots_over_time() -> None:
    from rate_limit import SlidingWindowLimiter

    now = [1000.0]
    limiter = SlidingWindowLimiter(limit=2, window_seconds=60, clock=lambda: now[0])
    assert limiter.check("a") is None
    now[0] += 30
    assert limiter.check("a") is None
    assert limiter.check("a") == 30
    assert limiter.check("b") is None  # separate key
    now[0] += 30  # first hit leaves the window
    assert limiter.check("a") is None
    assert limiter.check("a") == 30


def test_contribute_after_deadline_is_409(client, db_session) -> None:
    yesterday = (date.today() - timedelta(days=1)).isoformat()
    db_session.execute(
        text(
            "INSERT INTO funding_rounds (id, region_id, title, target_amount, raised_amount, status, deadline, cost_multiplier) "
            "VALUES ('round_expired_active', 'great_barrier_reef', 'Expired', 1000, 0, 'active', :d, 1.0)"
        ),
        {"d": yesterday},
    )
    db_session.commit()
    resp = client.post("/api/v1/funding/rounds/round_expired_active/contribute", json={"amount_usd": 5})
    assert resp.status_code == 409
    assert "deadline" in resp.json()["detail"]


def test_round_deadline_parsing() -> None:
    from routers.funding import round_deadline_utc

    end_of_day = round_deadline_utc("2027-03-01")
    assert end_of_day.date() == date(2027, 3, 1) and end_of_day.hour == 23 and end_of_day.tzinfo is not None
    assert round_deadline_utc("2027-03-01T10:00:00Z") == datetime(2027, 3, 1, 10, tzinfo=timezone.utc)
    assert round_deadline_utc(date(2027, 3, 1)).hour == 23
    assert round_deadline_utc("soon") is None
    assert round_deadline_utc(None) is None
