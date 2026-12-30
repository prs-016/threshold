"""Solana Pay donations: URL building, transfer validation over getTransaction
(jsonParsed) fixtures, the RPC adapters, and the two endpoints with the RPC
mocked. No network is reached.
"""
from __future__ import annotations

import copy
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlsplit

import pytest
from solders.keypair import Keypair
from solders.pubkey import Pubkey
from sqlalchemy import text

from services import solana_pay as sp
from services.solana_service import solana_service
from tests.test_chain_and_limits import SIGNER, chain, memo_only  # noqa: F401  (pytest fixtures)

FIXTURE = json.loads((Path(__file__).parent / "fixtures" / "solana_pay_transfer_tx.json").read_text())
TX = FIXTURE["transaction"]
MINT = FIXTURE["mint"]
RECIPIENT = FIXTURE["recipient"]
REFERENCE = FIXTURE["reference"]
PAYER = FIXTURE["payer"]
TREASURY = str(Keypair.from_seed(bytes([21] * 32)).pubkey())
ROUND = "round_great_barrier_reef"


def make_tx(*, reference: str, recipient: str, amount_base_units: int, signature: str, mint: str = MINT) -> dict:
    """The fixture transfer, re-pointed at another reference / recipient / amount."""
    tx = copy.deepcopy(TX)
    tx["transaction"]["signatures"] = [signature]
    keys = tx["transaction"]["message"]["accountKeys"]
    keys[4]["pubkey"] = reference
    for key in ("preTokenBalances", "postTokenBalances"):
        for bal in tx["meta"][key]:
            bal["mint"] = mint
            if bal["accountIndex"] == 2:
                bal["owner"] = recipient
    pre = int(tx["meta"]["preTokenBalances"][1]["uiTokenAmount"]["amount"])
    tx["meta"]["postTokenBalances"][1]["uiTokenAmount"]["amount"] = str(pre + amount_base_units)
    return tx


def new_signature() -> str:
    return str(Keypair().sign_message(b"spay"))


# ── amounts and URL ──────────────────────────────────────────────────────────
@pytest.mark.parametrize(
    "value, expected",
    [(25, "25"), (25.0, "25"), (0.5, "0.5"), ("1.250", "1.25"), (100, "100"), (0.01, "0.01"), (1e-6, "0.000001")],
)
def test_format_amount(value, expected) -> None:
    assert sp.format_amount(value) == expected


def test_base_units() -> None:
    assert sp.to_base_units("25") == 25_000_000
    assert sp.to_base_units("0.000001") == 1
    with pytest.raises(ValueError):
        sp.to_base_units("0.0000001")
    with pytest.raises(ValueError):
        sp.to_base_units("nan")
    with pytest.raises(ValueError):
        sp.format_amount(-1)


def test_transfer_url_matches_the_spec_example() -> None:
    # Example from https://docs.solanapay.com/spec (SPL token transfer request).
    url = sp.build_transfer_url(
        "mvines9iiHiQTysrwkJjGf2gb9Ex9jXJX8ns3qwf2kN",
        amount="0.01",
        spl_token="EPjFWdd5AufqSSqeM2qN1xzybapC8G4wEGGkZwyTDt1v",
        references=["82ZJ7nbGpixjeDCmEhUcmwXYfvurzAgGdtSMuHnUgyny"],
        label="Michael",
        message="Thanks for all the fish",
        memo="OrderId12345",
    )
    assert url == (
        "solana:mvines9iiHiQTysrwkJjGf2gb9Ex9jXJX8ns3qwf2kN?amount=0.01"
        "&spl-token=EPjFWdd5AufqSSqeM2qN1xzybapC8G4wEGGkZwyTDt1v"
        "&reference=82ZJ7nbGpixjeDCmEhUcmwXYfvurzAgGdtSMuHnUgyny"
        "&label=Michael&message=Thanks%20for%20all%20the%20fish&memo=OrderId12345"
    )
    assert sp.build_transfer_url("mvines9iiHiQTysrwkJjGf2gb9Ex9jXJX8ns3qwf2kN") == (
        "solana:mvines9iiHiQTysrwkJjGf2gb9Ex9jXJX8ns3qwf2kN"
    )


def test_transfer_url_encodes_reserved_characters() -> None:
    url = sp.build_transfer_url(TREASURY, amount=5, label="A&B", message="Reef? #1 / café", memo="x=y&z")
    query = urlsplit(url).query
    assert "&label=A%26B&" in url and "message=Reef%3F%20%231%20%2F%20caf%C3%A9" in url
    assert parse_qs(query)["memo"] == ["x=y&z"]
    assert [p.split("=")[0] for p in query.split("&")] == ["amount", "label", "message", "memo"]
    with pytest.raises(ValueError):
        sp.build_transfer_url("")


# ── signature selection and transfer validation ──────────────────────────────
def test_pick_signatures_keeps_confirmed_successes_oldest_first() -> None:
    results = [
        {"signature": "new", "err": None, "confirmationStatus": "finalized"},
        {"signature": "failed", "err": {"InstructionError": [0, "Custom"]}, "confirmationStatus": "finalized"},
        {"signature": "processed", "err": None, "confirmationStatus": "processed"},
        {"signature": "old", "err": None, "confirmationStatus": "confirmed"},
    ]
    assert sp.pick_signatures(results) == ["old", "new"]
    assert sp.pick_signatures(FIXTURE["signatures_for_address"]) == [TX["transaction"]["signatures"][0]]
    assert sp.pick_signatures(None) == []


def _validate(tx, **overrides):
    args = {"recipient": RECIPIENT, "mint": MINT, "amount_base_units": 25_000_000, "reference": REFERENCE}
    args.update(overrides)
    return sp.validate_transfer(tx, **args)


def test_validate_fixture_transfer() -> None:
    valid = _validate(TX)
    assert valid.signature == TX["transaction"]["signatures"][0]
    assert valid.payer == PAYER
    assert valid.amount_base_units == 25_000_000
    assert valid.slot == 330000123 and valid.block_time == 1767052800


@pytest.mark.parametrize(
    "mutate, overrides, reason",
    [
        (lambda tx: tx["meta"].update(err={"InstructionError": [1, {"Custom": 1}]}), {}, "transaction_failed"),
        (lambda tx: None, {"reference": str(Keypair().pubkey())}, "reference_missing"),
        (lambda tx: None, {"amount_base_units": 25_000_001}, "amount_mismatch"),
        (lambda tx: None, {"recipient": TREASURY}, "recipient_not_credited"),
        (lambda tx: None, {"mint": "EPjFWdd5AufqSSqeM2qN1xzybapC8G4wEGGkZwyTDt1v"}, "wrong_mint"),
        (lambda tx: tx.pop("meta"), {}, "not_found"),
    ],
)
def test_validate_rejects(mutate, overrides, reason) -> None:
    tx = copy.deepcopy(TX)
    mutate(tx)
    with pytest.raises(sp.TransferInvalid) as info:
        _validate(tx, **overrides)
    assert info.value.reason == reason
    with pytest.raises(sp.TransferInvalid) as info:
        _validate(None)
    assert info.value.reason == "not_found"


def test_validate_when_the_wallet_creates_the_recipient_token_account() -> None:
    tx = copy.deepcopy(TX)
    tx["meta"]["preTokenBalances"] = [b for b in tx["meta"]["preTokenBalances"] if b["accountIndex"] != 2]
    tx["meta"]["postTokenBalances"][1]["uiTokenAmount"]["amount"] = "25000000"
    assert _validate(tx).amount_base_units == 25_000_000


def test_validate_plain_json_encoding() -> None:
    tx = copy.deepcopy(TX)
    message = tx["transaction"]["message"]
    message["accountKeys"] = [k["pubkey"] for k in message["accountKeys"]]
    message["header"] = {"numRequiredSignatures": 1, "numReadonlySignedAccounts": 0, "numReadonlyUnsignedAccounts": 4}
    assert _validate(tx).payer == PAYER


def test_find_valid_transfer_skips_mismatches() -> None:
    wrong = make_tx(reference=REFERENCE, recipient=RECIPIENT, amount_base_units=1_000_000, signature="wrongsig")
    loads = {"wrongsig": wrong, TX["transaction"]["signatures"][0]: TX}
    results = [
        {"signature": TX["transaction"]["signatures"][0], "err": None, "confirmationStatus": "confirmed"},
        {"signature": "wrongsig", "err": None, "confirmationStatus": "finalized"},
    ]
    valid, rejected = sp.find_valid_transfer(
        results, loads.get, recipient=RECIPIENT, mint=MINT, amount_base_units=25_000_000, reference=REFERENCE
    )
    assert valid.signature == TX["transaction"]["signatures"][0] and rejected == ["amount_mismatch"]
    none, rejected = sp.find_valid_transfer(
        results[1:], loads.get, recipient=RECIPIENT, mint=MINT, amount_base_units=25_000_000, reference=REFERENCE
    )
    assert none is None and rejected == ["amount_mismatch"]


# ── RPC adapters (solana-py response objects, fake client) ───────────────────
def test_rpc_adapters_return_rpc_shaped_dicts(monkeypatch) -> None:
    import asyncio

    from solders.rpc.responses import GetSignaturesForAddressResp, GetTransactionResp

    calls = {}

    class FakeClient:
        async def get_signatures_for_address(self, address, limit=None, commitment=None):
            calls["sigs"] = (str(address), limit, commitment)
            return GetSignaturesForAddressResp.from_json(
                json.dumps({"jsonrpc": "2.0", "id": 1, "result": FIXTURE["signatures_for_address"]})
            )

        async def get_transaction(self, sig, encoding="json", commitment=None, max_supported_transaction_version=None):
            calls["tx"] = (str(sig), encoding, commitment, max_supported_transaction_version)
            return GetTransactionResp.from_json(json.dumps({"jsonrpc": "2.0", "id": 1, "result": TX}))

    monkeypatch.setattr(solana_service, "_rpc", lambda call: asyncio.run(call(FakeClient())))
    sigs = sp.fetch_signatures(REFERENCE)
    tx = sp.fetch_transaction(sigs[0]["signature"])
    assert calls["sigs"] == (REFERENCE, sp.SIGNATURE_LIMIT, "confirmed")
    assert calls["tx"] == (TX["transaction"]["signatures"][0], "jsonParsed", "confirmed", 0)
    assert sp.validate_transfer(tx, recipient=RECIPIENT, mint=MINT, amount_base_units=25_000_000, reference=REFERENCE)


# ── endpoints ────────────────────────────────────────────────────────────────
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


class FakeRpc:
    """Signatures per reference and transactions per signature."""

    def __init__(self, monkeypatch) -> None:
        self.sigs: dict[str, list[dict]] = {}
        self.txs: dict[str, dict] = {}
        self.fail = False
        monkeypatch.setattr(sp, "fetch_signatures", self.fetch_signatures)
        monkeypatch.setattr(sp, "fetch_transaction", self.txs.get)

    def fetch_signatures(self, reference):
        if self.fail:
            raise RuntimeError("429 Too Many Requests")
        return self.sigs.get(reference, [])

    def pay(self, created: dict, *, amount_base_units: int | None = None, signature: str | None = None) -> str:
        signature = signature or new_signature()
        self.sigs.setdefault(created["reference"], []).insert(
            0, {"signature": signature, "err": None, "confirmationStatus": "confirmed"}
        )
        self.txs[signature] = make_tx(
            reference=created["reference"],
            recipient=created["recipient"],
            amount_base_units=amount_base_units if amount_base_units is not None else int(round(created["amount_usd"] * 1e6)),
            signature=signature,
        )
        return signature


@pytest.fixture
def rpc(monkeypatch):
    return FakeRpc(monkeypatch)


def _raised(client, round_id=ROUND) -> float:
    return client.get(f"/api/v1/funding/rounds/{round_id}").json()["raised_amount"]


def _create(client, amount=25, round_id=ROUND):
    return client.post(f"/api/v1/funding/rounds/{round_id}/solana-pay", json={"amount_usd": amount})


def test_not_configured_is_409(client) -> None:
    # No SOLANA_PAY_RECIPIENT and only the ephemeral signer.
    response = _create(client)
    assert response.status_code == 409
    assert response.json()["detail"].startswith("Solana Pay not configured")


@pytest.mark.parametrize(
    "field, value, fragment",
    [
        ("solana_pay_recipient", "not-a-pubkey", "SOLANA_PAY_RECIPIENT"),
        ("solana_rpc_url", "https://api.mainnet-beta.solana.com", "devnet only"),
        ("solana_usdc_mint", "", "SOLANA_USDC_MINT"),
    ],
)
def test_misconfiguration_is_409(client, treasury, monkeypatch, field, value, fragment) -> None:
    from config import settings

    monkeypatch.setattr(settings, field, value)
    response = _create(client)
    assert response.status_code == 409 and fragment in response.json()["detail"]


def test_create_returns_a_spec_transfer_url(client, treasury, db_session) -> None:
    response = _create(client, amount=25.5)
    assert response.status_code == 200
    body = response.json()
    Pubkey.from_string(body["reference"])
    parts = urlsplit(body["url"])
    assert parts.scheme == "solana" and parts.path == TREASURY
    query = parse_qs(parts.query)
    assert query["amount"] == ["25.5"] and body["amount"] == "25.5"
    assert query["spl-token"] == [MINT] and query["reference"] == [body["reference"]]
    assert query["label"] == ["THRESHOLD"] and query["memo"] == [f"threshold:{body['contribution_id']}"]
    assert unquote(parts.query.split("message=")[1].split("&")[0]).startswith("Donation to ")
    assert body["status"] == "pending" and body["network"] == "devnet"
    expires = datetime.fromisoformat(body["expires_at"]) - datetime.fromisoformat(body["created_at"])
    assert expires == timedelta(minutes=30)
    row = db_session.execute(
        text("SELECT status, amount_base_units, recipient FROM solana_pay_donations WHERE reference = :r"),
        {"r": body["reference"]},
    ).fetchone()
    assert tuple(row) == ("pending", 25_500_000, TREASURY)
    assert _create(client).json()["reference"] != body["reference"]  # fresh every time


def test_defaults_to_the_configured_signer(client, memo_only) -> None:
    body = _create(client).json()
    assert body["recipient"] == str(SIGNER.pubkey())


def test_create_validation(client, treasury) -> None:
    assert _create(client, round_id="round_baltic_sea_2025").status_code == 409  # closed
    assert _create(client, round_id="nope").status_code == 404
    assert _create(client, amount=0).status_code == 422
    assert _create(client, amount=10_001).status_code == 422  # demo-mode cap


def test_create_is_rate_limited(client, treasury) -> None:
    codes = [_create(client, amount=1).status_code for _ in range(6)]
    assert codes == [200] * 5 + [429]


def test_status_pending_unknown_and_rpc_errors(client, treasury, rpc) -> None:
    assert client.get(f"/api/v1/funding/solana-pay/{REFERENCE}").status_code == 404
    created = _create(client).json()
    status = client.get(f"/api/v1/funding/solana-pay/{created['reference']}").json()
    assert status["status"] == "pending" and status["signature"] is None and status["check_error"] is None
    rpc.fail = True
    status = client.get(f"/api/v1/funding/solana-pay/{created['reference']}").json()
    assert status["status"] == "pending" and "RPC unavailable" in status["check_error"]


def test_paid_once_credits_the_round_and_writes_the_ledger(client, treasury, rpc) -> None:
    before = _raised(client)
    volume_before = client.get("/api/v1/fund/transparency").json()["total_volume_usd"]
    created = _create(client, amount=12.34).json()
    signature = rpc.pay(created)

    status = client.get(f"/api/v1/funding/solana-pay/{created['reference']}").json()
    assert status["status"] == "paid" and status["signature"] == signature
    assert status["payer"] == PAYER
    assert status["explorer_url"] == f"https://explorer.solana.com/tx/{signature}?cluster=devnet"
    assert status["record_type"] == "mock" and status["record_tx_hash"].startswith("mock_")
    assert status["raised_amount"] == pytest.approx(before + 12.34)

    again = client.get(f"/api/v1/funding/solana-pay/{created['reference']}").json()
    assert again["status"] == "paid" and _raised(client) == pytest.approx(before + 12.34)  # idempotent

    ledger = client.get("/api/v1/fund/ledger", params={"round_id": ROUND}).json()
    payment = next(r for r in ledger if r["tx_hash"] == signature)
    assert payment["record_type"] == "solana_pay" and payment["on_chain"] is True
    assert payment["explorer_url"] == status["explorer_url"] and payment["amount_usd"] == pytest.approx(12.34)
    assert any(r["tx_hash"] == status["record_tx_hash"] for r in ledger)
    # The payment row and its record are the same money: counted once.
    volume = client.get("/api/v1/fund/transparency").json()["total_volume_usd"]
    assert volume == pytest.approx(volume_before + 12.34)


def test_wrong_amount_is_not_credited(client, treasury, rpc) -> None:
    before = _raised(client)
    created = _create(client, amount=10).json()
    rpc.pay(created, amount_base_units=9_000_000)
    status = client.get(f"/api/v1/funding/solana-pay/{created['reference']}").json()
    assert status["status"] == "pending" and "amount_mismatch" in status["check_error"]
    assert _raised(client) == pytest.approx(before)


def test_one_transaction_cannot_pay_two_donations(client, treasury, rpc) -> None:
    first = _create(client, amount=3).json()
    second = _create(client, amount=3).json()
    signature = rpc.pay(first)
    # The same transaction, as if it also carried the second reference.
    rpc.sigs[second["reference"]] = list(rpc.sigs[first["reference"]])
    rpc.txs[signature]["transaction"]["message"]["accountKeys"].append(
        {"pubkey": second["reference"], "signer": False, "writable": False, "source": "transaction"}
    )
    assert client.get(f"/api/v1/funding/solana-pay/{first['reference']}").json()["status"] == "paid"
    other = client.get(f"/api/v1/funding/solana-pay/{second['reference']}").json()
    assert other["status"] == "pending" and "already counted" in other["check_error"]


def test_expiry_and_late_payment(client, treasury, rpc, db_session) -> None:
    created = _create(client, amount=2).json()
    past = (datetime.now(timezone.utc) - timedelta(minutes=1)).isoformat()
    db_session.execute(
        text("UPDATE solana_pay_donations SET expires_at = :p WHERE reference = :r"), {"p": past, "r": created["reference"]}
    )
    db_session.commit()
    assert client.get(f"/api/v1/funding/solana-pay/{created['reference']}").json()["status"] == "expired"
    # Tokens that arrive after the window still move, so they are still credited.
    rpc.pay(created)
    assert client.get(f"/api/v1/funding/solana-pay/{created['reference']}").json()["status"] == "paid"


def test_status_checks_are_throttled_per_reference(client, treasury, rpc, monkeypatch) -> None:
    import routers.solana_pay as router

    calls = []
    real = rpc.fetch_signatures
    monkeypatch.setattr(sp, "fetch_signatures", lambda ref: calls.append(ref) or real(ref))
    monkeypatch.setattr(router, "MIN_CHECK_INTERVAL_S", 60.0)
    created = _create(client, amount=1).json()
    for _ in range(3):
        assert client.get(f"/api/v1/funding/solana-pay/{created['reference']}").json()["status"] == "pending"
    assert calls == [created["reference"]]


def test_new_requests_expire_stale_pending_rows(client, treasury, db_session) -> None:
    created = _create(client, amount=1).json()
    db_session.execute(
        text("UPDATE solana_pay_donations SET expires_at = '2000-01-01T00:00:00+00:00' WHERE reference = :r"),
        {"r": created["reference"]},
    )
    db_session.commit()
    _create(client, amount=1)
    db_session.expire_all()
    status = db_session.execute(
        text("SELECT status FROM solana_pay_donations WHERE reference = :r"), {"r": created["reference"]}
    ).scalar()
    assert status == "expired"


def test_paid_donation_is_recorded_on_the_program(client, chain, rpc) -> None:
    """With SOLANA_PROGRAM_ID set and the round open on chain, the record goes through record_contribution."""
    from tests.test_chain_and_limits import _future

    chain.set_round(ROUND, deadline=_future())
    created = _create(client, amount=4).json()
    assert created["recipient"] == str(SIGNER.pubkey())
    signature = rpc.pay(created)
    status = client.get(f"/api/v1/funding/solana-pay/{created['reference']}").json()
    assert status["status"] == "paid" and status["signature"] == signature
    assert status["record_type"] == "program" and status["record_explorer_url"].startswith("https://explorer.solana.com/tx/")


def test_paid_donation_memo_links_the_payment(client, memo_only, rpc, db_session) -> None:
    created = _create(client, amount=6).json()
    signature = rpc.pay(created)
    status = client.get(f"/api/v1/funding/solana-pay/{created['reference']}").json()
    assert status["record_type"] == "memo"
    memo = db_session.execute(
        text("SELECT memo FROM solana_transactions WHERE tx_hash = :h"), {"h": status["record_tx_hash"]}
    ).scalar()
    assert json.loads(memo)["payment_tx"] == signature
    assert json.loads(memo)["contribution_id"] == created["contribution_id"]


@pytest.fixture
def db_session(client):
    from database import SessionLocal

    session = SessionLocal()
    yield session
    session.rollback()
    session.close()
