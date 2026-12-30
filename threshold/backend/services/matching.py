"""Sponsor matching pools for Solana Pay donations (devnet USDC).

A sponsor pledges to match donations to one region, or to one funding round,
at a ratio (1:1, 2:1, ...) up to a cap in USD, between two times. Every paid,
confirmed Solana Pay donation in scope is matched first come, first served
(by the time it was paid) until the cap is used up. The last donation that
fits gets a partial match.

A match is a pledge, not a transfer. Each one is stored in ``matching_matches``
and, when a devnet signer is configured (SOLANA_KEYPAIR), written as an SPL
Memo with the pool id, the donation's transfer signature and the matched
amount. Without a signer the match is stored as ``mock`` (not on chain), the
same way services/solana_service.py stores contribution records.

The sponsor settles the pledge by sending devnet USDC to the NGO's wallet. An
admin records that transaction's signature; :func:`validate_settlement` checks
it on devnet (it succeeded, the NGO's USDC balance grew by at least the amount
owed and the sponsor's fell) before the pool's matches are marked paid.

Matches never change a round's ``raised_amount``: that counts donor money that
actually arrived. Pledged and paid match totals are reported separately.

Pure helpers (phases, amounts, the memo and the settlement check) take plain
values and RPC-shaped dicts, so they are unit-tested without a network.
"""
from __future__ import annotations

import json
import logging
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from decimal import ROUND_DOWN, ROUND_HALF_UP, Decimal
from typing import Any, Callable, Optional

from sqlalchemy import text
from sqlalchemy.orm import Session

from services.solana_service import (
    APP_TAG,
    RECORD_MEMO,
    RECORD_MOCK,
    STATUS_FAILED,
    STATUS_MOCK,
    STATUS_ON_CHAIN,
    explorer_url,
    solana_service,
)

logger = logging.getLogger(__name__)

# Stored pool status. The phase shown to people is derived (see pool_phase).
STATUS_OPEN = "open"
STATUS_CLOSED = "closed"
STATUS_SETTLED = "settled"

PHASE_UPCOMING = "upcoming"
PHASE_ACTIVE = "active"
PHASE_CAP_REACHED = "cap_reached"
PHASE_ENDED = "ended"
PHASE_CLOSED = "closed"
PHASE_SETTLED = "settled"
# A pool can be settled once its pledge total can no longer grow.
SETTLEABLE_PHASES = (PHASE_CAP_REACHED, PHASE_ENDED, PHASE_CLOSED)

MATCH_PLEDGED = "pledged"
MATCH_PAID = "paid"

MAX_RATIO = 10.0
MAX_CAP_USD = 10_000_000.0
USDC_DECIMALS = 6

KIND_PLEDGE = "match_pledge"
KIND_SETTLED = "match_settled"

NOTE = (
    "Matches apply to Solana Pay (devnet USDC) donations once they are paid and confirmed on chain, "
    "first come first served until each pool's cap is used up. A match is the sponsor's pledge; "
    "it is paid when the sponsor settles the pool with the NGO."
)


class SettlementInvalid(Exception):
    """The settlement transaction does not pay what the pool owes."""

    def __init__(self, reason: str, detail: str = "") -> None:
        super().__init__(f"{reason}: {detail}" if detail else reason)
        self.reason = reason
        self.detail = detail


# ─────────────────────────────────────────────────────────────── time ──
def now_utc() -> datetime:
    return datetime.now(timezone.utc)


def parse_utc(value: Any) -> Optional[datetime]:
    if value is None or value == "":
        return None
    if isinstance(value, datetime):
        parsed = value
    else:
        try:
            parsed = datetime.fromisoformat(str(value).strip().replace("Z", "+00:00"))
        except ValueError:
            return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def iso(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).isoformat()


# ──────────────────────────────────────────────────────────── amounts ──
def cents(value: Any) -> Decimal:
    return Decimal(str(value)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def parse_ratio(value: Any) -> float:
    """1, 2.5, "2", "2:1" or "1:1" -> a float in (0, MAX_RATIO]."""
    if isinstance(value, bool):
        raise ValueError("ratio must be a number or N:1")
    if isinstance(value, str):
        raw = value.strip()
        if ":" in raw:
            left, _, right = raw.partition(":")
            try:
                num, den = float(left), float(right)
            except ValueError as exc:
                raise ValueError("ratio must look like 2:1") from exc
            if den <= 0:
                raise ValueError("ratio must look like 2:1")
            ratio = num / den
        else:
            try:
                ratio = float(raw)
            except ValueError as exc:
                raise ValueError("ratio must be a number or N:1") from exc
    else:
        try:
            ratio = float(value)
        except (TypeError, ValueError) as exc:
            raise ValueError("ratio must be a number or N:1") from exc
    if not (ratio == ratio) or ratio <= 0 or ratio > MAX_RATIO:  # NaN check first
        raise ValueError(f"ratio must be above 0 and at most {MAX_RATIO:g}:1")
    return round(ratio, 4)


def ratio_label(ratio: float) -> str:
    return f"{float(ratio):g}:1"


def match_amount(donation_usd: Any, ratio: Any, remaining_usd: Any) -> float:
    """What a donation is matched for: donation x ratio, cut to what is left of the cap.

    Never above the remaining cap (the cut rounds down to the cent).
    """
    wanted = cents(Decimal(str(donation_usd)) * Decimal(str(ratio)))
    remaining = Decimal(str(remaining_usd)).quantize(Decimal("0.01"), rounding=ROUND_DOWN)
    amount = min(wanted, remaining)
    return float(amount) if amount > 0 else 0.0


def effective_end(ends_at: Any, closed_at: Any) -> Optional[datetime]:
    ends = parse_utc(ends_at)
    closed = parse_utc(closed_at)
    if ends is None:
        return closed
    return min(ends, closed) if closed is not None else ends


def pool_phase(
    *,
    status: str,
    starts_at: Any,
    ends_at: Any,
    closed_at: Any = None,
    matched_usd: float = 0.0,
    cap_usd: float = 0.0,
    now: Optional[datetime] = None,
) -> str:
    if status == STATUS_SETTLED:
        return PHASE_SETTLED
    if status == STATUS_CLOSED:
        return PHASE_CLOSED
    now = now or now_utc()
    starts = parse_utc(starts_at)
    ends = parse_utc(ends_at)
    if starts is not None and now < starts:
        return PHASE_UPCOMING
    if ends is not None and now >= ends:
        return PHASE_ENDED
    if cents(cap_usd) - cents(matched_usd) <= 0:
        return PHASE_CAP_REACHED
    return PHASE_ACTIVE


def in_window(paid_at: Any, starts_at: Any, ends_at: Any, closed_at: Any = None) -> bool:
    paid = parse_utc(paid_at)
    starts = parse_utc(starts_at)
    end = effective_end(ends_at, closed_at)
    if paid is None or starts is None or end is None:
        return False
    return starts <= paid < end


# ──────────────────────────────────────────────────────────── wallets ──
def valid_pubkey(value: Optional[str]) -> bool:
    if not value or not isinstance(value, str):
        return False
    value = value.strip()
    try:
        from solders.pubkey import Pubkey
    except ImportError:  # pragma: no cover - the SDK is in requirements.txt
        from services.receipts import b58decode

        try:
            return 32 <= len(value) <= 44 and len(b58decode(value)) == 32
        except ValueError:
            return False
    try:
        Pubkey.from_string(value)
        return True
    except Exception:
        return False


# ─────────────────────────────────────────────────────────────── memo ──
def build_match_memo(*, pool_id: str, donation_tx: str, matched_usd: float) -> str:
    """Compact JSON for the SPL Memo of one match pledge (about 170 bytes)."""
    return json.dumps(
        {
            "app": APP_TAG,
            "v": 1,
            "kind": KIND_PLEDGE,
            "pool_id": pool_id,
            "donation_tx": donation_tx,
            "matched_usd": round(float(matched_usd), 2),
        },
        separators=(",", ":"),
        sort_keys=True,
    )


def build_settlement_memo(*, pool_id: str, settlement_tx: str, settled_usd: float, matches: int) -> str:
    return json.dumps(
        {
            "app": APP_TAG,
            "v": 1,
            "kind": KIND_SETTLED,
            "pool_id": pool_id,
            "settlement_tx": settlement_tx,
            "settled_usd": round(float(settled_usd), 2),
            "matches": int(matches),
        },
        separators=(",", ":"),
        sort_keys=True,
    )


def write_memo(memo: str) -> tuple[str, str, str]:
    """(tx_hash, status, record_type). On chain when the devnet signer is ready, else a local record."""
    if solana_service.is_ready:
        try:
            signature = solana_service._send_memo(memo)
            return signature, STATUS_ON_CHAIN, RECORD_MEMO
        except Exception as exc:
            logger.warning("Matching memo failed, storing a local record instead: %s", exc)
            return f"mock_{uuid.uuid4().hex}", STATUS_FAILED, RECORD_MOCK
    return f"mock_{uuid.uuid4().hex}", STATUS_MOCK, RECORD_MOCK


# ───────────────────────────────────────────────────────── settlement ──
def validate_settlement(
    tx: Optional[dict],
    *,
    signature: str,
    sponsor_wallet: str,
    ngo_wallet: str,
    mint: str,
    min_base_units: int,
) -> int:
    """Check a getTransaction (jsonParsed) result pays the NGO what the pool owes.

    Returns the base units the NGO received. Raises SettlementInvalid with a
    reason code: not_found, wrong_transaction, transaction_failed, wrong_mint,
    ngo_not_credited, sponsor_not_debited, amount_short.
    """
    from services.solana_pay import token_deltas

    if not tx or not isinstance(tx, dict):
        raise SettlementInvalid("not_found", "transaction not found at confirmed commitment")
    signatures = (tx.get("transaction") or {}).get("signatures") or []
    if signatures and str(signatures[0]) != signature:
        raise SettlementInvalid("wrong_transaction", "the RPC returned a different transaction")
    meta = tx.get("meta")
    if not isinstance(meta, dict):
        raise SettlementInvalid("not_found", "transaction has no status metadata")
    if meta.get("err") is not None:
        raise SettlementInvalid("transaction_failed", json.dumps(meta.get("err"), default=str))

    ngo = token_deltas(meta, ngo_wallet)
    received = ngo.get(mint, 0)
    if received <= 0:
        other = sorted(m for m, d in ngo.items() if d > 0)
        if other:
            raise SettlementInvalid("wrong_mint", f"the NGO received {', '.join(other)}, expected {mint}")
        raise SettlementInvalid("ngo_not_credited", "the NGO wallet's USDC balance did not grow")
    if token_deltas(meta, sponsor_wallet).get(mint, 0) >= 0:
        raise SettlementInvalid("sponsor_not_debited", "the USDC did not come from the sponsor's wallet")
    if received < int(min_base_units):
        raise SettlementInvalid(
            "amount_short", f"the NGO received {received} base units, the pool owes {int(min_base_units)}"
        )
    return received


def _default_fetch(signature: str) -> Optional[dict]:
    from services import solana_pay as sp

    return sp.fetch_transaction(signature)


# Tests replace this; production uses getTransaction(jsonParsed, confirmed).
fetch_transaction: Callable[[str], Optional[dict]] = _default_fetch


def usd_to_base_units(amount_usd: Any) -> int:
    return int(cents(amount_usd) * (10 ** USDC_DECIMALS))


# ─────────────────────────────────────────────────────────── database ──
POOL_COLUMNS = (
    "id, sponsor_name, sponsor_wallet, ngo_wallet, region_id, round_id, ratio, cap_usd, starts_at, ends_at, "
    "status, created_at, closed_at, note, settlement_tx, settled_at, settled_usd, settlement_record_tx, "
    "settlement_record_status"
)


def load_pool(db: Session, pool_id: str):
    return db.execute(text(f"SELECT {POOL_COLUMNS} FROM matching_pools WHERE id = :id"), {"id": pool_id}).fetchone()


def matched_total(db: Session, pool_id: str) -> float:
    value = db.execute(
        text("SELECT COALESCE(SUM(matched_usd), 0) FROM matching_matches WHERE pool_id = :p"), {"p": pool_id}
    ).scalar()
    return float(cents(value or 0))


def _round_region(db: Session, round_id: str) -> Optional[str]:
    return db.execute(text("SELECT region_id FROM funding_rounds WHERE id = :r"), {"r": round_id}).scalar()


def pools_for_round(db: Session, round_id: str, *, include_settled: bool = False) -> list:
    """Pools that apply to a round: scoped to it, or to its region."""
    region_id = _round_region(db, round_id)
    sql = f"SELECT {POOL_COLUMNS} FROM matching_pools WHERE (round_id = :round OR (region_id IS NOT NULL AND region_id = :region))"
    if not include_settled:
        sql += " AND status != :settled"
    sql += " ORDER BY created_at, id"
    return db.execute(text(sql), {"round": round_id, "region": region_id, "settled": STATUS_SETTLED}).fetchall()


def _insert_match(db: Session, pool, donation, amount: float, now_iso: str) -> bool:
    """Insert one match only while it still fits under the cap (a single atomic statement)."""
    return (
        db.execute(
            text(
                """
                INSERT INTO matching_matches (
                    pool_id, donation_reference, donation_signature, contribution_id, round_id,
                    donation_usd, matched_usd, matched_at, status
                )
                SELECT :pool_id, :reference, :signature, :contribution_id, :round_id,
                       :donation_usd, :matched_usd, :now, :pledged
                WHERE NOT EXISTS (
                        SELECT 1 FROM matching_matches WHERE pool_id = :pool_id AND donation_reference = :reference
                    )
                  AND (SELECT COALESCE(SUM(matched_usd), 0) FROM matching_matches WHERE pool_id = :pool_id)
                      + :matched_usd <= :cap + 0.000001
                  AND EXISTS (SELECT 1 FROM matching_pools WHERE id = :pool_id AND status != :settled)
                """
            ),
            {
                "pool_id": pool.id,
                "reference": donation.reference,
                "signature": donation.tx_signature,
                "contribution_id": donation.contribution_id,
                "round_id": donation.round_id,
                "donation_usd": float(donation.amount_usd),
                "matched_usd": amount,
                "now": now_iso,
                "pledged": MATCH_PLEDGED,
                "cap": float(pool.cap_usd),
                "settled": STATUS_SETTLED,
            },
        ).rowcount
        == 1
    )


def _match_one(db: Session, pool, donation) -> Optional[dict]:
    """Match one paid donation against one pool. Commits. None when it does not apply."""
    if pool.status == STATUS_SETTLED or donation.status != "paid" or not donation.tx_signature:
        return None
    if not in_window(donation.paid_at, pool.starts_at, pool.ends_at, pool.closed_at):
        return None
    already = db.execute(
        text("SELECT 1 FROM matching_matches WHERE pool_id = :p AND donation_reference = :r"),
        {"p": pool.id, "r": donation.reference},
    ).fetchone()
    if already is not None:
        return None
    now_iso = iso(now_utc())
    for _ in range(3):  # a concurrent match may take part of the cap first
        remaining = float(cents(pool.cap_usd) - cents(matched_total(db, pool.id)))
        amount = match_amount(donation.amount_usd, pool.ratio, remaining)
        if amount <= 0:
            return None
        if _insert_match(db, pool, donation, amount, now_iso):
            break
        db.rollback()
    else:
        return None
    db.commit()

    memo = build_match_memo(pool_id=pool.id, donation_tx=donation.tx_signature, matched_usd=amount)
    tx_hash, status, record_type = write_memo(memo)
    db.execute(
        text(
            "UPDATE matching_matches SET record_tx_hash = :h, record_status = :s, record_type = :t "
            "WHERE pool_id = :p AND donation_reference = :r"
        ),
        {"h": tx_hash, "s": status, "t": record_type, "p": pool.id, "r": donation.reference},
    )
    db.commit()
    logger.info("Pool %s matched donation %s for $%.2f (%s)", pool.id, donation.reference, amount, record_type)
    return {"pool_id": pool.id, "matched_usd": amount, "record_tx_hash": tx_hash, "record_type": record_type}


def _donation(db: Session, reference: str):
    return db.execute(
        text(
            "SELECT reference, round_id, contribution_id, amount_usd, status, paid_at, tx_signature "
            "FROM solana_pay_donations WHERE reference = :r"
        ),
        {"r": reference},
    ).fetchone()


def match_donation(db: Session, reference: str) -> list[dict]:
    """Match a just-paid Solana Pay donation against every pool it falls in."""
    donation = _donation(db, reference)
    if donation is None or donation.status != "paid":
        return []
    matches = []
    for pool in pools_for_round(db, donation.round_id):
        made = _match_one(db, pool, donation)
        if made:
            matches.append(made)
    return matches


def reconcile_pool(db: Session, pool_id: str) -> int:
    """Match every paid donation in the pool's scope and window that is not matched yet, oldest first."""
    pool = load_pool(db, pool_id)
    if pool is None or pool.status == STATUS_SETTLED:
        return 0
    if pool.round_id:
        where, params = "d.round_id = :scope", {"scope": pool.round_id}
    else:
        where, params = "fr.region_id = :scope", {"scope": pool.region_id}
    rows = db.execute(
        text(
            f"""
            SELECT d.reference, d.round_id, d.contribution_id, d.amount_usd, d.status, d.paid_at, d.tx_signature
            FROM solana_pay_donations d
            JOIN funding_rounds fr ON fr.id = d.round_id
            WHERE d.status = 'paid' AND d.tx_signature IS NOT NULL AND {where}
              AND NOT EXISTS (
                SELECT 1 FROM matching_matches m WHERE m.pool_id = :pool_id AND m.donation_reference = d.reference
              )
            """
        ),
        {**params, "pool_id": pool_id},
    ).fetchall()
    # First come first served by payment time (parsed, so mixed precision sorts right).
    ordered = sorted(rows, key=lambda r: (parse_utc(r.paid_at) or now_utc(), r.reference))
    made = 0
    for donation in ordered:
        if _match_one(db, pool, donation):
            made += 1
        pool = load_pool(db, pool_id)
    return made


# ─────────────────────────────────────────────────────────── payloads ──
def _place(db: Session, pool) -> dict:
    if pool.round_id:
        row = db.execute(
            text(
                "SELECT fr.title, fr.region_id, r.name FROM funding_rounds fr "
                "LEFT JOIN regions r ON r.id = fr.region_id WHERE fr.id = :id"
            ),
            {"id": pool.round_id},
        ).fetchone()
        return {
            "round_title": row.title if row else None,
            "region_id": row.region_id if row else None,
            "region_name": row.name if row else None,
        }
    name = db.execute(text("SELECT name FROM regions WHERE id = :id"), {"id": pool.region_id}).scalar()
    return {"round_title": None, "region_id": pool.region_id, "region_name": name}


def _totals(db: Session, pool_id: str) -> dict:
    row = db.execute(
        text(
            """
            SELECT COUNT(*) AS n,
                   COALESCE(SUM(matched_usd), 0) AS matched,
                   COALESCE(SUM(CASE WHEN status = :paid THEN matched_usd ELSE 0 END), 0) AS paid,
                   COALESCE(SUM(donation_usd), 0) AS donated
            FROM matching_matches WHERE pool_id = :p
            """
        ),
        {"p": pool_id, "paid": MATCH_PAID},
    ).fetchone()
    matched = float(cents(row.matched))
    paid = float(cents(row.paid))
    return {
        "match_count": int(row.n),
        "matched_usd": matched,
        "paid_usd": paid,
        "pledged_usd": float(cents(matched - paid)),
        "donated_usd": float(cents(row.donated)),
    }


def pool_payload(db: Session, pool, *, now: Optional[datetime] = None) -> dict:
    now = now or now_utc()
    totals = _totals(db, pool.id)
    cap = float(cents(pool.cap_usd))
    phase = pool_phase(
        status=pool.status,
        starts_at=pool.starts_at,
        ends_at=pool.ends_at,
        closed_at=pool.closed_at,
        matched_usd=totals["matched_usd"],
        cap_usd=cap,
        now=now,
    )
    ends = parse_utc(pool.ends_at)
    seconds_left = None
    if phase in (PHASE_ACTIVE, PHASE_UPCOMING) and ends is not None:
        seconds_left = max(0, int((ends - now).total_seconds()))
    settlement = None
    if pool.settlement_tx:
        record_on_chain = pool.settlement_record_status == STATUS_ON_CHAIN
        settlement = {
            "tx_signature": pool.settlement_tx,
            "explorer_url": explorer_url(pool.settlement_tx, True),
            "settled_at": pool.settled_at,
            "settled_usd": float(pool.settled_usd) if pool.settled_usd is not None else None,
            "record_tx_hash": pool.settlement_record_tx,
            "record_on_chain": record_on_chain,
            "record_explorer_url": explorer_url(pool.settlement_record_tx, record_on_chain),
        }
    return {
        "id": pool.id,
        "sponsor_name": pool.sponsor_name,
        "sponsor_wallet": pool.sponsor_wallet,
        "ngo_wallet": pool.ngo_wallet,
        "scope": "round" if pool.round_id else "region",
        "round_id": pool.round_id,
        **_place(db, pool),
        "ratio": float(pool.ratio),
        "ratio_label": ratio_label(pool.ratio),
        "cap_usd": cap,
        **totals,
        "remaining_usd": float(max(Decimal(0), cents(cap) - cents(totals["matched_usd"]))),
        "progress": round(min(1.0, totals["matched_usd"] / cap), 4) if cap > 0 else None,
        "starts_at": pool.starts_at,
        "ends_at": pool.ends_at,
        "closed_at": pool.closed_at,
        "seconds_left": seconds_left,
        "status": pool.status,
        "phase": phase,
        "note": pool.note,
        "created_at": pool.created_at,
        "settlement": settlement,
    }


def match_payload(row) -> dict:
    on_chain = row.record_status == STATUS_ON_CHAIN
    return {
        "pool_id": row.pool_id,
        "donation_signature": row.donation_signature,
        "donation_explorer_url": explorer_url(row.donation_signature, True),
        "contribution_id": row.contribution_id,
        "round_id": row.round_id,
        "donation_usd": float(row.donation_usd),
        "matched_usd": float(row.matched_usd),
        "matched_at": row.matched_at,
        "status": row.status,
        "paid_at": row.paid_at,
        "record_tx_hash": row.record_tx_hash,
        "record_type": row.record_type or RECORD_MOCK,
        "on_chain": on_chain,
        "record_explorer_url": explorer_url(row.record_tx_hash, on_chain),
    }


MATCH_COLUMNS = (
    "m.pool_id, m.donation_reference, m.donation_signature, m.contribution_id, m.round_id, m.donation_usd, "
    "m.matched_usd, m.matched_at, m.status, m.paid_at, m.record_tx_hash, m.record_status, m.record_type"
)


def pool_matches(db: Session, pool_id: str) -> list[dict]:
    rows = db.execute(
        text(f"SELECT {MATCH_COLUMNS} FROM matching_matches m WHERE m.pool_id = :p ORDER BY m.matched_at, m.donation_reference"),
        {"p": pool_id},
    ).fetchall()
    return [match_payload(r) for r in rows]


def matches_for_contribution(db: Session, contribution_id: Optional[str], payment_tx: Optional[str] = None) -> list[dict]:
    """A receipt's matches: by its contribution id, else by the donor's transfer signature."""
    if not contribution_id and not payment_tx:
        return []
    try:
        rows = db.execute(
            text(
                f"""
                SELECT {MATCH_COLUMNS}, p.sponsor_name, p.ratio
                FROM matching_matches m JOIN matching_pools p ON p.id = m.pool_id
                WHERE (m.contribution_id IS NOT NULL AND m.contribution_id = :cid)
                   OR (m.donation_signature = :sig)
                ORDER BY m.matched_at, m.pool_id
                """
            ),
            {"cid": contribution_id, "sig": payment_tx or ""},
        ).fetchall()
    except Exception as exc:  # the receipt must not fail because of matching
        logger.warning("Matches for receipt %s could not be read: %s", contribution_id or payment_tx, exc)
        return []
    out = []
    for row in rows:
        item = match_payload(row)
        item["sponsor_name"] = row.sponsor_name
        item["ratio_label"] = ratio_label(row.ratio)
        out.append(item)
    return out


@dataclass(frozen=True)
class QuoteLine:
    pool_id: str
    sponsor_name: str
    ratio: float
    ratio_label: str
    matched_usd: float
    remaining_usd: float
    ends_at: str


def quote(db: Session, round_id: str, amount_usd: float, *, now: Optional[datetime] = None) -> list[QuoteLine]:
    """What active pools would add to a donation of amount_usd made now (an estimate: matches are made when paid)."""
    now = now or now_utc()
    lines = []
    for pool in pools_for_round(db, round_id):
        matched = matched_total(db, pool.id)
        phase = pool_phase(
            status=pool.status, starts_at=pool.starts_at, ends_at=pool.ends_at, closed_at=pool.closed_at,
            matched_usd=matched, cap_usd=pool.cap_usd, now=now,
        )
        if phase != PHASE_ACTIVE:
            continue
        remaining = float(cents(pool.cap_usd) - cents(matched))
        amount = match_amount(amount_usd, pool.ratio, remaining)
        if amount <= 0:
            continue
        lines.append(
            QuoteLine(pool.id, pool.sponsor_name, float(pool.ratio), ratio_label(pool.ratio), amount, remaining, pool.ends_at)
        )
    return lines


def export_rows(db: Session) -> list[dict]:
    """One row per match with its pool's terms, for the open-data export. No donor wallet."""
    rows = db.execute(
        text(
            f"""
            SELECT {MATCH_COLUMNS}, p.sponsor_name, p.sponsor_wallet, p.region_id AS pool_region_id,
                   p.round_id AS pool_round_id, p.ratio, p.cap_usd, p.status AS pool_status, p.settlement_tx
            FROM matching_matches m JOIN matching_pools p ON p.id = m.pool_id
            ORDER BY m.matched_at, m.pool_id, m.donation_reference
            """
        )
    ).fetchall()
    out = []
    for r in rows:
        out.append(
            {
                "pool_id": r.pool_id,
                "sponsor_name": r.sponsor_name,
                "sponsor_wallet": r.sponsor_wallet,
                "pool_region_id": r.pool_region_id,
                "pool_round_id": r.pool_round_id,
                "ratio": float(r.ratio),
                "cap_usd": float(r.cap_usd),
                "pool_status": r.pool_status,
                "round_id": r.round_id,
                "contribution_id": r.contribution_id,
                "donation_signature": r.donation_signature,
                "donation_usd": float(r.donation_usd),
                "matched_usd": float(r.matched_usd),
                "matched_at": r.matched_at,
                "match_status": r.status,
                "paid_at": r.paid_at,
                "record_type": r.record_type or RECORD_MOCK,
                "record_tx_hash": r.record_tx_hash,
                "on_chain": r.record_status == STATUS_ON_CHAIN,
                "settlement_tx": r.settlement_tx,
            }
        )
    return out


EXPORT_COLUMNS = (
    "pool_id", "sponsor_name", "sponsor_wallet", "pool_region_id", "pool_round_id", "ratio", "cap_usd", "pool_status",
    "round_id", "contribution_id", "donation_signature", "donation_usd", "matched_usd", "matched_at", "match_status",
    "paid_at", "record_type", "record_tx_hash", "on_chain", "settlement_tx",
)


def all_pools(db: Session, *, region_id: Optional[str] = None, round_id: Optional[str] = None) -> list:
    if round_id:
        return pools_for_round(db, round_id, include_settled=True)
    if region_id:
        return db.execute(
            text(
                f"""
                SELECT {POOL_COLUMNS} FROM matching_pools
                WHERE region_id = :region
                   OR round_id IN (SELECT id FROM funding_rounds WHERE region_id = :region)
                ORDER BY created_at DESC, id
                """
            ),
            {"region": region_id},
        ).fetchall()
    return db.execute(text(f"SELECT {POOL_COLUMNS} FROM matching_pools ORDER BY created_at DESC, id")).fetchall()


def map_features(db: Session) -> list[dict]:
    """Active and upcoming matching pools for the map (services/map_layers.py),
    at their region's centre (a round pool uses its round's region)."""
    from services.map_layers import feature, point, region_index

    regions = region_index(db)
    out = []
    for pool in all_pools(db):
        p = pool_payload(db, pool)
        if p["phase"] not in (PHASE_ACTIVE, PHASE_UPCOMING):
            continue
        reg = regions.get(p["region_id"] or "") or {}
        geom = point(reg.get("lat"), reg.get("lon"))
        out.append(feature(f"matching_pool:{p['id']}", geom, {
            "kind": "matching_pool",
            "id": p["id"],
            "name": f"{p['sponsor_name']} {p['ratio_label']} match",
            "sponsor_name": p["sponsor_name"],
            "ratio_label": p["ratio_label"],
            "cap_usd": p["cap_usd"],
            "matched_usd": p["matched_usd"],
            "remaining_usd": p["remaining_usd"],
            "phase": p["phase"],
            "ends_at": p["ends_at"],
            "round_id": p["round_id"],
            "region_id": p["region_id"],
            "region_name": p["region_name"],
            "position_basis": "region centre" if geom else None,
            "date": (p["starts_at"] or "")[:10] or None,
            "link": f"/matching/{p['id']}",
            "source": "THRESHOLD matching pools",
            "source_url": None,
        }))
    return out
