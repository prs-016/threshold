"""Python client for the THRESHOLD Anchor program (threshold_fund).

Builds the program's instructions with solders, without anchorpy:

- Instruction data = the 8-byte Anchor discriminator from the IDL
  (threshold/blockchain/idl/threshold_fund.json) followed by the Borsh-encoded
  arguments in IDL order.
- PDAs use the exact seeds from programs/threshold_fund/src/lib.rs:
    funding round: ["round", authority, round_id as u64 little-endian]
    contribution:  ["contribution", round_pda, contribution_id as u64 LE]
- The discriminators are kept as constants here because the Docker image ships
  only backend/ (not blockchain/). tests/test_threshold_program.py checks them
  against the IDL and checks the encoded bytes against the Node client.

Id mapping (backend string ids -> program u64 ids):
    to_u64_id(s) = first 8 bytes of sha256(utf-8 s), read as little-endian u64.
  So "round_great_barrier_reef" always maps to the same on-chain round, and a
  contribution id like "ctb_0123abcd..." maps to a stable contribution PDA.

Units: amounts are US cents (u64). The donor hash written on chain is
sha256("threshold-contribution:" + contribution id), so no donor email or other
personal data is ever published.

Nothing here does network I/O; solana_service sends what this module builds.
"""
from __future__ import annotations

import hashlib
import re
import struct
from dataclasses import dataclass
from typing import Optional, Sequence

from solders.instruction import AccountMeta, Instruction
from solders.pubkey import Pubkey

SYSTEM_PROGRAM_ID = Pubkey.from_string("11111111111111111111111111111111")

ROUND_SEED = b"round"
CONTRIBUTION_SEED = b"contribution"

# Anchor discriminators, copied from idl/threshold_fund.json (verified by tests).
DISCRIMINATORS: dict[str, bytes] = {
    "initialize_round": bytes([43, 135, 19, 93, 14, 225, 131, 188]),
    "record_contribution": bytes([121, 55, 143, 174, 85, 36, 104, 228]),
    "submit_progress_report": bytes([49, 237, 216, 28, 164, 123, 198, 182]),
    "disburse_tranche": bytes([153, 96, 150, 124, 59, 250, 47, 15]),
    "record_impact": bytes([108, 45, 184, 238, 125, 181, 251, 78]),
}
FUNDING_ROUND_ACCOUNT_DISCRIMINATOR = bytes([137, 235, 160, 80, 252, 185, 180, 4])

# Limits mirrored from programs/threshold_fund/src/logic.rs.
TRANCHE_COUNT = 3
MAX_REGION_ID_LEN = 32
MAX_CHARITIES = 8
MAX_REPORT_HASH_LEN = 64
MAX_ROUND_DURATION_SECS = 366 * 24 * 60 * 60
DEFAULT_TRANCHES = (40, 30, 30)

ROUND_STATUSES = ("open", "funded", "deploying", "closed")

U64_MAX = 2**64 - 1


# ----------------------------------------------------------------- id helpers
def to_u64_id(value: str) -> int:
    """Stable u64 for a backend string id: sha256(value)[:8] as little-endian."""
    return int.from_bytes(hashlib.sha256(value.encode("utf-8")).digest()[:8], "little")


def usd_to_cents(amount_usd: float) -> int:
    cents = int(round(float(amount_usd) * 100))
    if cents < 0 or cents > U64_MAX:
        raise ValueError("amount out of range for u64 cents")
    return cents


def donor_hash_for(contribution_id: str) -> bytes:
    return hashlib.sha256(f"threshold-contribution:{contribution_id}".encode("utf-8")).digest()


def program_region_id(region_id: str) -> str:
    """Map a DB region id onto the program's slug rules (1-32 of [A-Za-z0-9_-])."""
    slug = re.sub(r"[^A-Za-z0-9_-]", "_", region_id or "")[:MAX_REGION_ID_LEN]
    return slug or "region"


def report_hash_for(round_id: str, tranche_index: int) -> str:
    """64-char hex (ASCII letters/digits) progress-report hash for a tranche release."""
    return hashlib.sha256(f"threshold-progress:{round_id}:{tranche_index}".encode("utf-8")).hexdigest()


def parse_pubkey(value: Optional[str]) -> Optional[Pubkey]:
    if not value:
        return None
    try:
        return Pubkey.from_string(value.strip())
    except Exception:
        return None


# ----------------------------------------------------------------- Borsh
def _u8(v: int) -> bytes:
    return struct.pack("<B", v)


def _u64(v: int) -> bytes:
    return struct.pack("<Q", v)


def _i64(v: int) -> bytes:
    return struct.pack("<q", v)


def _string(s: str) -> bytes:
    raw = s.encode("utf-8")
    return struct.pack("<I", len(raw)) + raw


def _vec_pubkey(keys: Sequence[Pubkey]) -> bytes:
    return struct.pack("<I", len(keys)) + b"".join(bytes(k) for k in keys)


# ----------------------------------------------------------------- PDAs
def round_pda(program_id: Pubkey, authority: Pubkey, round_id: int) -> Pubkey:
    return Pubkey.find_program_address([ROUND_SEED, bytes(authority), _u64(round_id)], program_id)[0]


def contribution_pda(program_id: Pubkey, round_address: Pubkey, contribution_id: int) -> Pubkey:
    return Pubkey.find_program_address(
        [CONTRIBUTION_SEED, bytes(round_address), _u64(contribution_id)], program_id
    )[0]


# ----------------------------------------------------------------- instructions
def initialize_round_ix(
    program_id: Pubkey,
    authority: Pubkey,
    *,
    round_id: int,
    region_id: str,
    target_amount: int,
    deadline: int,
    charity_wallets: Sequence[Pubkey],
    tranche_percentages: Sequence[int] = DEFAULT_TRANCHES,
) -> tuple[Instruction, Pubkey]:
    if len(tranche_percentages) != TRANCHE_COUNT:
        raise ValueError("tranche_percentages needs exactly 3 values")
    if not 1 <= len(charity_wallets) <= MAX_CHARITIES:
        raise ValueError(f"need 1-{MAX_CHARITIES} charity wallets")
    pda = round_pda(program_id, authority, round_id)
    data = (
        DISCRIMINATORS["initialize_round"]
        + _u64(round_id)
        + _string(region_id)
        + _u64(target_amount)
        + _i64(deadline)
        + _vec_pubkey(charity_wallets)
        + bytes(int(p) for p in tranche_percentages)
    )
    accounts = [
        AccountMeta(pda, is_signer=False, is_writable=True),
        AccountMeta(authority, is_signer=True, is_writable=True),
        AccountMeta(SYSTEM_PROGRAM_ID, is_signer=False, is_writable=False),
    ]
    return Instruction(program_id, data, accounts), pda


def record_contribution_ix(
    program_id: Pubkey,
    authority: Pubkey,
    round_address: Pubkey,
    *,
    contribution_id: int,
    amount: int,
    donor_hash: bytes,
) -> tuple[Instruction, Pubkey]:
    if len(donor_hash) != 32:
        raise ValueError("donor_hash must be 32 bytes")
    pda = contribution_pda(program_id, round_address, contribution_id)
    data = DISCRIMINATORS["record_contribution"] + _u64(contribution_id) + _u64(amount) + bytes(donor_hash)
    accounts = [
        AccountMeta(round_address, is_signer=False, is_writable=True),
        AccountMeta(authority, is_signer=True, is_writable=True),
        AccountMeta(pda, is_signer=False, is_writable=True),
        AccountMeta(SYSTEM_PROGRAM_ID, is_signer=False, is_writable=False),
    ]
    return Instruction(program_id, data, accounts), pda


def _authority_accounts(round_address: Pubkey, authority: Pubkey) -> list[AccountMeta]:
    return [
        AccountMeta(round_address, is_signer=False, is_writable=True),
        AccountMeta(authority, is_signer=True, is_writable=False),
    ]


def submit_progress_report_ix(program_id: Pubkey, authority: Pubkey, round_address: Pubkey, report_hash: str) -> Instruction:
    if not (1 <= len(report_hash) <= MAX_REPORT_HASH_LEN and report_hash.isascii() and report_hash.isalnum()):
        raise ValueError("report hash must be 1-64 ASCII letters or digits")
    data = DISCRIMINATORS["submit_progress_report"] + _string(report_hash)
    return Instruction(program_id, data, _authority_accounts(round_address, authority))


def disburse_tranche_ix(program_id: Pubkey, authority: Pubkey, round_address: Pubkey, tranche_index: int) -> Instruction:
    if not 0 <= tranche_index < TRANCHE_COUNT:
        raise ValueError("tranche_index must be 0, 1 or 2")
    data = DISCRIMINATORS["disburse_tranche"] + _u8(tranche_index)
    return Instruction(program_id, data, _authority_accounts(round_address, authority))


def record_impact_ix(program_id: Pubkey, authority: Pubkey, round_address: Pubkey, pre_score: int, post_score: int) -> Instruction:
    data = DISCRIMINATORS["record_impact"] + _u8(pre_score) + _u8(post_score)
    return Instruction(program_id, data, _authority_accounts(round_address, authority))


# ----------------------------------------------------------------- account decoding
@dataclass
class FundingRoundState:
    round_id: int
    region_id: str
    authority: str
    target_amount: int
    raised_amount: int
    deadline: int
    status: str
    charity_wallets: list[str]
    tranche_percentages: list[int]
    tranche_released: list[bool]
    progress_report_hash: Optional[str]
    pre_score: Optional[int]
    post_score: Optional[int]
    progress_reports: int
    bump: int = 0

    @property
    def released_count(self) -> int:
        return sum(1 for r in self.tranche_released if r)

    @property
    def next_tranche(self) -> Optional[int]:
        for i, released in enumerate(self.tranche_released):
            if not released:
                return i
        return None


class _Reader:
    def __init__(self, data: bytes) -> None:
        self.data = data
        self.pos = 0

    def take(self, n: int) -> bytes:
        if self.pos + n > len(self.data):
            raise ValueError("account data too short")
        out = self.data[self.pos : self.pos + n]
        self.pos += n
        return out

    def u8(self) -> int:
        return self.take(1)[0]

    def u32(self) -> int:
        return struct.unpack("<I", self.take(4))[0]

    def u64(self) -> int:
        return struct.unpack("<Q", self.take(8))[0]

    def i64(self) -> int:
        return struct.unpack("<q", self.take(8))[0]

    def string(self) -> str:
        return self.take(self.u32()).decode("utf-8")

    def pubkey(self) -> str:
        return str(Pubkey.from_bytes(self.take(32)))

    def option(self, read):
        return read() if self.u8() == 1 else None


def decode_funding_round(data: bytes) -> FundingRoundState:
    """Decode a FundingRound account (field order from lib.rs)."""
    if bytes(data[:8]) != FUNDING_ROUND_ACCOUNT_DISCRIMINATOR:
        raise ValueError("not a FundingRound account")
    r = _Reader(bytes(data[8:]))
    bump = r.u8()
    round_id = r.u64()
    region_id = r.string()
    authority = r.pubkey()
    target = r.u64()
    raised = r.u64()
    deadline = r.i64()
    status_idx = r.u8()
    status = ROUND_STATUSES[status_idx] if status_idx < len(ROUND_STATUSES) else f"unknown_{status_idx}"
    wallets = [r.pubkey() for _ in range(r.u32())]
    percentages = list(r.take(3))
    released = [b == 1 for b in r.take(3)]
    report = r.option(r.string)
    pre = r.option(r.u8)
    post = r.option(r.u8)
    reports = r.u8()
    return FundingRoundState(
        round_id=round_id,
        region_id=region_id,
        authority=authority,
        target_amount=target,
        raised_amount=raised,
        deadline=deadline,
        status=status,
        charity_wallets=wallets,
        tranche_percentages=percentages,
        tranche_released=released,
        progress_report_hash=report,
        pre_score=pre,
        post_score=post,
        progress_reports=reports,
        bump=bump,
    )


def tranche_amounts(raised: int, percentages: Sequence[int]) -> list[int]:
    """Per-tranche amounts exactly as logic.rs tranche_amount computes them:
    floor(raised * p / 100) for the first two, the remainder for the last."""
    shares = [int(raised) * int(p) // 100 for p in percentages]
    if shares:
        shares[-1] = int(raised) - sum(shares[:-1])
    return shares


def is_valid_report_hash(value: str) -> bool:
    """The program's validate_report_hash rule: 1-64 ASCII letters or digits."""
    return bool(value) and len(value) <= MAX_REPORT_HASH_LEN and value.isascii() and value.isalnum()


def report_hash_for_url(url: str) -> str:
    """64-char sha256 hex of a report URL string (the URL itself, not the page it points to)."""
    return hashlib.sha256(url.strip().encode("utf-8")).hexdigest()
