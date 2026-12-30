"""Verifiable donation receipts.

A receipt is built from THRESHOLD's own ledger row for a contribution
(``solana_transactions`` with tranche 0). It can be looked up by:

- the contribution id (``ctb_...``, returned by /contribute and Solana Pay), found
  in the row's stored JSON memo;
- the record's transaction signature (program, memo or local mock record);
- a donor's Solana Pay transfer signature, which resolves to the record that
  ``solana_pay_donations.record_tx_hash`` points at.

Verification (devnet or a local validator only): the record's transaction is
fetched with ``getTransaction`` (jsonParsed, confirmed) and compared with the
ledger row:

- memo records: the SPL Memo's JSON must name this app, a contribution, the same
  round, amount and contribution id, and the stored signer must have signed it;
- program records: the THRESHOLD program's record_contribution instruction must
  carry the same contribution id, amount (cents) and donor hash, against this
  round's PDA and authority;
- a Solana Pay transfer with no record row: the devnet USDC transfer is checked
  against the donation request (recipient, mint, amount, reference).

Found transactions are cached for 10 minutes; "not found" answers for 30 seconds
(a fresh record may still be confirming); RPC errors are not cached.

Nothing about the donor is ever read here: the donor email exists only as a
hash in stripe_transactions, which these queries never touch.
"""
from __future__ import annotations

import json
import logging
import re
import threading
import time
from dataclasses import dataclass, field
from typing import Any, Callable, Optional
from urllib.parse import urlsplit
from xml.sax.saxutils import escape

from sqlalchemy import text
from sqlalchemy.orm import Session

from config import settings
from services.solana_service import (
    APP_TAG,
    MEMO_PROGRAM_ADDRESS,
    RECORD_MEMO,
    RECORD_PROGRAM,
    RECORD_SOLANA_PAY,
    SOLANA_SDK_AVAILABLE,
    STATUS_ON_CHAIN,
    explorer_url,
    record_type_for,
    rpc_is_devnet_or_local,
)

logger = logging.getLogger(__name__)

# Contribution ids (ctb_<hex>, or a Stripe pi_... id), base58 signatures and
# mock_<hex> hashes all fit; anything else is unknown.
RECEIPT_ID_RE = re.compile(r"^[A-Za-z0-9_-]{1,128}$")

FOUND_TTL_S = 600.0
MISS_TTL_S = 30.0
_CACHE_MAX = 2_000
_cache: dict[str, tuple[float, Optional[dict]]] = {}
_cache_lock = threading.Lock()

NOT_ON_CHAIN = "not on chain"


def clear_cache() -> None:
    with _cache_lock:
        _cache.clear()


def _default_fetch(signature: str) -> Optional[dict]:
    from services import solana_pay as sp

    return sp.fetch_transaction(signature)


# Tests replace this; production uses getTransaction(jsonParsed, confirmed).
fetch_transaction: Callable[[str], Optional[dict]] = _default_fetch


def cached_transaction(signature: str) -> tuple[Optional[dict], bool]:
    """(transaction or None, served_from_cache). Raises on RPC errors (not cached)."""
    now = time.monotonic()
    with _cache_lock:
        hit = _cache.get(signature)
        if hit is not None and hit[0] > now:
            return hit[1], True
    tx = fetch_transaction(signature)
    ttl = FOUND_TTL_S if tx else MISS_TTL_S
    with _cache_lock:
        if len(_cache) >= _CACHE_MAX:
            for key in [k for k, (exp, _) in _cache.items() if exp <= now] or list(_cache)[: _CACHE_MAX // 4]:
                _cache.pop(key, None)
        _cache[signature] = (now + ttl, tx)
    return tx, False


# ───────────────────────────────────────────────────────────── base58
_B58_ALPHABET = "123456789ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz"
_B58_INDEX = {c: i for i, c in enumerate(_B58_ALPHABET)}


def b58decode(value: str) -> bytes:
    num = 0
    for char in value:
        if char not in _B58_INDEX:
            raise ValueError("not base58")
        num = num * 58 + _B58_INDEX[char]
    body = num.to_bytes((num.bit_length() + 7) // 8, "big") if num else b""
    pad = len(value) - len(value.lstrip("1"))
    return b"\x00" * pad + body


# ───────────────────────────────────────────────────────────── lookup
@dataclass
class ReceiptRecord:
    tx_hash: str
    round_id: str
    amount_usd: float
    timestamp: str
    status: str
    record_type: str
    from_wallet: str
    memo: dict = field(default_factory=dict)
    payment_tx: Optional[str] = None
    # Set only for a Solana Pay transfer whose THRESHOLD record row is missing.
    donation: Optional[Any] = None

    @property
    def on_chain(self) -> bool:
        return self.status == STATUS_ON_CHAIN

    @property
    def contribution_id(self) -> Optional[str]:
        value = self.memo.get("contribution_id")
        return str(value) if value else None


_ROW_SQL = """
    SELECT tx_hash, round_id, amount_usdc, timestamp, status, record_type, from_wallet, memo
    FROM solana_transactions
    WHERE tranche = 0 AND {where}
"""


def _parse_memo(raw: Any) -> dict:
    try:
        value = json.loads(raw or "")
    except (TypeError, ValueError):
        return {}
    return value if isinstance(value, dict) else {}


def _to_record(row) -> ReceiptRecord:
    memo = _parse_memo(row.memo)
    record_type = record_type_for(row.status, row.record_type)
    payment = memo.get("payment_tx") if record_type != RECORD_SOLANA_PAY else None
    return ReceiptRecord(
        tx_hash=row.tx_hash,
        round_id=row.round_id,
        amount_usd=float(row.amount_usdc),
        timestamp=row.timestamp,
        status=row.status,
        record_type=record_type,
        from_wallet=row.from_wallet,
        memo=memo,
        payment_tx=str(payment) if payment else None,
    )


def _row_by_hash(db: Session, tx_hash: str):
    return db.execute(text(_ROW_SQL.format(where="tx_hash = :h")), {"h": tx_hash}).fetchone()


def find_record(db: Session, receipt_id: str) -> Optional[ReceiptRecord]:
    """The contribution record a receipt id names, or None."""
    if not receipt_id or not RECEIPT_ID_RE.match(receipt_id):
        return None

    row = _row_by_hash(db, receipt_id)
    if row is not None:
        record = _to_record(row)
        if record.record_type != RECORD_SOLANA_PAY:
            return record
        # A donor's Solana Pay transfer: the receipt is THRESHOLD's record of it.
        donation = db.execute(
            text("SELECT * FROM solana_pay_donations WHERE tx_signature = :s"), {"s": receipt_id}
        ).fetchone()
        if donation is not None and donation.record_tx_hash:
            record_row = _row_by_hash(db, donation.record_tx_hash)
            if record_row is not None:
                resolved = _to_record(record_row)
                resolved.payment_tx = receipt_id
                return resolved
        record.payment_tx = receipt_id
        record.donation = donation
        return record

    # A contribution id. The LIKE only narrows candidates ("_" is a wildcard
    # there); the parsed memo decides.
    needle = f'%"contribution_id":"{receipt_id}"%'
    rows = db.execute(
        text(_ROW_SQL.format(where="memo LIKE :needle") + " ORDER BY timestamp ASC"), {"needle": needle}
    ).fetchall()
    matches = [_to_record(r) for r in rows]
    matches = [m for m in matches if m.contribution_id == receipt_id]
    records = [m for m in matches if m.record_type != RECORD_SOLANA_PAY]
    if records:
        record = records[0]
        if not record.payment_tx:
            payment = next((m.tx_hash for m in matches if m.record_type == RECORD_SOLANA_PAY), None)
            record.payment_tx = payment
        return record
    if matches:  # only the Solana Pay transfer is in the ledger
        return find_record(db, matches[0].tx_hash)
    return None


def round_and_region(db: Session, round_id: str) -> dict:
    row = db.execute(
        text(
            """
            SELECT fr.id AS round_id, fr.title AS round_title, fr.region_id, r.name AS region_name
            FROM funding_rounds fr LEFT JOIN regions r ON r.id = fr.region_id
            WHERE fr.id = :round_id
            """
        ),
        {"round_id": round_id},
    ).fetchone()
    if row is None:
        return {"round_id": round_id, "round_title": None, "region_id": None, "region_name": None}
    return dict(row._mapping)


# ───────────────────────────────────────────────────────────── verification
def network_name() -> str:
    """"Solana devnet" or "a local Solana validator" (never the RPC URL itself)."""
    try:
        host = (urlsplit(settings.solana_rpc_url or "https://api.devnet.solana.com").hostname or "").lower()
    except ValueError:
        host = ""
    return "Solana devnet" if "devnet" in host else "a local Solana validator"


def _instructions(tx: dict) -> list[dict]:
    message = ((tx.get("transaction") or {}).get("message")) or {}
    return [ix for ix in (message.get("instructions") or []) if isinstance(ix, dict)]


def _signers(tx: dict) -> set[str]:
    from services.solana_pay import _account_keys

    return {k["pubkey"] for k in _account_keys(tx) if k["signer"]}


def _amount_matches(value: Any, expected: float) -> bool:
    try:
        return abs(float(value) - round(float(expected), 2)) < 0.005
    except (TypeError, ValueError):
        return False


def check_memo(tx: dict, record: ReceiptRecord) -> tuple[bool, str]:
    memos = [
        ix.get("parsed")
        for ix in _instructions(tx)
        if ix.get("programId") == MEMO_PROGRAM_ADDRESS and isinstance(ix.get("parsed"), str)
    ]
    if not memos:
        return False, "no SPL Memo instruction in the transaction"
    body = None
    for memo in memos:
        parsed = _parse_memo(memo)
        if parsed.get("app") == APP_TAG:
            body = parsed
            break
    if body is None:
        return False, "the transaction's memo is not a THRESHOLD record"
    if body.get("kind") != "contribution":
        return False, "the on-chain memo is not a contribution record"
    if body.get("round_id") != record.round_id:
        return False, "the on-chain memo names a different round"
    if not _amount_matches(body.get("amount_usd"), record.amount_usd):
        return False, "the on-chain memo has a different amount"
    if record.contribution_id and body.get("contribution_id") != record.contribution_id:
        return False, "the on-chain memo has a different contribution id"
    if record.from_wallet not in _signers(tx):
        return False, "the memo was not signed by THRESHOLD's ledger signer"
    return True, "the on-chain memo matches this receipt (round, amount and contribution id)"


def check_program(tx: dict, record: ReceiptRecord) -> tuple[Optional[bool], str]:
    from solders.pubkey import Pubkey

    from services import threshold_program as tp

    program_id = tp.parse_pubkey(settings.solana_program_id)
    if program_id is None:
        return None, "SOLANA_PROGRAM_ID is not set, so the program record cannot be decoded"
    cid = record.contribution_id
    if not cid:
        return False, "the ledger row has no contribution id to compare"
    discriminator = tp.DISCRIMINATORS["record_contribution"]
    calls = []
    for ix in _instructions(tx):
        if ix.get("programId") != str(program_id) or not isinstance(ix.get("data"), str):
            continue
        try:
            data = b58decode(ix["data"])
        except ValueError:
            continue
        if data[:8] == discriminator and len(data) >= 56:
            calls.append((ix, data))
    if not calls:
        return False, "no record_contribution call to the THRESHOLD program in the transaction"
    try:
        authority = Pubkey.from_string(record.from_wallet)
    except Exception:
        return False, "the ledger row's signer is not a valid public key"
    expected_round = str(tp.round_pda(program_id, authority, tp.to_u64_id(record.round_id)))
    for ix, data in calls:
        contribution_id = int.from_bytes(data[8:16], "little")
        amount = int.from_bytes(data[16:24], "little")
        donor_hash = bytes(data[24:56])
        accounts = [str(a) for a in (ix.get("accounts") or [])]
        if contribution_id != tp.to_u64_id(cid) or donor_hash != tp.donor_hash_for(cid):
            continue
        if amount != tp.usd_to_cents(record.amount_usd):
            return False, "the program record has a different amount"
        if len(accounts) < 2 or accounts[0] != expected_round:
            return False, "the program record is for a different round"
        if accounts[1] != record.from_wallet:
            return False, "the program record was signed by a different authority"
        return True, "the THRESHOLD program record matches this receipt (round, amount and contribution id)"
    return False, "the program record has a different contribution id"


def check_solana_pay(tx: dict, record: ReceiptRecord) -> tuple[bool, str]:
    from services import solana_pay as sp

    donation = record.donation
    if donation is None:
        return False, "no Solana Pay request matches this transfer"
    try:
        sp.validate_transfer(
            tx,
            recipient=donation.recipient,
            mint=donation.mint,
            amount_base_units=int(donation.amount_base_units),
            reference=donation.reference,
        )
    except sp.TransferInvalid as exc:
        return False, f"the transfer does not match the donation request ({exc.reason})"
    return True, "the devnet USDC transfer matches the donation request (recipient, mint, amount, reference)"


def verify(record: ReceiptRecord) -> dict:
    """{verified: bool|None, reason, network, cached}."""
    out: dict[str, Any] = {"verified": None, "reason": NOT_ON_CHAIN, "network": None, "cached": False}
    if not record.on_chain:
        return out
    if not rpc_is_devnet_or_local(settings.solana_rpc_url):
        out["reason"] = "on-chain checks run against devnet or a local validator only"
        return out
    if not SOLANA_SDK_AVAILABLE:
        out["reason"] = "the Solana SDK is not installed on this server"
        return out
    out["network"] = network_name()
    try:
        tx, cached = cached_transaction(record.tx_hash)
    except Exception as exc:
        logger.warning("Receipt check for %s failed: %s", record.tx_hash, exc)
        out["reason"] = "Solana RPC unavailable, try again shortly"
        return out
    out["cached"] = cached
    if not tx or not isinstance(tx, dict):
        out["reason"] = "transaction not found on the RPC node yet (it may still be confirming)"
        return out
    signatures = (tx.get("transaction") or {}).get("signatures") or []
    if signatures and signatures[0] != record.tx_hash:
        out.update(verified=False, reason="the RPC returned a different transaction")
        return out
    meta = tx.get("meta")
    if isinstance(meta, dict) and meta.get("err") is not None:
        out.update(verified=False, reason="the transaction failed on chain")
        return out

    if record.record_type == RECORD_MEMO:
        verified, reason = check_memo(tx, record)
    elif record.record_type == RECORD_PROGRAM:
        verified, reason = check_program(tx, record)
    elif record.record_type == RECORD_SOLANA_PAY:
        verified, reason = check_solana_pay(tx, record)
    else:
        verified, reason = None, NOT_ON_CHAIN
    out.update(verified=verified, reason=reason)
    return out


def build_receipt(db: Session, record: ReceiptRecord) -> dict:
    """Public receipt fields. No donor data of any kind."""
    place = round_and_region(db, record.round_id)
    payment_tx = record.payment_tx
    return {
        "receipt_id": record.contribution_id or record.tx_hash,
        "contribution_id": record.contribution_id,
        **place,
        "amount_usd": round(record.amount_usd, 2),
        "timestamp": record.timestamp,
        "record_type": record.record_type,
        "on_chain": record.on_chain,
        "tx_hash": record.tx_hash,
        "explorer_url": explorer_url(record.tx_hash, record.on_chain),
        "payment_tx": payment_tx,
        "payment_explorer_url": explorer_url(payment_tx, True) if payment_tx else None,
        "verification": verify(record),
        "matches": _matches(db, record),
    }


def _matches(db: Session, record: ReceiptRecord) -> list[dict]:
    """Sponsor matches pledged on this donation (services/matching.py), if any."""
    from services.matching import matches_for_contribution

    return matches_for_contribution(db, record.contribution_id, record.payment_tx)


# ───────────────────────────────────────────────────────────── badge
def _money(amount: float) -> str:
    return f"${amount:,.0f}" if float(amount).is_integer() else f"${amount:,.2f}"


def badge_text(receipt: dict) -> str:
    region = (receipt.get("region_name") or receipt.get("round_title") or "a THRESHOLD round").strip()
    if len(region) > 40:
        region = region[:39].rstrip() + "…"
    verified = (receipt.get("verification") or {}).get("verified")
    if verified is True:
        status = f"verified on {network_name()}"
    elif verified is False:
        status = "not verified"
    else:
        status = "recorded"
    return f"Donated {_money(receipt['amount_usd'])} to {region} · {status}"


def _text_width(value: str, size: float = 11.0) -> int:
    # Rough Verdana-ish advance widths; badges only need to be close.
    narrow = set("iljtf.,:;|'!·() ")
    wide = set("MWmw@%$")
    width = 0.0
    for char in value:
        width += 0.33 if char in narrow else 0.86 if char in wide else 0.62
    return int(width * size) + 1


def badge_svg(receipt: dict) -> str:
    """Two-part badge. The only variable text is the amount, the escaped region
    name and a fixed status phrase."""
    label = "THRESHOLD"
    message = badge_text(receipt)
    verified = (receipt.get("verification") or {}).get("verified")
    color = "#0f9d8a" if verified is True else "#b45309" if verified is False else "#4b5563"
    left = _text_width(label) + 20
    right = _text_width(message) + 20
    total = left + right
    esc_message = escape(message, {'"': "&quot;"})
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{total}" height="22" role="img" '
        f'aria-label="{label}: {esc_message}">'
        f"<title>{label}: {esc_message}</title>"
        f'<rect width="{left}" height="22" rx="4" fill="#0b1726"/>'
        f'<rect x="{left}" width="{right}" height="22" rx="4" fill="{color}"/>'
        f'<rect x="{left}" width="4" height="22" fill="{color}"/>'
        f'<g fill="#fff" font-family="Verdana,DejaVu Sans,sans-serif" font-size="11">'
        f'<text x="10" y="15">{label}</text>'
        f'<text x="{left + 10}" y="15">{esc_message}</text>'
        f"</g></svg>"
    )
