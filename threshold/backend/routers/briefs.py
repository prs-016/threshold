"""Weekly region briefs: read stored briefs, and an admin endpoint to write them.

GET  /api/v1/briefs/latest                       every region with its newest brief (or null)
GET  /api/v1/briefs/regions/{id}/latest          one region's newest brief (404 when none)
GET  /api/v1/briefs/regions/{id}                 one region's past briefs, newest first
GET  /api/v1/briefs/regions/{id}/{iso_week}      one stored week
GET|POST /api/v1/briefs/email/stop/{token}       stop the weekly brief email (keeps the threshold alert)
POST /api/v1/admin/briefs/generate               admin: write the week's briefs (X-Admin-Token)

Writing lives in services/briefs.py. A stored week is never rewritten unless
the admin passes force=true.
"""
from __future__ import annotations

import html
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import HTMLResponse
from sqlalchemy import text
from sqlalchemy.orm import Session

from database import get_db
from models.brief import GenerateBriefsResponse, RegionBrief, RegionLatestBrief
from security import require_admin
from services import briefs as svc

router = APIRouter()
admin_router = APIRouter()


def _region_or_404(db: Session, region_id: str) -> None:
    svc.ensure_tables(db)  # before the session reads anything, so the CREATE never waits on its own lock
    if db.execute(text("SELECT 1 FROM regions WHERE id = :rid"), {"rid": region_id}).fetchone() is None:
        raise HTTPException(status_code=404, detail="Region not found")


@router.get("/latest", response_model=list[RegionLatestBrief], summary="Every region with its newest weekly brief")
def latest_all(db: Session = Depends(get_db)) -> list[dict]:
    return svc.latest_all(db)


@router.get(
    "/regions/{region_id}/latest",
    response_model=RegionBrief,
    summary="A region's newest weekly brief",
    responses={404: {"description": "Unknown region, or no brief stored yet"}},
)
def latest_for_region(region_id: str, db: Session = Depends(get_db)) -> dict:
    _region_or_404(db, region_id)
    brief = svc.latest_for_region(db, region_id)
    if brief is None:
        raise HTTPException(status_code=404, detail="No weekly brief stored for this region yet")
    return brief


@router.get(
    "/regions/{region_id}",
    response_model=list[RegionBrief],
    summary="A region's past weekly briefs, newest first",
    responses={404: {"description": "Unknown region"}},
)
def history_for_region(
    region_id: str, limit: int = Query(default=12, ge=1, le=104), db: Session = Depends(get_db)
) -> list[dict]:
    _region_or_404(db, region_id)
    return svc.history_for_region(db, region_id, limit)


@router.get(
    "/regions/{region_id}/{iso_week}",
    response_model=RegionBrief,
    summary="One stored week's brief for a region",
    responses={404: {"description": "Unknown region or week not stored"}, 422: {"description": "Bad week"}},
)
def one_for_region(region_id: str, iso_week: str, db: Session = Depends(get_db)) -> dict:
    try:
        svc.parse_iso_week(iso_week)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    _region_or_404(db, region_id)
    brief = svc.one_for_region(db, region_id, iso_week)
    if brief is None:
        raise HTTPException(status_code=404, detail="No brief stored for this week")
    return brief


def _page(title: str, body: str, status_code: int = 200) -> HTMLResponse:
    return HTMLResponse(
        "<!doctype html><html><head><meta charset='utf-8'><meta name='viewport' content='width=device-width'>"
        f"<title>{html.escape(title)}</title></head>"
        "<body style='font-family:system-ui,sans-serif;max-width:32rem;margin:4rem auto;padding:0 1rem'>"
        f"<h1>{html.escape(title)}</h1><p>{html.escape(body)}</p></body></html>",
        status_code=status_code,
    )


def _stop(token: str, db: Session) -> HTMLResponse:
    svc.ensure_tables(db)
    changed = 0
    if 20 <= len(token) <= 100:
        changed = db.execute(
            text("UPDATE alert_subscriptions SET weekly_brief = 0 WHERE unsubscribe_token = :t AND channel = 'email'"),
            {"t": token},
        ).rowcount
        db.commit()
    if not changed:
        return _page("Link not valid", "This link is unknown, or the subscription was removed.", 404)
    return _page("Weekly brief stopped", "You won't get the weekly brief any more. Your threshold alert is unchanged.")


@router.get("/email/stop/{token}", response_class=HTMLResponse, summary="Stop the weekly brief email")
def stop_email(token: str, db: Session = Depends(get_db)) -> HTMLResponse:
    return _stop(token, db)


@router.post("/email/stop/{token}", response_class=HTMLResponse, summary="One-click stop of the weekly brief email")
def stop_email_post(token: str, db: Session = Depends(get_db)) -> HTMLResponse:
    return _stop(token, db)


@admin_router.post(
    "/briefs/generate",
    response_model=GenerateBriefsResponse,
    dependencies=[Depends(require_admin)],
    summary="Admin: write and store the weekly briefs for an ISO week (default: the last complete week)",
    responses={403: {"description": "Admin token missing or wrong"}, 404: {"description": "Unknown region"},
               422: {"description": "Bad week"}},
)
async def generate(
    week: Optional[str] = Query(default=None, description="ISO week like 2026-W52; default the last complete week"),
    force: bool = Query(default=False, description="Rewrite weeks that are already stored"),
    region: Optional[list[str]] = Query(default=None, description="Only these region ids (repeatable)"),
    db: Session = Depends(get_db),
) -> dict:
    iso_week = week or svc.last_complete_week()
    try:
        svc.parse_iso_week(iso_week)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    try:
        result = await svc.generate_week(db, iso_week, force=force, region_ids=region)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=f"Unknown region: {exc}") from exc
    result["email"] = await run_in_threadpool(svc.send_brief_emails, db, iso_week)
    return result
