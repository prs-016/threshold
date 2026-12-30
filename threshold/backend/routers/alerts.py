"""Threshold alert subscriptions: subscribe, verify, unsubscribe, admin list.

Evaluation and delivery live in services/alerts.py and run after each
ingestion (ingest/runner.py).
"""
from __future__ import annotations

import html
import logging
import uuid
from typing import Literal, Optional

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import HTMLResponse
from pydantic import BaseModel, Field
from sqlalchemy import text
from sqlalchemy.orm import Session

from config import settings
from database import get_db
from rate_limit import SlidingWindowLimiter, client_ip
from security import require_admin
from services import alerts as svc
from services import briefs as briefs_svc

logger = logging.getLogger(__name__)
router = APIRouter()

# ALERTS_SUBSCRIBE_RATE_LIMIT: subscribe requests per client IP per hour (0 disables).
subscribe_limiter = SlidingWindowLimiter(limit=lambda: settings.alerts_subscribe_rate_limit, window_seconds=3600.0)


def limit_subscriptions(request: Request) -> None:
    retry_after = subscribe_limiter.check(client_ip(request))
    if retry_after is not None:
        raise HTTPException(
            status_code=429,
            detail="Too many alert sign-ups from this address. Try again later.",
            headers={"Retry-After": str(retry_after)},
        )


class SubscribeRequest(BaseModel):
    region_id: str = Field(default=svc.ALL_REGIONS, max_length=100)
    channel: Literal["webhook", "email"]
    target: str = Field(..., min_length=3, max_length=2048)
    threshold: float = Field(default=svc.DEFAULT_THRESHOLD, gt=0, le=10)
    # Email only: also send the weekly region brief (off by default; needs BRIEFS_EMAIL_ENABLED on the server).
    weekly_brief: bool = False


class SubscribeResponse(BaseModel):
    id: str
    status: Literal["pending_verification", "active", "stored_inactive"]
    channel: str
    region_id: str
    threshold: float
    message: str
    unsubscribe_url: Optional[str] = None


class AlertsStatus(BaseModel):
    email_enabled: bool
    webhook_enabled: bool
    send_enabled: bool
    default_threshold: float
    weekly_brief_email_enabled: bool = False


@router.get("/status", response_model=AlertsStatus, summary="Which alert channels this server offers")
def alerts_status() -> AlertsStatus:
    return AlertsStatus(
        email_enabled=svc.email_configured(),
        webhook_enabled=True,
        send_enabled=bool(settings.alerts_send_enabled),
        default_threshold=svc.DEFAULT_THRESHOLD,
        weekly_brief_email_enabled=briefs_svc.email_ready(),
    )


def _status_for(row: dict) -> str:
    if row["active"] and row["verified"]:
        return "active"
    return "pending_verification" if row["channel"] == "email" else "stored_inactive"


@router.post(
    "/subscribe",
    response_model=SubscribeResponse,
    dependencies=[Depends(limit_subscriptions)],
    responses={400: {"description": "Invalid target"}, 404: {"description": "Unknown region"},
               409: {"description": "Channel not configured"}, 429: {"description": "Rate limited"}},
)
def subscribe(payload: SubscribeRequest, request: Request, db: Session = Depends(get_db)) -> SubscribeResponse:
    """Ask to be alerted when a region (or any region, ``"all"``) crosses ``threshold``.

    - email: double opt-in. Needs SMTP configured on the server (else 409). A
      confirmation link is emailed; nothing else is sent until it is opened.
    - webhook: https only, public hosts only. With ALERTS_SEND_ENABLED=1 a signed
      test POST must succeed (2xx) and the subscription is active at once;
      otherwise it is stored inactive until an admin turns sending on.
    """
    region_id = payload.region_id.strip() or svc.ALL_REGIONS
    if region_id != svc.ALL_REGIONS:
        exists = db.execute(text("SELECT name FROM regions WHERE id = :id"), {"id": region_id}).fetchone()
        if exists is None:
            raise HTTPException(status_code=404, detail="Unknown region.")
        region_label = exists[0]
    else:
        region_label = "any monitored region"

    if payload.channel == "email" and not svc.email_configured():
        raise HTTPException(status_code=409, detail="email alerts not configured")
    if payload.channel == "webhook" and settings.alerts_send_enabled and not settings.alerts_webhook_secret:
        raise HTTPException(status_code=409, detail="webhook alerts not configured")

    try:
        target = (
            svc.validate_email(payload.target) if payload.channel == "email" else svc.validate_webhook_url(payload.target)
        )
    except svc.InvalidTarget as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    threshold = round(float(payload.threshold), 2)
    base = (settings.alerts_public_api_url or str(request.base_url)).rstrip("/")

    # Same target, region and threshold already on file: don't store it twice or
    # send another confirmation email (stops using sign-ups to spam an inbox).
    existing = db.execute(
        text(
            "SELECT * FROM alert_subscriptions WHERE channel = :ch AND target = :t AND region_id = :r AND threshold = :th"
        ),
        {"ch": payload.channel, "t": target, "r": region_id, "th": threshold},
    ).fetchone()
    if existing is not None:
        row = dict(existing._mapping)
        return SubscribeResponse(
            id=row["id"], status=_status_for(row), channel=row["channel"], region_id=row["region_id"],
            threshold=row["threshold"], message="This alert is already on file.",
            unsubscribe_url=svc.unsubscribe_url(svc.link_base(row), row["unsubscribe_token"]) if payload.channel == "webhook" else None,
        )

    sub = {
        "id": uuid.uuid4().hex,
        "region_id": region_id,
        "channel": payload.channel,
        "target": target,
        "threshold": threshold,
        "created_at": svc._iso(svc.utc_now()),
        "active": 0,
        "verified": 0,
        "verify_token": svc.new_token(),
        "unsubscribe_token": svc.new_token(),
        "link_base": base,
    }

    if payload.channel == "email":
        try:
            svc.send_verification_email(
                target, sub["verify_token"], base, region_label, threshold,
                weekly_brief=bool(payload.weekly_brief and briefs_svc.email_ready()),
            )
        except svc.DeliveryError as exc:
            logger.warning("Alerts: verification email failed: %s", exc)
            raise HTTPException(status_code=502, detail="Could not send the confirmation email. Try again later.") from exc
        status, message = "pending_verification", "Check your inbox and open the confirmation link to turn this alert on."
    elif settings.alerts_send_enabled:
        test = {
            "type": "test", "region_id": region_id, "name": region_label, "threshold": threshold,
            "message": "THRESHOLD webhook test. Alerts will be POSTed to this URL.",
        }
        try:
            svc.post_webhook(target, test)
        except svc.DeliveryError as exc:
            raise HTTPException(status_code=400, detail=f"Test delivery to the webhook failed ({exc}).") from exc
        sub.update(active=1, verified=1)
        status, message = "active", "Webhook verified with a signed test POST. Alerts are on."
    else:
        status, message = (
            "stored_inactive",
            "Webhook saved. Alert sending is turned off on this server, so it stays inactive until an admin turns it on.",
        )

    db.execute(
        text(
            "INSERT INTO alert_subscriptions (id, region_id, channel, target, threshold, created_at, active,"
            " verify_token, verified, last_notified_at, unsubscribe_token, link_base) VALUES (:id, :region_id,"
            " :channel, :target, :threshold, :created_at, :active, :verify_token, :verified, NULL,"
            " :unsubscribe_token, :link_base)"
        ),
        sub,
    )
    if payload.channel == "email" and payload.weekly_brief and briefs_svc.email_ready():
        briefs_svc.set_weekly_brief(db, sub["id"], True)  # sent only after the confirmation link is opened
    db.commit()
    return SubscribeResponse(
        id=sub["id"], status=status, channel=sub["channel"], region_id=region_id, threshold=threshold, message=message,
        unsubscribe_url=svc.unsubscribe_url(base, sub["unsubscribe_token"]) if payload.channel == "webhook" else None,
    )


def _page(title: str, body: str, status_code: int = 200) -> HTMLResponse:
    page = (
        "<!doctype html><html><head><meta charset='utf-8'><meta name='viewport' content='width=device-width'>"
        f"<title>{html.escape(title)}</title></head>"
        "<body style='font-family:system-ui,sans-serif;max-width:32rem;margin:4rem auto;padding:0 1rem'>"
        f"<h1>{html.escape(title)}</h1><p>{html.escape(body)}</p></body></html>"
    )
    return HTMLResponse(page, status_code=status_code)


def _valid_token(token: str) -> bool:
    return 20 <= len(token) <= 100


@router.get("/verify/{token}", response_class=HTMLResponse, summary="Confirm an email alert subscription")
def verify(token: str, db: Session = Depends(get_db)) -> HTMLResponse:
    row = None
    if _valid_token(token):
        row = db.execute(
            text("SELECT id, verified FROM alert_subscriptions WHERE verify_token = :t"), {"t": token}
        ).fetchone()
    if row is None:
        return _page("Link not valid", "This confirmation link is unknown or has expired.", 404)
    db.execute(text("UPDATE alert_subscriptions SET verified = 1, active = 1 WHERE id = :id"), {"id": row.id})
    db.commit()
    return _page("Alert confirmed", "You'll get an email when the region crosses your alert level. Every alert has an unsubscribe link.")


def _unsubscribe(token: str, db: Session) -> HTMLResponse:
    deleted = 0
    if _valid_token(token):
        deleted = db.execute(
            text("DELETE FROM alert_subscriptions WHERE unsubscribe_token = :t"), {"t": token}
        ).rowcount
        db.commit()
    if not deleted:
        return _page("Link not valid", "This unsubscribe link is unknown, or the alert was already removed.", 404)
    return _page("Unsubscribed", "The alert and the address or URL you entered have been deleted.")


@router.get("/unsubscribe/{token}", response_class=HTMLResponse, summary="Delete an alert subscription")
def unsubscribe(token: str, db: Session = Depends(get_db)) -> HTMLResponse:
    return _unsubscribe(token, db)


@router.post("/unsubscribe/{token}", response_class=HTMLResponse, summary="One-click unsubscribe (RFC 8058)")
def unsubscribe_post(token: str, db: Session = Depends(get_db)) -> HTMLResponse:
    return _unsubscribe(token, db)


@router.get("", dependencies=[Depends(require_admin)], summary="Admin: subscriptions (masked) and recent alert events")
def list_alerts(limit: int = 100, db: Session = Depends(get_db)) -> dict:
    limit = max(1, min(limit, 500))
    subs = []
    for r in db.execute(text("SELECT * FROM alert_subscriptions ORDER BY created_at DESC")).fetchall():
        m = dict(r._mapping)
        subs.append({
            "id": m["id"], "region_id": m["region_id"], "channel": m["channel"],
            "target": svc.mask_target(m["channel"], m["target"]), "threshold": m["threshold"],
            "created_at": m["created_at"], "active": bool(m["active"]), "verified": bool(m["verified"]),
            "last_notified_at": m["last_notified_at"],
        })
    events = [
        dict(r._mapping)
        for r in db.execute(
            text(
                "SELECT id, subscription_id, region_id, channel, score, previous_score, threshold, status, detail,"
                " created_at FROM alert_events ORDER BY created_at DESC LIMIT :n"
            ),
            {"n": limit},
        ).fetchall()
    ]
    return {
        "send_enabled": bool(settings.alerts_send_enabled),
        "email_configured": svc.email_configured(),
        "webhook_secret_set": bool(settings.alerts_webhook_secret),
        "subscriptions": subs,
        "events": events,
    }


@router.post(
    "/{subscription_id}/activate",
    dependencies=[Depends(require_admin)],
    summary="Admin: verify a stored webhook with a signed test POST and turn it on",
)
def activate(subscription_id: str, db: Session = Depends(get_db)) -> dict:
    row = db.execute(text("SELECT * FROM alert_subscriptions WHERE id = :id"), {"id": subscription_id}).fetchone()
    if row is None:
        raise HTTPException(status_code=404, detail="Unknown subscription.")
    sub = dict(row._mapping)
    if sub["channel"] != "webhook":
        raise HTTPException(status_code=400, detail="Email alerts are turned on by the subscriber's confirmation link.")
    if not svc.webhook_sending_ready():
        raise HTTPException(status_code=409, detail="Set ALERTS_SEND_ENABLED=1 and ALERTS_WEBHOOK_SECRET first.")
    try:
        svc.post_webhook(sub["target"], {
            "type": "test", "region_id": sub["region_id"], "threshold": sub["threshold"],
            "message": "THRESHOLD webhook test. Alerts will be POSTed to this URL.",
        })
    except svc.DeliveryError as exc:
        raise HTTPException(status_code=400, detail=f"Test delivery to the webhook failed ({exc}).") from exc
    db.execute(text("UPDATE alert_subscriptions SET active = 1, verified = 1 WHERE id = :id"), {"id": subscription_id})
    db.commit()
    return {"id": subscription_id, "status": "active"}
