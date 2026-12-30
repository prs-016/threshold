"""Solana Pay donations (devnet USDC). Mounted under /api/v1/funding.

POST /rounds/{round_id}/solana-pay  -> a pending donation and its transfer request URL
GET  /solana-pay/{reference}        -> pending | paid | expired; confirms the transfer on chain

See services/solana_pay.py for the URL format and the transfer checks.
"""
from __future__ import annotations

import json
import logging
import threading
import time
import uuid
from datetime import datetime, timedelta, timezone
from typing import Optional

from fastapi import APIRouter, Body, Depends, HTTPException
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from config import settings
from database import get_db
from models.solana_pay import SolanaPayCreated, SolanaPayRequest, SolanaPayStatus
from rate_limit import limit_contributions
from routers.funding import _apply_contribution, _round_or_404, round_deadline_utc
from services import solana_pay as sp
from services.solana_service import (
    RECORD_MEMO,
    RECORD_PROGRAM,
    RECORD_SOLANA_PAY,
    SOLANA_SDK_AVAILABLE,
    STATUS_ON_CHAIN,
    explorer_url,
    rpc_is_devnet_or_local,
    solana_service,
)

logger = logging.getLogger(__name__)
router = APIRouter()

NOT_CONFIGURED = "Solana Pay not configured"
LABEL = "THRESHOLD"
# The status endpoint is public and each chain check costs 2+ RPC calls, so a
# reference is checked on chain at most once per interval (the UI polls every 3 s).
MIN_CHECK_INTERVAL_S = 2.0
_last_check: dict[str, float] = {}
_last_check_lock = threading.Lock()


def _may_check_chain(reference: str) -> bool:
    now = time.monotonic()
    with _last_check_lock:
        if now - _last_check.get(reference, float("-inf")) < MIN_CHECK_INTERVAL_S:
            return False
        _last_check[reference] = now
        if len(_last_check) > 10_000:  # keep memory bounded
            for key in [k for k, t in _last_check.items() if now - t > 3600]:
                _last_check.pop(key, None)
        return True


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _valid_pubkey(value: str) -> bool:
    if not SOLANA_SDK_AVAILABLE or not value:
        return False
    from solders.pubkey import Pubkey

    try:
        Pubkey.from_string(value.strip())
        return True
    except Exception:
        return False


def resolve_recipient() -> str:
    """The round treasury wallet: SOLANA_PAY_RECIPIENT, else the configured signer.

    The ephemeral in-memory signer used when SOLANA_KEYPAIR is unset does not
    count: its key is lost on restart, so tokens sent there could never be moved.
    Raises HTTPException(409) when Solana Pay cannot be offered.
    """
    if not SOLANA_SDK_AVAILABLE:
        raise HTTPException(status_code=409, detail=f"{NOT_CONFIGURED}: the Solana SDK is not installed")
    if not rpc_is_devnet_or_local(settings.solana_rpc_url):
        raise HTTPException(status_code=409, detail=f"{NOT_CONFIGURED}: Solana Pay runs on devnet only")
    if not _valid_pubkey(settings.solana_usdc_mint):
        raise HTTPException(status_code=409, detail=f"{NOT_CONFIGURED}: SOLANA_USDC_MINT is not a valid public key")
    configured = (settings.solana_pay_recipient or "").strip()
    if configured:
        if not _valid_pubkey(configured):
            raise HTTPException(status_code=409, detail=f"{NOT_CONFIGURED}: SOLANA_PAY_RECIPIENT is not a valid public key")
        return configured
    if solana_service.signer_source == "env" and solana_service.pubkey:
        return solana_service.pubkey
    raise HTTPException(
        status_code=409,
        detail=f"{NOT_CONFIGURED}: set SOLANA_PAY_RECIPIENT (a devnet wallet) or SOLANA_KEYPAIR",
    )


def _network() -> str:
    from services.impact_service import network_label

    return "devnet" if network_label() == "solana-devnet" else "localnet"


def _expire_stale(db: Session) -> None:
    db.execute(
        text("UPDATE solana_pay_donations SET status = :expired WHERE status = :pending AND expires_at < :now"),
        {"expired": sp.STATUS_EXPIRED, "pending": sp.STATUS_PENDING, "now": _now().isoformat()},
    )


@router.post(
    "/rounds/{round_id}/solana-pay",
    response_model=SolanaPayCreated,
    summary="Create a Solana Pay donation request (devnet USDC)",
    responses={
        409: {"description": "Round not accepting contributions, or Solana Pay not configured (devnet only)"},
        429: {"description": "Rate limited (shares CONTRIBUTE_RATE_LIMIT with /contribute); see Retry-After"},
    },
    dependencies=[Depends(limit_contributions)],
)
def create_solana_pay_donation(
    round_id: str,
    payload: SolanaPayRequest = Body(...),
    db: Session = Depends(get_db),
) -> SolanaPayCreated:
    funding_round = _round_or_404(db, round_id)
    if funding_round.status != "active":
        raise HTTPException(status_code=409, detail=f"Funding round is {funding_round.status}, not accepting contributions")
    deadline = round_deadline_utc(funding_round.deadline)
    if deadline is not None and _now() > deadline:
        raise HTTPException(status_code=409, detail="Funding round deadline has passed, not accepting contributions")
    amount = round(float(payload.amount_usd), 2)
    if amount <= 0:
        raise HTTPException(status_code=422, detail="amount_usd must be greater than 0")
    if settings.demo_mode and amount > settings.demo_max_contribution_usd:
        raise HTTPException(
            status_code=422,
            detail=f"Demo mode accepts at most ${settings.demo_max_contribution_usd:,.0f} per contribution",
        )
    recipient = resolve_recipient()
    mint = settings.solana_usdc_mint.strip()

    from solders.keypair import Keypair

    reference = str(Keypair().pubkey())  # fresh random pubkey, never reused
    contribution_id = f"ctb_{uuid.uuid4().hex[:16]}"
    title = (funding_round.title or round_id).strip()
    message = f"Donation to {title}"
    if len(message) > 60:
        message = message[:59].rstrip() + "…"
    memo = f"threshold:{contribution_id}"
    created = _now()
    expires = created + timedelta(minutes=sp.REQUEST_TTL_MINUTES)
    url = sp.build_transfer_url(
        recipient,
        amount=amount,
        spl_token=mint,
        references=[reference],
        label=LABEL,
        message=message,
        memo=memo,
    )

    _expire_stale(db)
    db.execute(
        text(
            """
            INSERT INTO solana_pay_donations (
                reference, round_id, contribution_id, amount_usd, amount_base_units, recipient, mint,
                label, message, memo, status, created_at, expires_at
            ) VALUES (
                :reference, :round_id, :contribution_id, :amount_usd, :amount_base_units, :recipient, :mint,
                :label, :message, :memo, :status, :created_at, :expires_at
            )
            """
        ),
        {
            "reference": reference,
            "round_id": round_id,
            "contribution_id": contribution_id,
            "amount_usd": amount,
            "amount_base_units": sp.to_base_units(sp.format_amount(amount)),
            "recipient": recipient,
            "mint": mint,
            "label": LABEL,
            "message": message,
            "memo": memo,
            "status": sp.STATUS_PENDING,
            "created_at": created.isoformat(),
            "expires_at": expires.isoformat(),
        },
    )
    db.commit()
    return SolanaPayCreated(
        reference=reference,
        url=url,
        round_id=round_id,
        contribution_id=contribution_id,
        amount_usd=amount,
        amount=sp.format_amount(amount),
        recipient=recipient,
        spl_token=mint,
        label=LABEL,
        message=message,
        memo=memo,
        status=sp.STATUS_PENDING,
        network=_network(),
        created_at=created.isoformat(),
        expires_at=expires.isoformat(),
    )


def _load(db: Session, reference: str):
    return db.execute(
        text("SELECT * FROM solana_pay_donations WHERE reference = :reference"), {"reference": reference}
    ).fetchone()


def _raised(db: Session, round_id: str) -> Optional[float]:
    value = db.execute(
        text("SELECT raised_amount FROM funding_rounds WHERE id = :round_id"), {"round_id": round_id}
    ).scalar()
    return float(value) if value is not None else None


def _status_response(db: Session, row, check_error: Optional[str] = None) -> SolanaPayStatus:
    paid = row.status == sp.STATUS_PAID
    record_on_chain = row.record_type in (RECORD_PROGRAM, RECORD_MEMO)
    return SolanaPayStatus(
        reference=row.reference,
        round_id=row.round_id,
        contribution_id=row.contribution_id,
        status=row.status,
        amount_usd=float(row.amount_usd),
        recipient=row.recipient,
        spl_token=row.mint,
        expires_at=row.expires_at,
        paid_at=row.paid_at,
        signature=row.tx_signature,
        payer=row.payer,
        explorer_url=explorer_url(row.tx_signature, paid),
        record_tx_hash=row.record_tx_hash,
        record_type=row.record_type,
        record_explorer_url=explorer_url(row.record_tx_hash, record_on_chain),
        raised_amount=_raised(db, row.round_id),
        check_error=check_error,
    )


def _settle(db: Session, row, transfer: sp.ValidTransfer) -> bool:
    """Mark the donation paid and credit the round exactly once. False if already settled."""
    now = _now().isoformat()
    claimed = db.execute(
        text(
            """
            UPDATE solana_pay_donations
            SET status = :paid, tx_signature = :sig, payer = :payer, paid_at = :now
            WHERE reference = :reference AND status != :paid
              AND NOT EXISTS (SELECT 1 FROM solana_pay_donations WHERE tx_signature = :sig)
            """
        ),
        {"paid": sp.STATUS_PAID, "sig": transfer.signature, "payer": transfer.payer, "now": now, "reference": row.reference},
    ).rowcount
    if claimed != 1:
        db.rollback()
        return False
    amount = float(row.amount_usd)
    try:
        # The donor's own transfer, as a ledger row with its explorer link.
        db.execute(
            text(
                """
                INSERT INTO solana_transactions (
                    tx_hash, from_wallet, to_wallet, amount_usdc, memo,
                    round_id, tranche, timestamp, status, record_type
                ) VALUES (
                    :tx_hash, :from_wallet, :to_wallet, :amount_usdc, :memo,
                    :round_id, 0, :timestamp, :status, :record_type
                )
                """
            ),
            {
                "tx_hash": transfer.signature,
                "from_wallet": transfer.payer or "unknown",
                "to_wallet": row.recipient,
                "amount_usdc": amount,
                "memo": json.dumps(
                    {
                        "app": "threshold",
                        "kind": "solana_pay",
                        "reference": row.reference,
                        "contribution_id": row.contribution_id,
                        "mint": row.mint,
                        "amount_base_units": int(row.amount_base_units),
                    },
                    separators=(",", ":"),
                    sort_keys=True,
                ),
                "round_id": row.round_id,
                "timestamp": now,
                "status": STATUS_ON_CHAIN,
                "record_type": RECORD_SOLANA_PAY,
            },
        )
    except IntegrityError:
        db.rollback()  # this signature is already in the ledger
        return False
    # Then THRESHOLD's own record (Anchor program, else memo, else local), as for /contribute.
    record = _apply_contribution(
        db,
        round_id=row.round_id,
        amount_usd=amount,
        contribution_id=row.contribution_id,
        payment_tx=transfer.signature,
    )
    db.execute(
        text("UPDATE solana_pay_donations SET record_tx_hash = :h, record_type = :t WHERE reference = :reference"),
        {"h": record["tx_hash"], "t": record["record_type"], "reference": row.reference},
    )
    db.commit()
    logger.info("Solana Pay donation %s paid by %s", row.reference, transfer.signature)
    try:  # sponsor matching pools (services/matching.py); never undoes the donation
        from services import matching

        matching.match_donation(db, row.reference)
    except Exception as exc:
        db.rollback()
        logger.warning("Matching pools could not process donation %s: %s", row.reference, exc)
    return True


@router.get(
    "/solana-pay/{reference}",
    response_model=SolanaPayStatus,
    summary="Check a Solana Pay donation: confirms the devnet USDC transfer on chain",
    responses={404: {"description": "Unknown reference"}},
)
def get_solana_pay_status(reference: str, db: Session = Depends(get_db)) -> SolanaPayStatus:
    row = _load(db, reference)
    if row is None:
        raise HTTPException(status_code=404, detail="Solana Pay donation not found")
    if row.status == sp.STATUS_PAID:
        return _status_response(db, row)

    expired = _now() > datetime.fromisoformat(row.expires_at)
    check_error: Optional[str] = None
    transfer: Optional[sp.ValidTransfer] = None
    if not rpc_is_devnet_or_local(settings.solana_rpc_url):
        check_error = "Solana Pay runs on devnet only; SOLANA_RPC_URL is not devnet"
    elif not _may_check_chain(reference):
        pass  # checked moments ago; answer from the database
    else:
        try:
            transfer, rejected = sp.find_valid_transfer(
                sp.fetch_signatures(row.reference),
                sp.fetch_transaction,
                recipient=row.recipient,
                mint=row.mint,
                amount_base_units=int(row.amount_base_units),
                reference=row.reference,
            )
            if transfer is None and rejected:
                check_error = "A transaction with this reference did not match the request: " + ", ".join(rejected)
        except Exception as exc:  # RPC down, rate limited, bad response
            logger.warning("Solana Pay status check failed for %s: %s", reference, exc)
            check_error = "Solana RPC unavailable, try again shortly"

    if transfer is not None:
        # A payment that confirms after the 30-minute window is still credited:
        # the tokens have moved, so the record must show them.
        _settle(db, row, transfer)
        row = _load(db, reference)
        if row.status != sp.STATUS_PAID:
            check_error = "That transaction was already counted for another donation"
        return _status_response(db, row, check_error)

    if expired and row.status == sp.STATUS_PENDING:
        db.execute(
            text("UPDATE solana_pay_donations SET status = :expired WHERE reference = :reference AND status = :pending"),
            {"expired": sp.STATUS_EXPIRED, "pending": sp.STATUS_PENDING, "reference": reference},
        )
        db.commit()
        row = _load(db, reference)
    return _status_response(db, row, check_error)
