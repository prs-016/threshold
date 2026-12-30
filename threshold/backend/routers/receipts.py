"""Verifiable donation receipts. Mounted under /api/v1/receipts.

GET /{id}            -> the receipt for a contribution id or a transaction signature
GET /{id}/badge.svg  -> a small embeddable SVG badge for that receipt

See services/receipts.py for the lookup and the on-chain check. No donor data
(email or its hash) is ever part of a receipt.
"""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Response
from sqlalchemy.orm import Session

from database import get_db
from models.receipt import Receipt
from services import receipts as svc

router = APIRouter()

BADGE_CACHE_SECONDS = 600


def _receipt_or_404(db: Session, receipt_id: str) -> dict:
    record = svc.find_record(db, receipt_id)
    if record is None:
        raise HTTPException(status_code=404, detail="Receipt not found")
    return svc.build_receipt(db, record)


@router.get(
    "/{receipt_id}",
    response_model=Receipt,
    summary="Donation receipt with its on-chain verification (devnet)",
    responses={404: {"description": "No contribution with that id or signature"}},
)
def get_receipt(receipt_id: str, db: Session = Depends(get_db)) -> Receipt:
    return Receipt(**_receipt_or_404(db, receipt_id))


@router.get(
    "/{receipt_id}/badge.svg",
    summary="Embeddable SVG badge for a receipt",
    response_class=Response,
    responses={200: {"content": {"image/svg+xml": {}}}, 404: {"description": "No such receipt"}},
)
def get_receipt_badge(receipt_id: str, db: Session = Depends(get_db)) -> Response:
    receipt = _receipt_or_404(db, receipt_id)
    return Response(
        content=svc.badge_svg(receipt),
        media_type="image/svg+xml",
        headers={
            "Cache-Control": f"public, max-age={BADGE_CACHE_SECONDS}",
            "X-Content-Type-Options": "nosniff",
            # The SVG holds no scripts; this keeps it inert even if opened directly.
            "Content-Security-Policy": "default-src 'none'; style-src 'unsafe-inline'",
        },
    )
