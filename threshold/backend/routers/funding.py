from __future__ import annotations

import logging
import uuid
from datetime import date, datetime, time, timezone
from typing import Any, Optional

from fastapi import APIRouter, Body, Depends, HTTPException, Request
from sqlalchemy import text
from sqlalchemy.orm import Session

from config import settings
from database import get_db
from rate_limit import limit_contributions
from models.funding import (
    ContributionRequest,
    ContributionResponse,
    FundingGapItem,
    FundingImpactItem,
    FundingRoundDetail,
    FundingRoundSummary,
)
from services.solana_service import solana_service
from services.stripe_service import STATUS_DEMO, StripeConfigError, stripe_service

logger = logging.getLogger(__name__)
router = APIRouter()


@router.get(
    "/gap",
    response_model=list[FundingGapItem],
    summary="Get funding gap radar data",
)
def get_funding_gap_radar(db: Session = Depends(get_db)) -> list[FundingGapItem]:
    rows = db.execute(
        text(
            """
            SELECT
                r.id AS region_id,
                r.name,
                r.current_score AS threshold_score,
                r.funding_gap,
                r.primary_threat AS threat_type,
                r.population_affected,
                r.primary_driver,
                r.data_coverage,
                ma.attention_gap AS attention_gap,
                ROUND(COALESCE(fr.raised / NULLIF(fr.target, 0), 0.0), 4) AS coverage_ratio
            FROM regions r
            LEFT JOIN media_attention ma ON ma.region_id = r.id
            LEFT JOIN (
                SELECT region_id, SUM(raised_amount) AS raised, SUM(target_amount) AS target
                FROM funding_rounds
                WHERE status = 'active'
                GROUP BY region_id
            ) fr ON fr.region_id = r.id
            ORDER BY (r.current_score IS NULL), r.current_score DESC, r.name
            """
        )
    ).fetchall()
    return [FundingGapItem(**dict(row._mapping)) for row in rows]


@router.get(
    "/rounds",
    response_model=list[FundingRoundSummary],
    summary="List funding rounds",
)
def get_funding_rounds(db: Session = Depends(get_db)) -> list[FundingRoundSummary]:
    rows = db.execute(
        text(
            """
            SELECT
                fr.id, fr.region_id, r.name AS region_name, fr.title, fr.target_amount,
                fr.raised_amount, fr.status, fr.deadline, fr.cost_multiplier,
                r.primary_threat AS threat_type, fr.partner_ein,
                COALESCE(CASE WHEN c.verified = 1 THEN c.name END,
                         (SELECT n.legal_name FROM ngos n WHERE n.status = 'verified'
                          AND REPLACE(n.ein, '-', '') = REPLACE(fr.partner_ein, '-', '') LIMIT 1))
                    AS partner_name
            FROM funding_rounds fr
            JOIN regions r ON r.id = fr.region_id
            LEFT JOIN charity_registry c ON c.ein = fr.partner_ein
            ORDER BY fr.status ASC, fr.deadline ASC
            """
        )
    ).fetchall()
    return [FundingRoundSummary(**dict(row._mapping)) for row in rows]


@router.get(
    "/rounds/{round_id}",
    response_model=FundingRoundDetail,
    summary="Get funding round details",
)
def get_funding_round(round_id: str, db: Session = Depends(get_db)) -> FundingRoundDetail:
    row = db.execute(
        text(
            """
            SELECT
                fr.id, fr.region_id, r.name AS region_name, fr.title, fr.target_amount,
                fr.raised_amount, fr.status, fr.deadline, fr.cost_multiplier,
                r.primary_threat AS threat_type, fr.partner_ein,
                COALESCE(CASE WHEN c.verified = 1 THEN c.name END,
                         (SELECT n.legal_name FROM ngos n WHERE n.status = 'verified'
                          AND REPLACE(n.ein, '-', '') = REPLACE(fr.partner_ein, '-', '') LIMIT 1))
                    AS partner_name
            FROM funding_rounds fr
            JOIN regions r ON r.id = fr.region_id
            LEFT JOIN charity_registry c ON c.ein = fr.partner_ein
            WHERE fr.id = :round_id
            """
        ),
        {"round_id": round_id},
    ).fetchone()
    if row is None:
        raise HTTPException(status_code=404, detail="Funding round not found")
    data = dict(row._mapping)
    data["remaining_gap"] = round(max(0.0, data["target_amount"] - data["raised_amount"]), 2)
    return FundingRoundDetail(**data)


def round_deadline_utc(value: Any) -> Optional[datetime]:
    """A round's deadline as an aware UTC datetime.

    A date-only deadline ("2027-03-01") runs to the end of that day (UTC).
    Returns None when the value cannot be parsed.
    """
    if value is None:
        return None
    if isinstance(value, datetime):
        parsed = value
    elif isinstance(value, date):
        parsed = datetime.combine(value, time.max)
    else:
        raw = str(value).strip()
        if not raw:
            return None
        try:
            if len(raw) == 10:
                parsed = datetime.combine(date.fromisoformat(raw), time.max)
            else:
                parsed = datetime.fromisoformat(raw.replace("Z", "+00:00"))
        except ValueError:
            return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def _round_or_404(db: Session, round_id: str):
    row = db.execute(
        text("SELECT id, raised_amount, target_amount, status, title, deadline FROM funding_rounds WHERE id = :round_id"),
        {"round_id": round_id},
    ).fetchone()
    if row is None:
        raise HTTPException(status_code=404, detail="Funding round not found")
    return row


def _apply_contribution(
    db: Session, *, round_id: str, amount_usd: float, contribution_id: str, payment_tx: Optional[str] = None
) -> dict:
    """Increase raised_amount and write the Solana transparency memo."""
    solana_record = solana_service.record(
        db,
        round_id=round_id,
        amount_usdc=amount_usd,
        tranche=0,
        kind="contribution",
        contribution_id=contribution_id,
        payment_tx=payment_tx,
    )
    db.execute(
        text("UPDATE funding_rounds SET raised_amount = raised_amount + :amount WHERE id = :round_id"),
        {"amount": amount_usd, "round_id": round_id},
    )
    return solana_record


@router.post(
    "/rounds/{round_id}/contribute",
    response_model=ContributionResponse,
    summary="Create a contribution (demo pledge, or a Stripe test-mode PaymentIntent when configured)",
    responses={
        409: {"description": "Round is not active or its deadline has passed"},
        429: {"description": "Rate limited (CONTRIBUTE_RATE_LIMIT per minute per client IP); see Retry-After"},
    },
    dependencies=[Depends(limit_contributions)],
)
def post_contribute(
    round_id: str,
    payload: ContributionRequest = Body(...),
    db: Session = Depends(get_db),
) -> ContributionResponse:
    funding_round = _round_or_404(db, round_id)
    if funding_round.status != "active":
        raise HTTPException(status_code=409, detail=f"Funding round is {funding_round.status}, not accepting contributions")
    deadline = round_deadline_utc(funding_round.deadline)
    if deadline is not None and datetime.now(timezone.utc) > deadline:
        raise HTTPException(status_code=409, detail="Funding round deadline has passed, not accepting contributions")
    amount = round(float(payload.amount_usd), 2)
    if amount <= 0:
        raise HTTPException(status_code=422, detail="amount_usd must be greater than 0")
    if settings.demo_mode and amount > settings.demo_max_contribution_usd:
        raise HTTPException(
            status_code=422,
            detail=f"Demo mode accepts at most ${settings.demo_max_contribution_usd:,.0f} per contribution",
        )

    contribution_id = f"ctb_{uuid.uuid4().hex[:16]}"
    try:
        payment = stripe_service.create_payment_intent(
            db,
            round_id=round_id,
            amount_usd=amount,
            donor_email=payload.donor_email,
            contribution_id=contribution_id,
        )
    except Exception as exc:
        db.rollback()
        logger.error("Stripe PaymentIntent creation failed: %s", exc)
        raise HTTPException(status_code=502, detail="Payment provider unavailable, try again later") from exc

    if payment["mode"] == "demo":
        solana_record = _apply_contribution(db, round_id=round_id, amount_usd=amount, contribution_id=contribution_id)
        status = STATUS_DEMO
    else:
        # Real test-mode payment: funds and the on-chain memo wait for the
        # payment_intent.succeeded webhook.
        solana_record = {
            "tx_hash": None,
            "status": "pending_payment",
            "on_chain": False,
            "explorer_url": None,
            "record_type": None,
        }
        status = "requires_payment"
    db.commit()

    raised = db.execute(
        text("SELECT raised_amount FROM funding_rounds WHERE id = :round_id"), {"round_id": round_id}
    ).scalar()
    return ContributionResponse(
        status=status,
        mode=payment["mode"],
        contribution_id=contribution_id,
        round_id=round_id,
        amount_usd=amount,
        stripe_payment_intent=payment["id"],
        stripe_status=payment["status"],
        client_secret=payment.get("client_secret"),
        publishable_key=(settings.stripe_publishable_key or None) if payment["mode"] != "demo" else None,
        blockchain_hash=solana_record["tx_hash"],
        blockchain_status=solana_record["status"],
        on_chain=solana_record["on_chain"],
        explorer_url=solana_record["explorer_url"],
        record_type=solana_record.get("record_type"),
        raised_amount=float(raised or 0),
    )


@router.post("/webhooks/stripe", summary="Stripe webhook (payment_intent.succeeded / payment_failed)")
async def stripe_webhook(request: Request, db: Session = Depends(get_db)) -> dict:
    payload = await request.body()
    try:
        event = stripe_service.parse_webhook(payload, request.headers.get("stripe-signature"))
    except StripeConfigError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=400, detail="Invalid Stripe signature or payload") from exc

    event_type = event["type"]
    intent = event["data"]["object"]
    pi_id = intent["id"]
    row = db.execute(
        text("SELECT round_id, amount_usd, status FROM stripe_transactions WHERE payment_intent_id = :pi"),
        {"pi": pi_id},
    ).fetchone()
    if row is None:
        return {"received": True, "handled": False}

    if event_type == "payment_intent.succeeded" and row.status != "succeeded":
        metadata = intent.get("metadata") or {}
        _apply_contribution(
            db,
            round_id=row.round_id,
            amount_usd=float(row.amount_usd),
            contribution_id=metadata.get("contribution_id") or pi_id,
        )
        db.execute(
            text("UPDATE stripe_transactions SET status = 'succeeded' WHERE payment_intent_id = :pi"), {"pi": pi_id}
        )
    elif event_type == "payment_intent.payment_failed":
        db.execute(
            text("UPDATE stripe_transactions SET status = 'failed' WHERE payment_intent_id = :pi AND status != 'succeeded'"),
            {"pi": pi_id},
        )
    db.commit()
    return {"received": True, "handled": True}


@router.get(
    "/impact",
    response_model=list[FundingImpactItem],
    summary="Get impact registry records",
)
def get_impact_registry(db: Session = Depends(get_db)) -> list[FundingImpactItem]:
    rows = db.execute(
        text(
            """
            SELECT case_id, region_id, event_name, prevention_cost, recovery_cost, cost_multiplier, source_url
            FROM counterfactual_cases
            ORDER BY (cost_multiplier IS NULL), cost_multiplier DESC, year_crossed DESC
            """
        )
    ).fetchall()
    return [FundingImpactItem(**dict(row._mapping)) for row in rows]
