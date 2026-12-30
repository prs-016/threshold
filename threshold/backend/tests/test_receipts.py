"""Verifiable donation receipts: lookup, on-chain verification (RPC mocked), badge.

No network: getTransaction answers are built from the instructions the fake
chain was asked to send.
"""
from __future__ import annotations

import hashlib
import json
import uuid
from datetime import datetime, timedelta, timezone

import pytest
from solders.keypair import Keypair
from sqlalchemy import text

from services import receipts as svc
from services.solana_service import MEMO_PROGRAM_ADDRESS
from tests.test_chain_and_limits import SIGNER, _future, chain, db_session, memo_only  # noqa: F401  (pytest fixtures)
from tests.test_solana_pay import FakeRpc, make_tx, new_signature

ROUND = "round_great_barrier_reef"
CONTRIBUTE = f"/api/v1/funding/rounds/{ROUND}/contribute"
EMAIL = "Donor.Private+receipt@example.org"


def b58encode(data: bytes) -> str:
    alphabet = svc._B58_ALPHABET
    num = int.from_bytes(data, "big")
    out = ""
    while num:
        num, rem = divmod(num, 58)
        out = alphabet[rem] + out
    return "1" * (len(data) - len(data.lstrip(b"\x00"))) + out


def parsed_tx(signature: str, instructions: list, signer: str | None = None, err=None) -> dict:
    """A getTransaction(jsonParsed) result for instructions the fake chain sent."""
    ixs = []
    for ix in instructions:
        if str(ix.program_id) == MEMO_PROGRAM_ADDRESS:
            ixs.append({"program": "spl-memo", "programId": MEMO_PROGRAM_ADDRESS, "parsed": bytes(ix.data).decode(), "stackHeight": None})
        else:
            ixs.append(
                {
                    "programId": str(ix.program_id),
                    "accounts": [str(a.pubkey) for a in ix.accounts],
                    "data": b58encode(bytes(ix.data)),
                    "stackHeight": None,
                }
            )
    return {
        "slot": 1,
        "blockTime": 1767000000,
        "meta": {"err": err, "preTokenBalances": [], "postTokenBalances": []},
        "transaction": {
            "signatures": [signature],
            "message": {
                "accountKeys": [{"pubkey": signer or str(SIGNER.pubkey()), "signer": True, "writable": True}],
                "instructions": ixs,
            },
        },
    }


class FakeTxs:
    def __init__(self, monkeypatch) -> None:
        self.txs: dict[str, dict] = {}
        self.calls: list[str] = []
        self.fail = False
        monkeypatch.setattr(svc, "fetch_transaction", self.fetch)

    def fetch(self, signature):
        self.calls.append(signature)
        if self.fail:
            raise RuntimeError("429 Too Many Requests")
        return self.txs.get(signature)


@pytest.fixture(autouse=True)
def _fresh_cache():
    svc.clear_cache()
    yield
    svc.clear_cache()


@pytest.fixture
def devnet(monkeypatch):
    from config import settings

    monkeypatch.setattr(settings, "solana_rpc_url", "https://api.devnet.solana.com")


@pytest.fixture
def txs(monkeypatch):
    return FakeTxs(monkeypatch)


def _contribute(client, amount=5, email=None):
    payload = {"amount_usd": amount}
    if email:
        payload["donor_email"] = email
    response = client.post(CONTRIBUTE, json=payload)
    assert response.status_code == 200, response.text
    return response.json()


def _receipt(client, receipt_id):
    return client.get(f"/api/v1/receipts/{receipt_id}")


# ── lookup and privacy ───────────────────────────────────────────────────────
def test_demo_pledge_receipt_has_no_donor_email(client, txs) -> None:
    body = _contribute(client, amount=7.25, email=EMAIL)
    response = _receipt(client, body["contribution_id"])
    assert response.status_code == 200
    receipt = response.json()
    assert receipt["receipt_id"] == body["contribution_id"] == receipt["contribution_id"]
    assert receipt["round_id"] == ROUND and receipt["region_id"] == "great_barrier_reef"
    assert receipt["region_name"] and receipt["round_title"]
    assert receipt["amount_usd"] == 7.25
    assert receipt["record_type"] == "mock" and receipt["on_chain"] is False
    assert receipt["tx_hash"] == body["blockchain_hash"] and receipt["explorer_url"] is None
    assert receipt["payment_tx"] is None
    assert receipt["verification"] == {"verified": None, "reason": "not on chain", "network": None, "cached": False}
    assert txs.calls == []  # nothing on chain, so no RPC call

    # Same receipt by the record's own hash.
    assert _receipt(client, body["blockchain_hash"]).json() == receipt

    badge = client.get(f"/api/v1/receipts/{body['contribution_id']}/badge.svg")
    assert badge.status_code == 200
    email_hash = hashlib.sha256(EMAIL.strip().lower().encode()).hexdigest()
    for text_out in (response.text, badge.text):
        for needle in (EMAIL, EMAIL.lower(), "Donor.Private", "example.org", email_hash, "donor_email"):
            assert needle not in text_out


def test_unknown_and_invalid_ids_are_404(client) -> None:
    for receipt_id in ("ctb_doesnotexist", "x" * 129, "ctb_%25", "ctb%", "a.b"):
        assert _receipt(client, receipt_id).status_code == 404
        assert client.get(f"/api/v1/receipts/{receipt_id}/badge.svg").status_code == 404


def test_like_wildcards_do_not_match_other_contributions(client) -> None:
    body = _contribute(client, amount=1)
    cid = body["contribution_id"]
    wildcard = cid[:-1] + "_"  # "_" is a LIKE wildcard; the parsed memo must still decide
    assert _receipt(client, wildcard).status_code == 404


def test_disbursement_records_are_not_receipts(client, db_session) -> None:
    tx_hash = f"mock_{uuid.uuid4().hex}"
    db_session.execute(
        text(
            "INSERT INTO solana_transactions (tx_hash, from_wallet, to_wallet, amount_usdc, memo, round_id, tranche,"
            " timestamp, status, record_type) VALUES (:h, 'w', 'c', 10, '{}', :r, 1, :t, 'mock_not_on_chain', 'mock')"
        ),
        {"h": tx_hash, "r": ROUND, "t": datetime.now(timezone.utc).isoformat()},
    )
    db_session.commit()
    assert _receipt(client, tx_hash).status_code == 404


# ── memo records ─────────────────────────────────────────────────────────────
def test_memo_record_verifies_and_is_cached(client, memo_only, devnet, txs) -> None:
    body = _contribute(client, amount=12.5)
    assert body["record_type"] == "memo"
    signature = body["blockchain_hash"]
    txs.txs[signature] = parsed_tx(signature, memo_only.sent[-1])

    receipt = _receipt(client, body["contribution_id"]).json()
    assert receipt["on_chain"] is True and receipt["record_type"] == "memo"
    assert receipt["explorer_url"] == f"https://explorer.solana.com/tx/{signature}?cluster=devnet"
    verification = receipt["verification"]
    assert verification["verified"] is True and verification["network"] == "Solana devnet"
    assert "matches" in verification["reason"] and verification["cached"] is False

    again = _receipt(client, signature).json()
    assert again["verification"]["verified"] is True and again["verification"]["cached"] is True
    assert txs.calls == [signature]  # second answer came from the 10-minute cache

    badge = client.get(f"/api/v1/receipts/{body['contribution_id']}/badge.svg")
    assert badge.headers["content-type"].startswith("image/svg+xml")
    assert "public" in badge.headers["cache-control"] and "max-age=600" in badge.headers["cache-control"]
    assert "Donated $12.50 to " in badge.text and "verified on Solana devnet" in badge.text
    assert "<script" not in badge.text.lower()


@pytest.mark.parametrize(
    "field, value, reason",
    [
        ("amount_usd", 999.0, "different amount"),
        ("round_id", "round_mekong_delta", "different round"),
        ("contribution_id", "ctb_someoneelse", "different contribution id"),
        ("kind", "disbursement", "not a contribution"),
    ],
)
def test_memo_mismatch_is_not_verified(client, memo_only, devnet, txs, field, value, reason) -> None:
    body = _contribute(client, amount=3)
    signature = body["blockchain_hash"]
    tx = parsed_tx(signature, memo_only.sent[-1])
    memo = json.loads(tx["transaction"]["message"]["instructions"][0]["parsed"])
    memo[field] = value
    tx["transaction"]["message"]["instructions"][0]["parsed"] = json.dumps(memo)
    txs.txs[signature] = tx
    verification = _receipt(client, body["contribution_id"]).json()["verification"]
    assert verification["verified"] is False and reason in verification["reason"]
    badge = client.get(f"/api/v1/receipts/{body['contribution_id']}/badge.svg").text
    assert "not verified" in badge


def test_memo_signed_by_someone_else_or_failed(client, memo_only, devnet, txs) -> None:
    body = _contribute(client, amount=2)
    signature = body["blockchain_hash"]
    txs.txs[signature] = parsed_tx(signature, memo_only.sent[-1], signer=str(Keypair().pubkey()))
    verification = _receipt(client, signature).json()["verification"]
    assert verification["verified"] is False and "signer" in verification["reason"]

    svc.clear_cache()
    txs.txs[signature] = parsed_tx(signature, memo_only.sent[-1], err={"InstructionError": [0, "Custom"]})
    verification = _receipt(client, signature).json()["verification"]
    assert verification["verified"] is False and "failed" in verification["reason"]


def test_rpc_error_not_found_and_mainnet(client, memo_only, devnet, txs, monkeypatch) -> None:
    body = _contribute(client, amount=4)
    signature = body["blockchain_hash"]

    txs.fail = True
    verification = _receipt(client, signature).json()["verification"]
    assert verification["verified"] is None and "RPC unavailable" in verification["reason"]
    _receipt(client, signature)
    assert txs.calls == [signature, signature]  # errors are not cached

    txs.fail = False
    verification = _receipt(client, signature).json()["verification"]  # unknown to the node
    assert verification["verified"] is None and "not found" in verification["reason"]

    from config import settings

    monkeypatch.setattr(settings, "solana_rpc_url", "https://api.mainnet-beta.solana.com")
    calls = len(txs.calls)
    verification = _receipt(client, signature).json()["verification"]
    assert verification["verified"] is None and "devnet" in verification["reason"]
    assert len(txs.calls) == calls  # never asks a mainnet RPC


def test_default_fetch_goes_through_the_service_rpc(client, memo_only, devnet) -> None:
    # conftest makes solana_service._rpc raise: the receipt still answers.
    body = _contribute(client, amount=1.5)
    verification = _receipt(client, body["contribution_id"]).json()["verification"]
    assert verification["verified"] is None and "RPC unavailable" in verification["reason"]


# ── program records ──────────────────────────────────────────────────────────
def test_program_record_verifies(client, chain, txs) -> None:
    chain.set_round(ROUND, deadline=_future())
    body = _contribute(client, amount=8.75)
    assert body["record_type"] == "program"
    signature = body["blockchain_hash"]
    txs.txs[signature] = parsed_tx(signature, chain.sent[-1])
    verification = _receipt(client, body["contribution_id"]).json()["verification"]
    assert verification["verified"] is True and "program record matches" in verification["reason"]


def test_program_record_mismatches(client, chain, txs, monkeypatch) -> None:
    from services import threshold_program as tp

    chain.set_round(ROUND, deadline=_future())
    body = _contribute(client, amount=9)
    signature = body["blockchain_hash"]
    ix = chain.sent[-1][0]

    data = bytearray(bytes(ix.data))
    data[16:24] = tp.usd_to_cents(1).to_bytes(8, "little")
    tx = parsed_tx(signature, chain.sent[-1])
    tx["transaction"]["message"]["instructions"][0]["data"] = b58encode(bytes(data))
    txs.txs[signature] = tx
    verification = _receipt(client, signature).json()["verification"]
    assert verification["verified"] is False and "different amount" in verification["reason"]

    svc.clear_cache()
    tx = parsed_tx(signature, chain.sent[-1])
    tx["transaction"]["message"]["instructions"][0]["accounts"][0] = str(Keypair().pubkey())
    txs.txs[signature] = tx
    verification = _receipt(client, signature).json()["verification"]
    assert verification["verified"] is False and "different round" in verification["reason"]

    svc.clear_cache()
    tx = parsed_tx(signature, chain.sent[-1])
    tx["transaction"]["message"]["instructions"][0]["programId"] = str(Keypair().pubkey())
    txs.txs[signature] = tx
    verification = _receipt(client, signature).json()["verification"]
    assert verification["verified"] is False and "no record_contribution" in verification["reason"]

    svc.clear_cache()
    from config import settings

    monkeypatch.setattr(settings, "solana_program_id", "")
    verification = _receipt(client, signature).json()["verification"]
    assert verification["verified"] is None and "SOLANA_PROGRAM_ID" in verification["reason"]


# ── Solana Pay ───────────────────────────────────────────────────────────────
def test_solana_pay_receipt_by_payment_signature(client, memo_only, devnet, txs, monkeypatch) -> None:
    rpc = FakeRpc(monkeypatch)
    created = client.post(f"/api/v1/funding/rounds/{ROUND}/solana-pay", json={"amount_usd": 6}).json()
    payment = rpc.pay(created)
    status = client.get(f"/api/v1/funding/solana-pay/{created['reference']}").json()
    assert status["status"] == "paid" and status["record_type"] == "memo"
    record_sig = status["record_tx_hash"]
    txs.txs[record_sig] = parsed_tx(record_sig, memo_only.sent[-1])

    by_payment = _receipt(client, payment).json()
    by_id = _receipt(client, created["contribution_id"]).json()
    by_record = _receipt(client, record_sig).json()
    for receipt in (by_payment, by_id, by_record):
        receipt["verification"].pop("cached")
    assert by_payment == by_id == by_record
    assert by_id["receipt_id"] == created["contribution_id"]
    assert by_id["tx_hash"] == record_sig and by_id["record_type"] == "memo"
    assert by_id["payment_tx"] == payment
    assert by_id["payment_explorer_url"] == f"https://explorer.solana.com/tx/{payment}?cluster=devnet"
    assert by_id["verification"]["verified"] is True


def test_solana_pay_transfer_without_a_record_checks_the_transfer(client, devnet, txs, db_session) -> None:
    """If only the donor's transfer is in the ledger, the transfer itself is checked."""
    recipient = str(Keypair().pubkey())
    reference = str(Keypair().pubkey())
    signature = new_signature()
    cid = f"ctb_{uuid.uuid4().hex[:16]}"
    from tests.test_solana_pay import MINT

    now = datetime.now(timezone.utc)
    db_session.execute(
        text(
            "INSERT INTO solana_pay_donations (reference, round_id, contribution_id, amount_usd, amount_base_units,"
            " recipient, mint, status, created_at, expires_at, paid_at, tx_signature, payer) VALUES"
            " (:ref, :r, :cid, 3, 3000000, :rec, :mint, 'paid', :now, :exp, :now, :sig, 'payer')"
        ),
        {"ref": reference, "r": ROUND, "cid": cid, "rec": recipient, "mint": MINT, "now": now.isoformat(),
         "exp": (now + timedelta(minutes=30)).isoformat(), "sig": signature},
    )
    memo = json.dumps({"app": "threshold", "kind": "solana_pay", "contribution_id": cid, "reference": reference},
                      separators=(",", ":"), sort_keys=True)
    db_session.execute(
        text(
            "INSERT INTO solana_transactions (tx_hash, from_wallet, to_wallet, amount_usdc, memo, round_id, tranche,"
            " timestamp, status, record_type) VALUES (:h, 'payer', :rec, 3, :memo, :r, 0, :t, 'submitted_on_chain',"
            " 'solana_pay')"
        ),
        {"h": signature, "rec": recipient, "memo": memo, "r": ROUND, "t": now.isoformat()},
    )
    db_session.commit()
    txs.txs[signature] = make_tx(reference=reference, recipient=recipient, amount_base_units=3_000_000, signature=signature)

    receipt = _receipt(client, cid).json()
    assert receipt["record_type"] == "solana_pay" and receipt["tx_hash"] == signature
    assert receipt["payment_tx"] == signature
    assert receipt["verification"]["verified"] is True

    svc.clear_cache()
    txs.txs[signature] = make_tx(reference=reference, recipient=recipient, amount_base_units=1, signature=signature)
    verification = _receipt(client, signature).json()["verification"]
    assert verification["verified"] is False and "amount_mismatch" in verification["reason"]


# ── badge and helpers ────────────────────────────────────────────────────────
def test_badge_escapes_the_region_name() -> None:
    svg = svc.badge_svg(
        {"amount_usd": 5, "region_name": '<script>alert("x")</script> & co', "verification": {"verified": None}}
    )
    assert "<script" not in svg and "&lt;script&gt;" in svg and "&amp; co" in svg
    assert "Donated $5 to " in svg and "· recorded" in svg
    long = svc.badge_text({"amount_usd": 1234.5, "region_name": "R" * 80, "verification": {"verified": True}})
    assert long.startswith("Donated $1,234.50 to ") and "R" * 40 not in long


def test_b58decode_round_trip() -> None:
    key = Keypair()
    assert svc.b58decode(str(key.pubkey())) == bytes(key.pubkey())
    assert svc.b58decode(b58encode(b"\x00\x00abc")) == b"\x00\x00abc"
    with pytest.raises(ValueError):
        svc.b58decode("0OIl")
