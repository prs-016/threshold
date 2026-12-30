"""Threshold alerts: validate subscriptions, detect crossings, deliver alerts.

A crossing is a region whose score went from below a subscription's threshold
to at or above it between two ingestion runs. The previous score per region is
kept in ``alert_state`` (the last non-null score seen). A null score never
counts: no alert is sent for a region without measured data, and a region seen
for the first time only sets the baseline.

Delivery is off unless ALERTS_SEND_ENABLED=1. While off, every alert that would
go out is logged and recorded in ``alert_events`` with status "would_send".

Webhooks: POST JSON with ``X-Threshold-Signature: sha256=<hex>`` where the hex
is HMAC-SHA256(ALERTS_WEBHOOK_SECRET, "<X-Threshold-Timestamp>.<raw body>").
The URL is re-checked against private/loopback/link-local addresses right
before every POST and redirects are never followed.

Email: plain text over SMTP (STARTTLS, or implicit TLS on port 465).
"""
from __future__ import annotations

import hashlib
import hmac
import ipaddress
import json
import logging
import re
import secrets
import smtplib
import socket
import time
import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from email.message import EmailMessage
from typing import Any, Callable, Optional
from urllib.parse import quote, urlsplit

import httpx
from sqlalchemy import text
from sqlalchemy.engine import Engine

from config import settings

logger = logging.getLogger(__name__)

CHANNELS = ("webhook", "email")
ALL_REGIONS = "all"
DEFAULT_THRESHOLD = 7.0
SIGNATURE_HEADER = "X-Threshold-Signature"
TIMESTAMP_HEADER = "X-Threshold-Timestamp"
# Unverified email subscriptions are deleted after this many days.
PENDING_EMAIL_TTL_DAYS = 7

_BLOCKED_HOST_SUFFIXES = (".localhost", ".local", ".internal", ".localdomain", ".home.arpa")
_EMAIL_RE = re.compile(r"^[A-Za-z0-9.!#$%&'*+/=?^_`{|}~-]+@[A-Za-z0-9](?:[A-Za-z0-9-]*[A-Za-z0-9])?(?:\.[A-Za-z0-9](?:[A-Za-z0-9-]*[A-Za-z0-9])?)+$")

# Injectable for tests: DNS lookups, the HTTP client and the SMTP connection.
resolve: Callable[..., list] = socket.getaddrinfo


def make_http_client() -> httpx.Client:
    return httpx.Client(timeout=10.0, follow_redirects=False, headers={"User-Agent": "threshold-alerts/1.0"})


def make_smtp() -> smtplib.SMTP:
    host, port = settings.smtp_host, int(settings.smtp_port)
    if port == 465:
        return smtplib.SMTP_SSL(host, port, timeout=15)
    return smtplib.SMTP(host, port, timeout=15)


# ---------------------------------------------------------------------------
# Configuration helpers
# ---------------------------------------------------------------------------
def email_configured() -> bool:
    # Links in confirmation emails must come from configuration, never from the
    # request's Host header, which a caller controls.
    return bool(settings.smtp_host and settings.alerts_from_email and settings.alerts_public_api_url)


def webhook_sending_ready() -> bool:
    return bool(settings.alerts_send_enabled and settings.alerts_webhook_secret)


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _iso(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).replace(microsecond=0).isoformat()


def _parse_iso(value: Optional[str]) -> Optional[datetime]:
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return None
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)


def new_token() -> str:
    return secrets.token_urlsafe(32)


# ---------------------------------------------------------------------------
# Validation
# ---------------------------------------------------------------------------
class InvalidTarget(ValueError):
    """The webhook URL or email address is not acceptable. Message is user-facing."""


def _ip_is_public(ip: ipaddress._BaseAddress) -> bool:
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped is not None:
        ip = ip.ipv4_mapped
    if (
        ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_multicast
        or ip.is_reserved or ip.is_unspecified
    ):
        return False
    return ip.is_global


def validate_webhook_url(url: str) -> str:
    """Return the URL if it is an https URL whose host resolves only to public IPs.

    Rejects: non-https, credentials in the URL, localhost and local-only names,
    IP literals or DNS answers in private, loopback, link-local, multicast,
    reserved, carrier-grade NAT or unspecified ranges (IPv4-mapped IPv6 too).
    """
    url = (url or "").strip()
    if not url or len(url) > 2048:
        raise InvalidTarget("Webhook URL is empty or too long.")
    if any(c.isspace() for c in url):
        raise InvalidTarget("Webhook URL must not contain spaces.")
    try:
        parts = urlsplit(url)
        port = parts.port
    except ValueError as exc:
        raise InvalidTarget("Webhook URL is not a valid URL.") from exc
    if parts.scheme.lower() != "https":
        raise InvalidTarget("Webhook URL must start with https://.")
    if parts.username or parts.password:
        raise InvalidTarget("Webhook URL must not contain a username or password.")
    host = (parts.hostname or "").rstrip(".").lower()
    if not host:
        raise InvalidTarget("Webhook URL has no host.")
    if host == "localhost" or host.endswith(_BLOCKED_HOST_SUFFIXES):
        raise InvalidTarget("Webhook URL must point to a public host, not localhost or a local name.")

    try:
        literal = ipaddress.ip_address(host.strip("[]"))
    except ValueError:
        literal = None
    if literal is not None:
        if not _ip_is_public(literal):
            raise InvalidTarget("Webhook URL must point to a public address, not a private or local one.")
        return url

    try:
        answers = resolve(host, port or 443, type=socket.SOCK_STREAM)
    except (socket.gaierror, UnicodeError, OSError) as exc:
        raise InvalidTarget("Webhook host could not be resolved.") from exc
    addresses = {info[4][0] for info in answers if info and len(info) > 4}
    if not addresses:
        raise InvalidTarget("Webhook host could not be resolved.")
    for address in addresses:
        try:
            ip = ipaddress.ip_address(str(address).split("%", 1)[0])
        except ValueError as exc:
            raise InvalidTarget("Webhook host resolved to an invalid address.") from exc
        if not _ip_is_public(ip):
            raise InvalidTarget("Webhook host resolves to a private or local address.")
    return url


def validate_email(address: str) -> str:
    address = (address or "").strip()
    if not address or len(address) > 254 or "\r" in address or "\n" in address:
        raise InvalidTarget("Enter a valid email address.")
    if not _EMAIL_RE.match(address):
        raise InvalidTarget("Enter a valid email address.")
    local, domain = address.rsplit("@", 1)
    if len(local) > 64:
        raise InvalidTarget("Enter a valid email address.")
    # Lower-cased as a whole: providers treat the local part case-insensitively in
    # practice, and it keeps the duplicate check from being bypassed by case.
    return f"{local}@{domain}".lower()


def mask_target(channel: str, target: str) -> str:
    if channel == "email" and "@" in target:
        local, domain = target.rsplit("@", 1)
        return f"{local[:1]}***@{domain}"
    try:
        parts = urlsplit(target)
        return f"{parts.scheme}://{parts.hostname}/***"
    except ValueError:
        return "***"


# ---------------------------------------------------------------------------
# Delivery
# ---------------------------------------------------------------------------
def sign_payload(body: bytes, timestamp: str, secret: Optional[str] = None) -> str:
    key = (settings.alerts_webhook_secret if secret is None else secret).encode()
    digest = hmac.new(key, timestamp.encode() + b"." + body, hashlib.sha256).hexdigest()
    return f"sha256={digest}"


class DeliveryError(RuntimeError):
    pass


def post_webhook(url: str, payload: dict, client: Optional[httpx.Client] = None) -> int:
    """Signed POST to ``url``. Re-validates the URL first. Returns the HTTP status.

    Raises DeliveryError on a non-2xx answer, a network error or a URL that no
    longer passes validation (e.g. DNS changed to a private address).
    """
    if not settings.alerts_webhook_secret:
        raise DeliveryError("ALERTS_WEBHOOK_SECRET is not set")
    try:
        validate_webhook_url(url)
    except InvalidTarget as exc:
        raise DeliveryError(str(exc)) from exc
    body = json.dumps(payload, separators=(",", ":"), sort_keys=True).encode()
    timestamp = str(int(time.time()))
    headers = {
        "Content-Type": "application/json",
        TIMESTAMP_HEADER: timestamp,
        SIGNATURE_HEADER: sign_payload(body, timestamp),
    }
    own = client is None
    client = client or make_http_client()
    try:
        response = client.post(url, content=body, headers=headers)
    except httpx.HTTPError as exc:
        raise DeliveryError(f"{type(exc).__name__}") from exc
    finally:
        if own:
            client.close()
    if not 200 <= response.status_code < 300:
        raise DeliveryError(f"HTTP {response.status_code}")
    return response.status_code


def send_email(to: str, subject: str, body: str, headers: Optional[dict] = None) -> None:
    if not email_configured():
        raise DeliveryError("email alerts not configured")
    msg = EmailMessage()
    msg["From"] = settings.alerts_from_email
    msg["To"] = to
    msg["Subject"] = subject
    for key, value in (headers or {}).items():
        msg[key] = value
    msg.set_content(body)
    try:
        smtp = make_smtp()
        try:
            if not isinstance(smtp, smtplib.SMTP_SSL):
                smtp.ehlo()
                if smtp.has_extn("starttls"):
                    smtp.starttls()
                    smtp.ehlo()
                elif settings.smtp_user:
                    raise DeliveryError("SMTP server does not offer STARTTLS; refusing to log in without TLS")
            if settings.smtp_user:
                smtp.login(settings.smtp_user, settings.smtp_password)
            smtp.send_message(msg)
        finally:
            try:
                smtp.quit()
            except Exception:  # pragma: no cover - best effort
                pass
    except DeliveryError:
        raise
    except (smtplib.SMTPException, OSError) as exc:
        raise DeliveryError(f"SMTP error: {type(exc).__name__}") from exc


def link_base(sub: dict) -> str:
    return (settings.alerts_public_api_url or sub.get("link_base") or "").rstrip("/")


def verify_url(base: str, token: str) -> str:
    return f"{base.rstrip('/')}{settings.api_v1_str}/alerts/verify/{token}"


def unsubscribe_url(base: str, token: str) -> str:
    return f"{base.rstrip('/')}{settings.api_v1_str}/alerts/unsubscribe/{token}"


def region_url(region_id: str) -> Optional[str]:
    if not settings.alerts_app_url:
        return None
    return f"{settings.alerts_app_url.rstrip('/')}/region/{quote(region_id, safe='')}"


def send_verification_email(
    to: str, token: str, base: str, region_label: str, threshold: float, weekly_brief: bool = False
) -> None:
    body = (
        "Someone (hopefully you) asked THRESHOLD to email this address when "
        f"{region_label} reaches a threshold proximity score of {threshold:g} or more.\n"
        + ("They also asked for the weekly region brief by email.\n" if weekly_brief else "")
        + "\n"
        f"Confirm the subscription:\n{verify_url(base, token)}\n\n"
        "If this wasn't you, ignore this email. Nothing is sent until the link is opened, "
        f"and the request is deleted after {PENDING_EMAIL_TTL_DAYS} days.\n"
    )
    send_email(to, "Confirm your THRESHOLD alert", body)


def alert_payload(crossing: "Crossing", sub: dict) -> dict:
    base = link_base(sub)
    return {
        "type": "threshold_crossed",
        "region_id": crossing.region_id,
        "name": crossing.name,
        "score": crossing.score,
        "previous_score": crossing.previous_score,
        "threshold": float(sub["threshold"]),
        "data_coverage": crossing.data_coverage,
        "data_as_of": crossing.data_as_of,
        "url": region_url(crossing.region_id),
        "unsubscribe_url": unsubscribe_url(base, sub["unsubscribe_token"]) if base else None,
    }


def alert_email(payload: dict) -> tuple[str, str]:
    coverage = payload.get("data_coverage")
    lines = [
        f"{payload['name']} reached a threshold proximity score of {payload['score']:.2f} out of 10 "
        f"(previous run: {payload['previous_score']:.2f}), crossing your alert level of {payload['threshold']:g}.",
        "",
        f"Data coverage: {round(coverage * 100)}%" if isinstance(coverage, (int, float)) else "Data coverage: no data",
        f"Data as of: {payload['data_as_of'] or 'no data'}",
    ]
    if payload.get("url"):
        lines.append(f"Region brief: {payload['url']}")
    lines += [
        "",
        "Scores come from public NOAA, Open-Meteo and GDELT data and can change as new data arrives.",
    ]
    if payload.get("unsubscribe_url"):
        lines.append(f"Unsubscribe: {payload['unsubscribe_url']}")
    subject = f"THRESHOLD alert: {payload['name']} crossed {payload['threshold']:g}"
    return subject, "\n".join(lines) + "\n"


# ---------------------------------------------------------------------------
# Crossing detection
# ---------------------------------------------------------------------------
@dataclass(frozen=True)
class Crossing:
    region_id: str
    name: str
    score: float
    previous_score: float
    data_coverage: Optional[float]
    data_as_of: Optional[str]


def find_crossings(regions: list[dict], previous: dict[str, Optional[float]], threshold: float) -> list[Crossing]:
    """Regions whose score moved from < threshold to >= threshold. Null scores never count."""
    out = []
    for r in regions:
        score, prev = r.get("current_score"), previous.get(r["id"])
        if score is None or prev is None:
            continue
        if float(prev) < threshold <= float(score):
            out.append(Crossing(
                region_id=r["id"], name=r["name"], score=round(float(score), 3), previous_score=round(float(prev), 3),
                data_coverage=r.get("data_coverage"), data_as_of=r.get("data_as_of"),
            ))
    return out


def _record_event(conn: Any, sub: dict, crossing: Crossing, status: str, detail: Optional[str], at: str) -> None:
    conn.execute(
        text(
            "INSERT INTO alert_events (id, subscription_id, region_id, channel, score, previous_score, threshold,"
            " status, detail, created_at) VALUES (:id, :sid, :rid, :ch, :sc, :ps, :th, :st, :dt, :at)"
        ),
        {
            "id": uuid.uuid4().hex, "sid": sub["id"], "rid": crossing.region_id, "ch": sub["channel"],
            "sc": crossing.score, "ps": crossing.previous_score, "th": float(sub["threshold"]),
            "st": status, "dt": (detail or None) and detail[:300], "at": at,
        },
    )


def deliver(sub: dict, crossing: Crossing, client: Optional[httpx.Client] = None) -> None:
    payload = alert_payload(crossing, sub)
    if sub["channel"] == "webhook":
        post_webhook(sub["target"], payload, client=client)
    else:
        subject, body = alert_email(payload)
        headers = {}
        if payload.get("unsubscribe_url"):
            headers = {
                "List-Unsubscribe": f"<{payload['unsubscribe_url']}>",
                "List-Unsubscribe-Post": "List-Unsubscribe=One-Click",
            }
        send_email(sub["target"], subject, body, headers)


def evaluate_alerts(
    engine: Engine,
    now: Optional[datetime] = None,
    client: Optional[httpx.Client] = None,
) -> dict:
    """Compare current region scores with the last run, alert matching subscriptions,
    then store the new scores as the baseline. Never raises for a failed delivery."""
    now = now or utc_now()
    at = _iso(now)
    cooldown = timedelta(hours=settings.alerts_cooldown_hours)
    send_enabled = bool(settings.alerts_send_enabled)
    summary = {"crossings": 0, "sent": 0, "would_send": 0, "failed": 0, "skipped_cooldown": 0, "send_enabled": send_enabled}

    with engine.begin() as conn:
        regions = [dict(r._mapping) for r in conn.execute(text(
            "SELECT id, name, current_score, data_coverage, data_as_of FROM regions"
        )).fetchall()]
        previous = {r.region_id: r.last_score for r in conn.execute(text(
            "SELECT region_id, last_score FROM alert_state"
        )).fetchall()}
        subs = [dict(r._mapping) for r in conn.execute(text(
            "SELECT * FROM alert_subscriptions WHERE active = 1 AND verified = 1"
        )).fetchall()]
        # Privacy: unconfirmed email addresses are not kept forever.
        conn.execute(
            text("DELETE FROM alert_subscriptions WHERE channel = 'email' AND verified = 0 AND created_at < :cutoff"),
            {"cutoff": _iso(now - timedelta(days=PENDING_EMAIL_TTL_DAYS))},
        )

    # Decide per subscription. Most severe crossing first, so with the per-subscription
    # cooldown an "all" subscription hears about the highest score.
    plan: list[tuple[dict, Crossing, str]] = []
    for sub in subs:
        scoped = regions if sub["region_id"] == ALL_REGIONS else [r for r in regions if r["id"] == sub["region_id"]]
        crossings = sorted(find_crossings(scoped, previous, float(sub["threshold"])), key=lambda c: -c.score)
        summary["crossings"] += len(crossings)
        last = _parse_iso(sub.get("last_notified_at"))
        for crossing in crossings:
            if last is not None and now - last < cooldown:
                plan.append((sub, crossing, "skipped_cooldown"))
                continue
            plan.append((sub, crossing, "deliver"))
            last = now  # the next crossing for this subscription in this run is inside the cooldown

    results: list[tuple[dict, Crossing, str, Optional[str]]] = []
    for sub, crossing, action in plan:
        if action == "skipped_cooldown":
            summary["skipped_cooldown"] += 1
            results.append((sub, crossing, "skipped_cooldown", None))
            continue
        if not send_enabled:
            logger.info(
                "Alerts: would send %s alert for %s (%.2f -> %.2f, threshold %s) to subscription %s",
                sub["channel"], crossing.region_id, crossing.previous_score, crossing.score, sub["threshold"], sub["id"],
            )
            summary["would_send"] += 1
            results.append((sub, crossing, "would_send", "ALERTS_SEND_ENABLED is off"))
            continue
        try:
            deliver(sub, crossing, client=client)
        except DeliveryError as exc:
            logger.warning("Alerts: delivery to subscription %s failed: %s", sub["id"], exc)
            summary["failed"] += 1
            results.append((sub, crossing, "failed", str(exc)))
            continue
        summary["sent"] += 1
        results.append((sub, crossing, "sent", None))

    with engine.begin() as conn:
        for sub, crossing, status, detail in results:
            _record_event(conn, sub, crossing, status, detail, at)
            if status == "sent":
                conn.execute(
                    text("UPDATE alert_subscriptions SET last_notified_at = :at WHERE id = :id"),
                    {"at": at, "id": sub["id"]},
                )
        for r in regions:
            if r["current_score"] is None:
                continue  # keep the last real score as the baseline
            conn.execute(
                text(
                    "INSERT INTO alert_state (region_id, last_score, data_as_of, updated_at)"
                    " VALUES (:rid, :sc, :asof, :at)"
                    " ON CONFLICT(region_id) DO UPDATE SET last_score = excluded.last_score,"
                    " data_as_of = excluded.data_as_of, updated_at = excluded.updated_at"
                ),
                {"rid": r["id"], "sc": float(r["current_score"]), "asof": r.get("data_as_of"), "at": at},
            )
    logger.info("Alert evaluation: %s", summary)
    return summary
