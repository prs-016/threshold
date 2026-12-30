from __future__ import annotations

import uuid
from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import text
from sqlalchemy.orm import Session

from database import get_db
from models.funding import FundingRoundCreateRequest
from models.transaction import DisbursementResponse, FundTransaction, LedgerRecord, TransparencyLedger
from security import require_admin
from services.impact_service import network_label as impact_network_label
from services.solana_service import (
    MEMO_PROGRAM_ADDRESS,
    STATUS_ON_CHAIN,
    explorer_url,
    record_type_for,
    solana_service,
)

# Tranche schedule: 40% on release 1, then 30% + 30% (the same split the
# Anchor program's rounds are initialized with).
TRANCHE_SHARES = {1: 0.4, 2: 0.3, 3: 0.3}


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
        if partner is None:  # a verified NGO from the NGO portal can be a partner too
            partner = db.execute(
                text("SELECT ein FROM ngos WHERE status = 'verified' AND REPLACE(ein, '-', '') = :digits"),
                {"digits": "".join(ch for ch in payload.partner_ein if ch.isdigit())},
            ).fetchone()
        if partner is None:
            raise HTTPException(status_code=422, detail="partner_ein is not in the charity registry or a verified NGO")
    round_id = f"round_{uuid.uuid4().hex[:10]}"
    db.execute(
        text(
            """
            INSERT INTO funding_rounds (
                id, region_id, title, target_amount, raised_amount, status, deadline,
                cost_multiplier, partner_ein
            ) VALUES (
                :id, :region_id, :title, :target_amount, 0, 'active', :deadline, NULL, :partner_ein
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
        record_type=solana_record["record_type"],
        fallback_reason=solana_record.get("fallback_reason"),
    )


@router.get(
    "/ledger",
    response_model=list[LedgerRecord],
    summary="Recent contribution and disbursement records with their on-chain proof",
)
def get_ledger(
    limit: int = Query(default=50, ge=1, le=200),
    round_id: str | None = Query(default=None, max_length=100),
    db: Session = Depends(get_db),
) -> list[LedgerRecord]:
    where = "WHERE tranche >= 0" + (" AND round_id = :round_id" if round_id else "")
    rows = db.execute(
        text(
            f"""
            SELECT tx_hash, round_id, tranche, amount_usdc, timestamp, status, record_type
            FROM solana_transactions
            {where}
            ORDER BY timestamp DESC
            LIMIT :limit
            """
        ),
        {"limit": limit, "round_id": round_id},
    ).fetchall()
    records = []
    for row in rows:
        on_chain = row.status == STATUS_ON_CHAIN
        records.append(
            LedgerRecord(
                tx_hash=row.tx_hash,
                kind="contribution" if int(row.tranche) == 0 else "disbursement",
                record_type=record_type_for(row.status, row.record_type),
                on_chain=on_chain,
                explorer_url=explorer_url(row.tx_hash, on_chain),
                amount_usd=float(row.amount_usdc),
                round_id=row.round_id,
                tranche=int(row.tranche),
                status=row.status,
                timestamp=row.timestamp,
            )
        )
    return records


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
                -- A Solana Pay payment row and its program/memo record describe the
                -- same money, so only the record is counted.
                COALESCE(SUM(CASE WHEN tranche = 0 AND COALESCE(record_type, '') != 'solana_pay'
                    THEN amount_usdc ELSE 0 END), 0) AS total_volume_usd,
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
        smart_contract_address=str(solana_service.program_id) if solana_service.program_id else None,
        ledger_mode=solana_service.ledger_mode,
        memo_program=MEMO_PROGRAM_ADDRESS if solana_service.ledger_mode == "memo" else None,
        # A label only: the RPC URL itself can carry a provider API key.
        network=impact_network_label(),
        signer=solana_service.pubkey if solana_service.is_ready else None,
        recent_transactions=[FundTransaction(**dict(row._mapping)) for row in recent_rows],
    )
