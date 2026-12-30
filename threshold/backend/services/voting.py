"""Donor voting: canonical vote messages, ed25519 checks and weighted tallies.

A donor votes by having their Solana wallet sign (``signMessage``, never a
transaction) this exact UTF-8 text::

    THRESHOLD vote
    proposal:<proposal id>
    option:<option id>
    nonce:<single-use server nonce>
    issued:<ISO 8601 time>

The server rebuilds the text from the request fields and checks the signature
against the wallet's public key with solders (``Signature.verify``). Nothing is
sent to the chain and the server never sees a private key.

A vote's weight is the total of that wallet's paid Solana Pay donations
(``solana_pay_donations.payer``, status ``paid``: each was matched to a
confirmed devnet USDC transfer on chain). Donations paid after the proposal
closed do not count, so a closed proposal's result does not move.

Everything here is a pure function except :func:`donation_weights`, which reads
the database.
"""
from __future__ import annotations

import secrets
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Iterable, Optional

from sqlalchemy import text
from sqlalchemy.orm import Session

MESSAGE_HEADER = "THRESHOLD vote"
NONCE_TTL_SECONDS = 300
# Allowed difference between the signed "issued" time and the server clock.
ISSUED_SKEW_SECONDS = 60
MIN_OPTIONS = 2
MAX_OPTIONS = 6

STATUS_UPCOMING = "upcoming"
STATUS_OPEN = "open"
STATUS_CLOSED = "closed"


class VoteRejected(Exception):
    """The vote cannot be accepted. ``status`` is the HTTP status to answer with."""

    def __init__(self, status: int, detail: str) -> None:
        super().__init__(detail)
        self.status = status
        self.detail = detail


def now_utc() -> datetime:
    return datetime.now(timezone.utc)


def parse_utc(value: Optional[str]) -> Optional[datetime]:
    """ISO 8601 -> aware UTC datetime. Naive values are read as UTC. None on bad input."""
    if not value or not isinstance(value, str):
        return None
    try:
        parsed = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def iso(dt: datetime) -> str:
    """UTC ISO 8601 with a Z suffix and millisecond precision (what JS toISOString gives)."""
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.") + f"{dt.microsecond // 1000:03d}Z"


def new_nonce() -> str:
    return secrets.token_urlsafe(24)


def proposal_status(opens_at: str, closes_at: str, now: Optional[datetime] = None) -> str:
    now = now or now_utc()
    opens, closes = parse_utc(opens_at), parse_utc(closes_at)
    if opens is not None and now < opens:
        return STATUS_UPCOMING
    if closes is not None and now >= closes:
        return STATUS_CLOSED
    return STATUS_OPEN


def _single_line(name: str, value: str) -> str:
    value = str(value)
    if not value or any(ch in value for ch in "\r\n"):
        raise VoteRejected(422, f"{name} must be a non-empty single line")
    return value


# Public name for other wallet-signed messages (services/ngos.py builds its own).
single_line = _single_line


def build_vote_message(proposal_id: str, option_id: str, nonce: str, issued: str) -> str:
    """The exact text the wallet signs. Fields may not contain line breaks."""
    return "\n".join(
        (
            MESSAGE_HEADER,
            f"proposal:{_single_line('proposal', proposal_id)}",
            f"option:{_single_line('option', option_id)}",
            f"nonce:{_single_line('nonce', nonce)}",
            f"issued:{_single_line('issued', issued)}",
        )
    )


def verify_wallet_signature(wallet: str, message: str, signature_b58: str, what: str = "vote") -> str:
    """Check an ed25519 signature (base58) by wallet (base58 pubkey) over message.

    ``what`` names the signed thing in the 401 detail ("vote", "registration", ...).

    Returns the normalised wallet string. Raises VoteRejected(422) for a
    malformed key or signature and VoteRejected(401) for a bad signature.
    """
    from solders.pubkey import Pubkey
    from solders.signature import Signature

    try:
        pubkey = Pubkey.from_string(str(wallet).strip())
    except Exception:
        raise VoteRejected(422, "wallet is not a valid Solana public key") from None
    try:
        signature = Signature.from_string(str(signature_b58).strip())
    except Exception:
        raise VoteRejected(422, "signature is not a base58 ed25519 signature") from None
    if not signature.verify(pubkey, message.encode("utf-8")):
        raise VoteRejected(401, f"signature does not match this wallet and {what}")
    return str(pubkey)


def check_issued(issued: str, now: Optional[datetime] = None, what: str = "vote") -> datetime:
    """The signed issued time must parse and be within the nonce lifetime of now."""
    now = now or now_utc()
    when = parse_utc(issued)
    if when is None:
        raise VoteRejected(422, "issued is not an ISO 8601 time")
    age = (now - when).total_seconds()
    if age < -ISSUED_SKEW_SECONDS:
        raise VoteRejected(422, "issued is in the future")
    if age > NONCE_TTL_SECONDS + ISSUED_SKEW_SECONDS:
        raise VoteRejected(410, f"this signed {what} has expired; sign again")
    return when


def issue_nonce(db: Session, now: Optional[datetime] = None) -> tuple[str, str, str]:
    """Store a fresh single-use nonce (NONCE_TTL_SECONDS). Returns (nonce, issued, expires_at).

    Shared by every wallet-signed flow (votes, NGO registration and sign-in):
    the signed messages start with different headers, so a signature for one
    can never be replayed as another. The caller commits.
    """
    now = now or now_utc()
    issued = iso(now)
    expires = iso(now + timedelta(seconds=NONCE_TTL_SECONDS))
    nonce = new_nonce()
    # Expired nonces are useless (consume_nonce rejects them), so drop them here.
    db.execute(text("DELETE FROM vote_nonces WHERE expires_at < :now"), {"now": issued})
    db.execute(
        text("INSERT INTO vote_nonces (nonce, issued_at, expires_at, used_at) VALUES (:n, :i, :e, NULL)"),
        {"n": nonce, "i": issued, "e": expires},
    )
    return nonce, issued, expires


def consume_nonce(db: Session, nonce: str, now_iso: str) -> None:
    """Mark a nonce used, once. Raises VoteRejected (400 unknown, 409 used, 410 expired).

    Call it after the signature check, so a bad request never burns a nonce.
    The caller commits (or rolls back on a later error).
    """
    row = db.execute(
        text("SELECT expires_at, used_at FROM vote_nonces WHERE nonce = :n"), {"n": nonce}
    ).fetchone()
    if row is None:
        raise VoteRejected(400, "unknown nonce; request a new one")
    if row.used_at is not None:
        raise VoteRejected(409, "nonce already used; request a new one")
    expires = parse_utc(row.expires_at)
    if expires is None or parse_utc(now_iso) >= expires:
        raise VoteRejected(410, "nonce expired; request a new one")
    claimed = db.execute(
        text("UPDATE vote_nonces SET used_at = :now WHERE nonce = :n AND used_at IS NULL"),
        {"now": now_iso, "n": nonce},
    ).rowcount
    if claimed != 1:
        raise VoteRejected(409, "nonce already used; request a new one")


def donation_weights(db: Session, wallets: Iterable[str], cutoff: Optional[str] = None) -> dict[str, float]:
    """wallet -> total USD of its paid Solana Pay donations (paid_at <= cutoff if given).

    Wallets with no paid donation map to 0.0.
    """
    wanted = sorted({w for w in wallets if w})
    weights = {w: 0.0 for w in wanted}
    if not wanted:
        return weights
    cutoff_dt = parse_utc(cutoff) if cutoff else None
    # Chunked IN lists keep the bind-parameter count small on every backend.
    for start in range(0, len(wanted), 500):
        chunk = wanted[start : start + 500]
        params = {f"w{i}": w for i, w in enumerate(chunk)}
        placeholders = ", ".join(f":w{i}" for i in range(len(chunk)))
        rows = db.execute(
            text(
                f"SELECT payer, amount_usd, paid_at FROM solana_pay_donations "
                f"WHERE status = 'paid' AND payer IN ({placeholders})"
            ),
            params,
        ).fetchall()
        for payer, amount, paid_at in rows:
            if amount is None:
                continue
            if cutoff_dt is not None:
                paid = parse_utc(paid_at)
                if paid is None or paid > cutoff_dt:
                    continue
            weights[payer] = round(weights.get(payer, 0.0) + float(amount), 2)
    return weights


@dataclass(frozen=True)
class OptionTally:
    option_id: str
    label: str
    weighted_total: float  # sum of donation weights
    weighted_votes: int  # votes with weight > 0
    zero_weight_votes: int  # votes from wallets with no verified donation
    share: Optional[float]  # weighted_total / all weighted totals; None when nothing is weighted


def tally(options: list[tuple[str, str]], votes: list[tuple[str, float]]) -> list[OptionTally]:
    """options: [(option_id, label)] in display order; votes: [(option_id, weight)]."""
    totals = {oid: 0.0 for oid, _ in options}
    weighted = {oid: 0 for oid, _ in options}
    zero = {oid: 0 for oid, _ in options}
    for option_id, weight in votes:
        if option_id not in totals:
            continue
        if weight and weight > 0:
            totals[option_id] += float(weight)
            weighted[option_id] += 1
        else:
            zero[option_id] += 1
    grand = sum(totals.values())
    return [
        OptionTally(
            option_id=oid,
            label=label,
            weighted_total=round(totals[oid], 2),
            weighted_votes=weighted[oid],
            zero_weight_votes=zero[oid],
            share=round(totals[oid] / grand, 4) if grand > 0 else None,
        )
        for oid, label in options
    ]
