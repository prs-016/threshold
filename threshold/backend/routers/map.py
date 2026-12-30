"""GET /api/v1/map/*: everything THRESHOLD shows on the globe. See services/map_layers.py."""
from __future__ import annotations

from datetime import date

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from sqlalchemy.orm import Session

from database import get_db
from services import map_layers as service

router = APIRouter()


@router.get("/layers", summary="All map layers in one GeoJSON-like payload (cached briefly)")
def get_map_layers(response: Response, db: Session = Depends(get_db)) -> dict:
    """Regions (score, level, trend), Coral Reef Watch stations, open funding
    rounds, active alerts, recent paid donations (amount and time only), ocean
    readings and past bleaching events, plus verified NGOs and matching pools
    when those features are installed. Every feature's properties carry
    ``source`` and ``date``; values that are not stored are null."""
    payload = service.cached_layers(db)
    ttl = service.cache_seconds()
    response.headers["Cache-Control"] = f"public, max-age={ttl}" if ttl else "no-store"
    return payload


@router.get(
    "/history",
    summary="Region scores on one day of the stored region_history (time slider)",
    responses={422: {"description": "date is not a real YYYY-MM-DD date"}},
)
def get_map_history(date_: str | None = Query(None, alias="date", description="YYYY-MM-DD; omit for the range only"),
                    db: Session = Depends(get_db)) -> dict:
    """Without ``date``: the stored range. With it: each region's region_history
    row on exactly that day; regions without one have null values."""
    if not date_:
        return {"date": None, "range": service.history_range(db), "regions": []}
    try:
        day = date.fromisoformat(date_)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail="date must be a real date as YYYY-MM-DD") from exc
    return service.history_on(db, day.isoformat())
