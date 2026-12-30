from __future__ import annotations

import uuid
from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import text
from sqlalchemy.orm import Session

from config import settings
from database import get_db
from models.funding import FundingRoundCreateRequest
from models.transaction import DisbursementResponse, FundTransaction, TransparencyLedger
from security import require_admin
from services.solana_service import MEMO_PROGRAM_ADDRESS, solana_service

# Tranche schedule: 50% on release 1, then 25% + 25%.
TRANCHE_SHARES = {1: 0.5, 2: 0.25, 3: 0.25}


router = APIRouter()


@router.post(
    "/rounds",
    response_model=dict,
    status_code=201,
    summary="Create a funding round (requires X-Admin-Token)",
    dependencies=[Depends(require_admin)],
)
def create_funding_round(
    payload: FundingRoundCreateRequest,
    db: Session = Depends(get_db),
) -> dict:
    region = db.execute(
        text("SELECT id, primary_threat FROM regions WHERE id = :region_id"),
        {"region_id": payload.region_id},
    ).fetchone()
    if region is None:
        raise HTTPException(status_code=404, detail="Region not found")
    try:
        datetime.fromisoformat(payload.deadline.replace("Z", "+00:00"))
    except ValueError as exc:
        raise HTTPException(status_code=422, detail="deadline must be an ISO-8601 date or datetime") from exc
    if payload.partner_ein:
        partner = db.execute(
            text("SELECT ein FROM charity_registry WHERE ein = :ein"), {"ein": payload.partner_ein}
        ).fetchone()
        if partner is None:
            raise HTTPException(status_code=422, detail="partner_ein is not in the charity registry")
    round_id = f"round_{uuid.uuid4().hex[:10]}"
    db.execute(
        text(
            """
            INSERT INTO funding_rounds (
                id, region_id, title, target_amount, raised_amount, status, deadline,
                cost_multiplier, partner_ein
            ) VALUES (
                :id, :region_id, :title, :target_amount, 0, 'active', :deadline, 1.0, :partner_ein
            )
            """
        ),
        {
            "id": round_id,
            "region_id": payload.region_id,
            "title": payload.title,
            "target_amount": payload.target_amount,
            "deadline": payload.deadline,
            "partner_ein": payload.partner_ein,
        },
    )
    db.commit()
    return {"status": "success", "round_id": round_id}


@router.get(
    "/transactions",
    response_model=list[FundTransaction],
    summary="List fund transactions",
)
def get_transactions(db: Session = Depends(get_db)) -> list[FundTransaction]:
    rows = db.execute(
        text(
            """
            SELECT tx_hash, round_id, tranche, amount_usdc, timestamp, status, from_wallet, to_wallet, memo
            FROM solana_transactions
            ORDER BY timestamp DESC
            """
        )
    ).fetchall()
    return [FundTransaction(**dict(row._mapping)) for row in rows]


@router.post(
    "/disburse/{round_id}/{tranche}",
    response_model=DisbursementResponse,
    summary="Release a tranche (requires X-Admin-Token)",
    dependencies=[Depends(require_admin)],
)
def trigger_disbursement(round_id: str, tranche: int, db: Session = Depends(get_db)) -> DisbursementResponse:
    funding_round = db.execute(
        text("SELECT id, title, raised_amount FROM funding_rounds WHERE id = :round_id"),
        {"round_id": round_id},
    ).fetchone()
    if funding_round is None:
        raise HTTPException(status_code=404, detail="Funding round not found")
    if tranche not in TRANCHE_SHARES:
        raise HTTPException(status_code=400, detail=f"Tranche must be one of {sorted(TRANCHE_SHARES)}")

    released = {
        int(row[0])
        for row in db.execute(
            text("SELECT DISTINCT tranche FROM solana_transactions WHERE round_id = :round_id AND tranche > 0"),
            {"round_id": round_id},
        ).fetchall()
    }
    if tranche in released:
        raise HTTPException(status_code=409, detail=f"Tranche {tranche} was already released")
    missing = [t for t in range(1, tranche) if t not in released]
    if missing:
        raise HTTPException(status_code=409, detail=f"Release tranche {missing[0]} first")

    amount = round(float(funding_round.raised_amount) * TRANCHE_SHARES[tranche], 2)
    if amount <= 0:
        raise HTTPException(status_code=400, detail="Nothing raised yet for this round")
    solana_record = solana_service.record(
        db,
        round_id=round_id,
        amount_usdc=amount,
        tranche=tranche,
        kind="disbursement",
    )
    db.commit()
    return DisbursementResponse(
        status="released",
        round_id=round_id,
        tranche=tranche,
        amount_usd=amount,
        solana_tx=solana_record["tx_hash"],
        blockchain_status=solana_record["status"],
        on_chain=solana_record["on_chain"],
        explorer_url=solana_record["explorer_url"],
    )


@router.get(
    "/transparency",
    response_model=TransparencyLedger,
    summary="Get the public transparency ledger",
)
def get_transparency_ledger(db: Session = Depends(get_db)) -> TransparencyLedger:
    summary = db.execute(
        text(
            """
            SELECT
                COALESCE(SUM(CASE WHEN tranche = 0 THEN amount_usdc ELSE 0 END), 0) AS total_volume_usd,
                COUNT(*) AS total_transactions
            FROM solana_transactions
            """
        )
    ).fetchone()
    recent_rows = db.execute(
        text(
            """
            SELECT tx_hash, round_id, tranche, amount_usdc, timestamp, status, from_wallet, to_wallet, memo
            FROM solana_transactions
            ORDER BY timestamp DESC
            LIMIT 10
            """
        )
    ).fetchall()
    return TransparencyLedger(
        total_volume_usd=float(summary.total_volume_usd or 0),
        total_transactions=summary.total_transactions,
        smart_contract_address=settings.solana_program_id or MEMO_PROGRAM_ADDRESS,
        network="solana-devnet" if "devnet" in settings.solana_rpc_url else settings.solana_rpc_url,
        signer=solana_service.pubkey if solana_service.is_ready else None,
        recent_transactions=[FundTransaction(**dict(row._mapping)) for row in recent_rows],
    )
