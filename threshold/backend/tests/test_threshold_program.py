"""Python client for the THRESHOLD Anchor program: encoding, PDAs, decoding.

The expected bytes below were produced offline by the Node client
(threshold/blockchain/client/interact.js, via @coral-xyz/anchor's encoder)
for the same fixed inputs, so these tests prove the Python encoder matches it.
"""
from __future__ import annotations

import hashlib
import json
import struct
from pathlib import Path

import pytest
from solders.keypair import Keypair
from solders.pubkey import Pubkey

from services import threshold_program as tp

IDL_PATH = Path(__file__).resolve().parents[2] / "blockchain" / "idl" / "threshold_fund.json"
PROGRAM_ID = Pubkey.from_string("Fg6PaFpoGXkYsidMpWxTWqkZUNkqYt6M8oR9P4K6qS11")
AUTHORITY = Keypair.from_seed(bytes(range(1, 33)))
CHARITY = Keypair.from_seed(bytes([7] * 32)).pubkey()

# ---- Fixed expectations copied from the Node client's output ----
NODE = {
    "authority": "9C6hybhQ6Aycep9jaUnP6uL9ZYvDjUp1aSkFWPUFJtpj",
    "charity": "GmaDrppBC7P5ARKV8g3djiwP89vz1jLK23V2GBjuAEGB",
    "round_pda": "DC1BrT4hqrE8ySArAqfezgocEojJ36vSzadAV7RNuoKU",
    "contribution_pda": "9Fq7oBsDaUT1p8aqCV9yydrWKF1wKsjUVbX2wj2M7asf",
    "init": (
        "2b87135d0ee183bccb04fb711f0100001200000067726561745f626172726965725f7265656680f0fa0200"
        "00000000b33f710000000001000000ea4a6c63e29c520abef5507b132ec5f9954776aebebe7b92421eea69"
        "1446d22c281e1e"
    ),
    "contrib": (
        "79378fae552468e42a00000000000000c409000000000000333ddf3fcc1e1bfd2c62fc251f9f824243d24d"
        "9c058d8b79d92e5c715721f3cc"
    ),
    "disburse": "9960967c3bfa2f0f01",
    "report": "31edd81ca47bc6b606000000616263313233",
}


def _metas(ix):
    return [[str(a.pubkey), a.is_signer, a.is_writable] for a in ix.accounts]


def test_fixed_keys_match_node() -> None:
    assert str(AUTHORITY.pubkey()) == NODE["authority"]
    assert str(CHARITY) == NODE["charity"]


@pytest.mark.skipif(not IDL_PATH.exists(), reason="blockchain/idl not present (backend-only checkout)")
def test_discriminators_match_idl() -> None:
    idl = json.loads(IDL_PATH.read_text())
    assert idl["address"] == str(PROGRAM_ID)
    for ix in idl["instructions"]:
        assert tp.DISCRIMINATORS[ix["name"]] == bytes(ix["discriminator"]), ix["name"]
    accounts = {a["name"]: bytes(a["discriminator"]) for a in idl["accounts"]}
    assert accounts["FundingRound"] == tp.FUNDING_ROUND_ACCOUNT_DISCRIMINATOR
    args = {ix["name"]: [a["name"] for a in ix["args"]] for ix in idl["instructions"]}
    assert args["initialize_round"] == [
        "round_id", "region_id", "target_amount", "deadline", "charity_wallets", "tranche_percentages",
    ]
    assert args["record_contribution"] == ["contribution_id", "amount", "donor_hash"]


def test_initialize_round_matches_node() -> None:
    ix, pda = tp.initialize_round_ix(
        PROGRAM_ID,
        AUTHORITY.pubkey(),
        round_id=1234567890123,
        region_id="great_barrier_reef",
        target_amount=50_000_000,
        deadline=1_900_000_000,
        charity_wallets=[CHARITY],
        tranche_percentages=(40, 30, 30),
    )
    assert str(pda) == NODE["round_pda"]
    assert bytes(ix.data).hex() == NODE["init"]
    assert ix.program_id == PROGRAM_ID
    assert _metas(ix) == [
        [NODE["round_pda"], False, True],
        [NODE["authority"], True, True],
        ["11111111111111111111111111111111", False, False],
    ]


def test_record_contribution_matches_node() -> None:
    round_pda = Pubkey.from_string(NODE["round_pda"])
    ix, pda = tp.record_contribution_ix(
        PROGRAM_ID,
        AUTHORITY.pubkey(),
        round_pda,
        contribution_id=42,
        amount=2500,
        donor_hash=hashlib.sha256(b"donor@example.com").digest(),
    )
    assert str(pda) == NODE["contribution_pda"]
    assert bytes(ix.data).hex() == NODE["contrib"]
    assert _metas(ix) == [
        [NODE["round_pda"], False, True],
        [NODE["authority"], True, True],
        [NODE["contribution_pda"], False, True],
        ["11111111111111111111111111111111", False, False],
    ]


def test_authority_instructions_match_node() -> None:
    round_pda = Pubkey.from_string(NODE["round_pda"])
    dis = tp.disburse_tranche_ix(PROGRAM_ID, AUTHORITY.pubkey(), round_pda, 1)
    assert bytes(dis.data).hex() == NODE["disburse"]
    assert _metas(dis) == [[NODE["round_pda"], False, True], [NODE["authority"], True, False]]
    rep = tp.submit_progress_report_ix(PROGRAM_ID, AUTHORITY.pubkey(), round_pda, "abc123")
    assert bytes(rep.data).hex() == NODE["report"]


def test_instruction_input_validation() -> None:
    round_pda = Pubkey.from_string(NODE["round_pda"])
    with pytest.raises(ValueError):
        tp.disburse_tranche_ix(PROGRAM_ID, AUTHORITY.pubkey(), round_pda, 3)
    with pytest.raises(ValueError):
        tp.submit_progress_report_ix(PROGRAM_ID, AUTHORITY.pubkey(), round_pda, "not-alnum!")
    with pytest.raises(ValueError):
        tp.record_contribution_ix(PROGRAM_ID, AUTHORITY.pubkey(), round_pda, contribution_id=1, amount=1, donor_hash=b"x")
    with pytest.raises(ValueError):
        tp.initialize_round_ix(
            PROGRAM_ID, AUTHORITY.pubkey(), round_id=1, region_id="r", target_amount=1, deadline=1,
            charity_wallets=[], tranche_percentages=(40, 30, 30),
        )


def test_id_mapping_is_stable_sha256_le() -> None:
    assert tp.to_u64_id("round_great_barrier_reef") == 16145966085319764344
    expected = int.from_bytes(hashlib.sha256(b"ctb_0000000000000001").digest()[:8], "little")
    assert tp.to_u64_id("ctb_0000000000000001") == expected == 17711294894238386642
    assert tp.usd_to_cents(25.005) in (2500, 2501)
    assert tp.usd_to_cents(12.34) == 1234
    assert tp.program_region_id("great barrier/reef") == "great_barrier_reef"
    assert len(tp.program_region_id("x" * 50)) == 32
    report = tp.report_hash_for("round_a", 1)
    assert len(report) == 64 and report.isalnum()
    # Donor hash never contains the email or any donor detail.
    assert tp.donor_hash_for("ctb_1") == hashlib.sha256(b"threshold-contribution:ctb_1").digest()


def encode_funding_round(
    *,
    round_id: int = 7,
    region_id: str = "great_barrier_reef",
    authority: Pubkey = AUTHORITY.pubkey(),
    target: int = 100_000,
    raised: int = 0,
    deadline: int = 4_000_000_000,
    status: int = 0,
    wallets: tuple = (CHARITY,),
    percentages: tuple = (40, 30, 30),
    released: tuple = (False, False, False),
    report: str | None = None,
    pre: int | None = None,
    post: int | None = None,
    reports: int = 0,
) -> bytes:
    """Borsh layout of the FundingRound account in lib.rs (used to fake RPC reads)."""
    out = tp.FUNDING_ROUND_ACCOUNT_DISCRIMINATOR + bytes([254])
    out += struct.pack("<Q", round_id)
    raw = region_id.encode()
    out += struct.pack("<I", len(raw)) + raw
    out += bytes(authority) + struct.pack("<QQq", target, raised, deadline) + bytes([status])
    out += struct.pack("<I", len(wallets)) + b"".join(bytes(w) for w in wallets)
    out += bytes(percentages) + bytes(int(r) for r in released)
    out += (b"\x01" + struct.pack("<I", len(report)) + report.encode()) if report else b"\x00"
    out += (b"\x01" + bytes([pre])) if pre is not None else b"\x00"
    out += (b"\x01" + bytes([post])) if post is not None else b"\x00"
    out += bytes([reports])
    return out + bytes(40)  # trailing zero padding, as in a real allocated account


def test_decode_funding_round() -> None:
    state = tp.decode_funding_round(
        encode_funding_round(status=2, raised=5000, released=(True, False, False), report="abc", pre=40, reports=1)
    )
    assert state.round_id == 7
    assert state.region_id == "great_barrier_reef"
    assert state.authority == NODE["authority"]
    assert state.status == "deploying"
    assert state.raised_amount == 5000
    assert state.charity_wallets == [NODE["charity"]]
    assert state.tranche_percentages == [40, 30, 30]
    assert state.tranche_released == [True, False, False]
    assert state.released_count == 1 and state.next_tranche == 1
    assert state.progress_report_hash == "abc" and state.pre_score == 40 and state.post_score is None
    assert state.progress_reports == 1
    with pytest.raises(ValueError):
        tp.decode_funding_round(b"\x00" * 64)
