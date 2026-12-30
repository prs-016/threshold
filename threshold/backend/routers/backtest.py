"""GET /api/v1/backtest: lead time THRESHOLD's score would have given before past events.

Reads region_history (filled by the backtest ingest) and the reference event
dates in threshold/data/backtest_events.json. See services/backtest.py.
"""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from database import get_db
from services import backtest as service

router = APIRouter()


@router.get("/cases", summary="Backtest cases: score crossings and lead times before past events")
def list_backtest_cases(db: Session = Depends(get_db)) -> dict:
    """Every reference event with its watch (5) and critical (7) crossing dates,
    lead times, peak DHW and data counts. ``history_available`` is false until
    the backtest ingest has stored station history; cases then report
    status "no_history" and no numbers."""
    return service.list_cases(db)


@router.get(
    "/cases/{case_id}",
    summary="One backtest case with its daily score and DHW series",
    responses={404: {"description": "Unknown backtest case"}},
)
def get_backtest_case(case_id: str, db: Session = Depends(get_db)) -> dict:
    case = service.get_case(db, case_id)
    if case is None:
        raise HTTPException(status_code=404, detail="Backtest case not found")
    return case
