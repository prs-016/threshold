"""Public impact page: each funding round's state as the Solana program records it.

GET  /impact/rounds                          every DB round, with on-chain state when available
GET  /impact/rounds/{round_id}               one round, plus its ledger records
POST /impact/rounds/{round_id}/progress-report   (X-Admin-Token) submit_progress_report or memo
POST /impact/rounds/{round_id}/impact            (X-Admin-Token) record_impact or memo
"""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import text
from sqlalchemy.orm import Session

from database import get_db
from models.impact import (
    ImpactRound,
    ImpactRoundList,
    ImpactScoreRequest,
    ImpactWriteResponse,
    ProgressReportRequest,
)
from security import require_admin
from services import impact_service

router = APIRouter()


@router.get("/rounds", response_model=ImpactRoundList, summary="Funding rounds with their on-chain impact record")
def list_impact_rounds(db: Session = Depends(get_db)) -> ImpactRoundList:
    """For each round: status, raised/target, deadline, tranches released, progress
    reports, impact scores and charity wallets. ``source`` says where they came
    from: "chain" (decoded from the round's PDA, cached 60 s), "database" (no
    program configured, or the round is not on chain) or "unavailable" (RPC or
    decode failure; database values shown). Impact scores stay null until
    record_impact has been called."""
    return ImpactRoundList(**impact_service.list_rounds(db))


@router.get(
    "/rounds/{round_id}",
    response_model=ImpactRound,
    summary="One funding round's impact record, with its ledger entries",
    responses={404: {"description": "Funding round not found"}},
)
def get_impact_round(round_id: str, db: Session = Depends(get_db)) -> ImpactRound:
    data = impact_service.get_round(db, round_id)
    if data is None:
        raise HTTPException(status_code=404, detail="Funding round not found")
    return ImpactRound(**data)


def _require_round(db: Session, round_id: str) -> None:
    row = db.execute(text("SELECT id FROM funding_rounds WHERE id = :r"), {"r": round_id}).fetchone()
    if row is None:
        raise HTTPException(status_code=404, detail="Funding round not found")


def _response(kind: str, round_id: str, result: dict) -> ImpactWriteResponse:
    return ImpactWriteResponse(
        status="recorded",
        round_id=round_id,
        kind=kind,
        tx_hash=result["tx_hash"],
        blockchain_status=result["status"],
        on_chain=result["on_chain"],
        record_type=result["record_type"],
        explorer_url=result["explorer_url"],
        fallback_reason=result.get("fallback_reason"),
        report_number=result.get("report_number"),
        report_hash=result.get("report_hash"),
        report_url=result.get("report_url"),
        pre_score=result.get("pre_score"),
        post_score=result.get("post_score"),
    )


@router.post(
    "/rounds/{round_id}/progress-report",
    response_model=ImpactWriteResponse,
    status_code=201,
    summary="File a progress report hash for a round (requires X-Admin-Token)",
    dependencies=[Depends(require_admin)],
    responses={404: {"description": "Funding round not found"}, 409: {"description": "No tranche released, or a report is already filed for every released tranche"}},
)
def post_progress_report(round_id: str, payload: ProgressReportRequest, db: Session = Depends(get_db)) -> ImpactWriteResponse:
    """Calls the program's submit_progress_report on devnet when the round is on
    chain and in the deploying stage; otherwise writes an SPL Memo (or a local
    mock row with no signer). A report_url alone is stored and its sha256 hex
    (of the URL string, not of the page) becomes the on-chain hash."""
    _require_round(db, round_id)
    try:
        report_hash, report_url = impact_service.resolve_report_hash(payload.report_hash, payload.report_url)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    try:
        result = impact_service.submit_progress_report(db, round_id, report_hash, report_url)
    except impact_service.ImpactConflict as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    db.commit()
    return _response("progress_report", round_id, result)


@router.post(
    "/rounds/{round_id}/impact",
    response_model=ImpactWriteResponse,
    status_code=201,
    summary="Record before/after impact scores for a round (requires X-Admin-Token)",
    dependencies=[Depends(require_admin)],
    responses={404: {"description": "Funding round not found"}, 409: {"description": "No tranche released yet"}},
)
def post_impact(round_id: str, payload: ImpactScoreRequest, db: Session = Depends(get_db)) -> ImpactWriteResponse:
    """Calls the program's record_impact (scores 0-100) on devnet when the round
    is on chain with at least one tranche released; otherwise an SPL Memo or a
    local mock row."""
    _require_round(db, round_id)
    try:
        result = impact_service.record_impact(db, round_id, payload.pre_score, payload.post_score)
    except impact_service.ImpactConflict as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    db.commit()
    return _response("impact", round_id, result)
