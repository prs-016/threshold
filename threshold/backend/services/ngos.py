"""NGO portal: EIN checks, wallet-signed messages, dashboard sessions and donation views.

Registration. A charity sends its legal name, US EIN, website, regions, an
optional contact email and a Solana wallet, plus an ed25519 signature
(``signMessage``) by that wallet over this exact UTF-8 text::

    THRESHOLD NGO registration
    ein:<EIN as NN-NNNNNNN>
    wallet:<base58 public key>
    nonce:<single-use server nonce>
    issued:<ISO 8601 time>

Sign-in to the dashboard uses the same nonce flow with::

    THRESHOLD NGO sign-in
    wallet:<base58 public key>
    nonce:<single-use server nonce>
    issued:<ISO 8601 time>

Nonces, the issued-time window and the signature check are the donor-voting
ones (services/voting.py); the different first lines keep a vote signature
from ever being accepted here and the other way round.

EIN check. ProPublica's Nonprofit Explorer (backend/ingest/propublica.py) must
know the EIN and its IRS name must match the legal name given (same word test
as the charity registry). What it returns is stored: IRS name, city, state,
NTEE code (when given) and IRS subsection. An application only becomes
``verified`` when that check matched and an admin approved it.

Sessions. A successful sign-in gets a short-lived token:
``v1.<base64url JSON {ngo, wallet, iat, exp}>.<base64url HMAC-SHA256>`` keyed
by NGO_SESSION_SECRET (or a random per-process key when that is empty).

Donations received. Two sources, both already in THRESHOLD's own ledger:

- contributions to funding rounds whose partner EIN is this NGO's EIN
  (``solana_transactions`` tranche 0: Solana Pay donations and other round
  contributions), one entry per contribution id;
- paid Solana Pay donations whose recipient is this NGO's wallet.
"""
from __future__ import annotations

import base64
import csv
import hashlib
import hmac
import io
import json
import re
import secrets
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any, Callable, Optional
from urllib.parse import urlsplit

from sqlalchemy import text
from sqlalchemy.orm import Session

from config import settings
from ingest import propublica
from ingest.common import SourceError, make_client, utc_now
from services import voting

STATUS_PENDING = "pending"
STATUS_VERIFIED = "verified"
STATUS_REJECTED = "rejected"
STATUS_REVOKED = "revoked"
STATUSES = (STATUS_PENDING, STATUS_VERIFIED, STATUS_REJECTED, STATUS_REVOKED)
# Statuses that hold on to an EIN and a wallet (a rejected application frees both).
BLOCKING_STATUSES = (STATUS_PENDING, STATUS_VERIFIED, STATUS_REVOKED)
EDITABLE_STATUSES = (STATUS_PENDING, STATUS_VERIFIED)

EIN_MATCHED = "matched"
EIN_UNAVAILABLE = "unavailable"
EIN_NAME_MISMATCH = "name_mismatch"
EIN_NOT_FOUND = "not_found"

REGISTER_HEADER = "THRESHOLD NGO registration"
SIGNIN_HEADER = "THRESHOLD NGO sign-in"

MAX_REGIONS = 8
MAX_DESCRIPTION = 1000
MAX_WEBSITE = 300
MAX_EMAIL = 254
# Region alert levels shown as active alerts on the dashboard.
ACTIVE_ALERT_LEVELS = ("critical", "high", "watch")
CROSSING_WINDOW_DAYS = 30

_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


class NgoError(Exception):
    """A request that cannot be accepted. ``status`` is the HTTP status to answer with."""

    def __init__(self, status: int, detail: str) -> None:
        super().__init__(detail)
        self.status = status
        self.detail = detail


# ───────────────────────────────────────────────────────── field checks ──
def normalize_ein(raw: str) -> str:
    """Any 9-digit EIN spelling -> "NN-NNNNNNN". Raises NgoError(422) otherwise."""
    try:
        digits = propublica.ein_digits(str(raw or ""))
    except ValueError:
        raise NgoError(422, "EIN must have 9 digits, like 12-3456789") from None
    return f"{digits[:2]}-{digits[2:]}"


def ein_digits(ein: str) -> str:
    return re.sub(r"\D", "", ein or "")


def clean_website(raw: Optional[str]) -> str:
    value = (raw or "").strip()
    if not value or len(value) > MAX_WEBSITE or any(ch.isspace() for ch in value):
        raise NgoError(422, f"website must be an http(s) URL of at most {MAX_WEBSITE} characters")
    parts = urlsplit(value)
    if parts.scheme.lower() not in ("http", "https") or "." not in (parts.hostname or ""):
        raise NgoError(422, "website must be an http(s) URL, like https://example.org")
    return value


def clean_email(raw: Optional[str]) -> Optional[str]:
    value = (raw or "").strip()
    if not value:
        return None
    if len(value) > MAX_EMAIL or not _EMAIL_RE.match(value):
        raise NgoError(422, "contact_email is not a valid email address")
    return value


def clean_description(raw: Optional[str]) -> Optional[str]:
    value = (raw or "").replace("\r\n", "\n").strip()
    if len(value) > MAX_DESCRIPTION:
        raise NgoError(422, f"description must be at most {MAX_DESCRIPTION} characters")
    return value or None


def clean_regions(db: Session, regions: list[str]) -> list[str]:
    """Known region ids, de-duplicated, in the order given (1 to MAX_REGIONS)."""
    wanted = list(dict.fromkeys(str(r).strip() for r in regions or [] if str(r).strip()))
    if not 1 <= len(wanted) <= MAX_REGIONS:
        raise NgoError(422, f"pick 1 to {MAX_REGIONS} regions")
    known = {row[0] for row in db.execute(text("SELECT id FROM regions")).fetchall()}
    unknown = [r for r in wanted if r not in known]
    if unknown:
        raise NgoError(422, f"unknown region id: {', '.join(unknown)}")
    return wanted


def split_regions(stored: Optional[str]) -> list[str]:
    return [part for part in (stored or "").split(",") if part]


# ───────────────────────────────────────────────────── signed messages ──
def build_registration_message(ein: str, wallet: str, nonce: str, issued: str) -> str:
    line = voting.single_line
    return "\n".join(
        (
            REGISTER_HEADER,
            f"ein:{line('ein', ein)}",
            f"wallet:{line('wallet', wallet)}",
            f"nonce:{line('nonce', nonce)}",
            f"issued:{line('issued', issued)}",
        )
    )


def build_signin_message(wallet: str, nonce: str, issued: str) -> str:
    line = voting.single_line
    return "\n".join(
        (
            SIGNIN_HEADER,
            f"wallet:{line('wallet', wallet)}",
            f"nonce:{line('nonce', nonce)}",
            f"issued:{line('issued', issued)}",
        )
    )


def verify_signed(wallet: str, message: str, signature: str, issued: str, what: str, now: datetime) -> str:
    """Issued-time window, then the ed25519 signature (services/voting.py). Returns the wallet."""
    try:
        voting.check_issued(issued, now, what=what)
        return voting.verify_wallet_signature(wallet, message, signature, what=what)
    except voting.VoteRejected as exc:
        raise NgoError(exc.status, exc.detail) from None


def consume_nonce(db: Session, nonce: str, now: datetime) -> None:
    try:
        voting.consume_nonce(db, nonce, voting.iso(now))
    except voting.VoteRejected as exc:
        raise NgoError(exc.status, exc.detail) from None


# ─────────────────────────────────────────────────────────── EIN check ──
# Tests replace this with a client on an httpx.MockTransport.
http_client_factory: Callable[[], Any] = make_client


@dataclass(frozen=True)
class EinCheck:
    status: str
    detail: Optional[str] = None
    propublica_name: Optional[str] = None
    city: Optional[str] = None
    state: Optional[str] = None
    ntee_code: Optional[str] = None
    subsection_code: Optional[int] = None
    checked_at: Optional[str] = None


def check_ein(ein: str, legal_name: str) -> EinCheck:
    """Look the EIN up on ProPublica's Nonprofit Explorer and compare the IRS name."""
    at = utc_now()
    try:
        with http_client_factory() as client:
            payload = propublica.fetch(client, ein)
    except Exception as exc:
        return EinCheck(EIN_UNAVAILABLE, f"ProPublica Nonprofit Explorer could not be reached ({type(exc).__name__})", checked_at=at)
    if payload is None:
        return EinCheck(EIN_NOT_FOUND, "ProPublica Nonprofit Explorer has no organisation with this EIN", checked_at=at)
    try:
        parsed = propublica.parse(payload, ein)
    except (SourceError, ValueError) as exc:
        return EinCheck(EIN_UNAVAILABLE, f"ProPublica answer could not be used: {exc}"[:300], checked_at=at)
    fields = dict(
        propublica_name=parsed.get("verified_name"),
        city=parsed.get("city"),
        state=parsed.get("state"),
        ntee_code=propublica.parse_ntee(payload),
        subsection_code=parsed.get("subsection_code"),
        checked_at=at,
    )
    irs_name = parsed.get("verified_name")
    if not irs_name or not propublica.names_match(legal_name, irs_name):
        return EinCheck(EIN_NAME_MISMATCH, f"The IRS name for this EIN is {irs_name!r}", **fields)
    return EinCheck(EIN_MATCHED, None, **fields)


def propublica_url(ein: str) -> str:
    return f"https://projects.propublica.org/nonprofits/organizations/{ein_digits(ein)}"


# ───────────────────────────────────────────────────────────── sessions ──
_EPHEMERAL_KEY = secrets.token_bytes(32)


def _session_key() -> bytes:
    return settings.ngo_session_secret.encode("utf-8") if settings.ngo_session_secret else _EPHEMERAL_KEY


def _b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def _unb64(data: str) -> bytes:
    return base64.urlsafe_b64decode(data + "=" * (-len(data) % 4))


def _mac(body: str) -> str:
    return _b64(hmac.new(_session_key(), f"v1.{body}".encode("ascii"), hashlib.sha256).digest())


def issue_session_token(ngo_id: str, wallet: str, now: Optional[datetime] = None) -> tuple[str, str]:
    """(token, expires_at ISO). Lifetime NGO_SESSION_TTL_MINUTES."""
    now = now or voting.now_utc()
    ttl = max(1, int(settings.ngo_session_ttl_minutes))
    expires = now + timedelta(minutes=ttl)
    claims = {"ngo": ngo_id, "wallet": wallet, "iat": int(now.timestamp()), "exp": int(expires.timestamp())}
    body = _b64(json.dumps(claims, separators=(",", ":"), sort_keys=True).encode("utf-8"))
    return f"v1.{body}.{_mac(body)}", voting.iso(expires)


def read_session_token(token: str, now: Optional[datetime] = None) -> dict:
    """The token's claims, or NgoError(401) when it is malformed, forged or expired."""
    parts = (token or "").strip().split(".")
    if len(parts) != 3 or parts[0] != "v1" or not parts[1] or not parts[2]:
        raise NgoError(401, "missing or malformed session token; sign in again")
    body, mac = parts[1], parts[2]
    if not hmac.compare_digest(mac, _mac(body)):
        raise NgoError(401, "invalid session token; sign in again")
    try:
        claims = json.loads(_unb64(body))
    except (ValueError, json.JSONDecodeError):
        raise NgoError(401, "invalid session token; sign in again") from None
    now_ts = (now or voting.now_utc()).timestamp()
    if not isinstance(claims, dict) or not isinstance(claims.get("exp"), int) or claims["exp"] <= now_ts:
        raise NgoError(401, "session expired; sign in again")
    if not claims.get("ngo") or not claims.get("wallet"):
        raise NgoError(401, "invalid session token; sign in again")
    return claims


# ─────────────────────────────────────────────────────── payout wallets ──
def verified_wallets(db: Any, region_id: Optional[str] = None) -> list[str]:
    """Wallets of verified NGOs (those working in region_id, when given), oldest approval first."""
    rows = db.execute(
        text("SELECT wallet, regions FROM ngos WHERE status = :s ORDER BY reviewed_at, id"),
        {"s": STATUS_VERIFIED},
    ).fetchall()
    out: list[str] = []
    for wallet, regions in rows:
        if region_id and region_id not in split_regions(regions):
            continue
        if wallet not in out:
            out.append(wallet)
    return out


# ──────────────────────────────────────────────────── donations received ──
def _memo(raw: Optional[str]) -> dict:
    try:
        value = json.loads(raw or "")
    except (TypeError, ValueError):
        return {}
    return value if isinstance(value, dict) else {}


def donations_received(db: Session, ein: str, wallet: str) -> list[dict]:
    """Every contribution this NGO received, newest first (see the module docstring)."""
    rows = db.execute(
        text(
            """
            SELECT st.tx_hash, st.round_id, st.amount_usdc, st.timestamp, st.status, st.record_type, st.memo,
                   fr.title AS round_title, fr.region_id, r.name AS region_name
            FROM solana_transactions st
            JOIN funding_rounds fr ON fr.id = st.round_id
            LEFT JOIN regions r ON r.id = fr.region_id
            WHERE st.tranche = 0 AND fr.partner_ein IS NOT NULL
              AND REPLACE(fr.partner_ein, '-', '') = :digits
            ORDER BY st.timestamp, st.tx_hash
            """
        ),
        {"digits": ein_digits(ein)},
    ).fetchall()
    by_key: dict[str, dict] = {}
    for row in rows:
        m = row._mapping
        memo = _memo(m["memo"])
        key = str(memo.get("contribution_id") or m["tx_hash"])
        item = by_key.setdefault(
            key,
            {
                "receipt_id": key,
                "contribution_id": memo.get("contribution_id"),
                "kind": "round_contribution",
                "via": "partner_round",
                "amount_usd": round(float(m["amount_usdc"]), 2),
                "at": m["timestamp"],
                "round_id": m["round_id"],
                "round_title": m["round_title"],
                "region_id": m["region_id"],
                "region_name": m["region_name"],
                "record_type": None,
                "record_status": None,
                "tx_hash": None,
                "payment_tx": None,
            },
        )
        is_transfer = m["record_type"] == "solana_pay" or memo.get("kind") == "solana_pay"
        if is_transfer:
            item["kind"] = "solana_pay"
            item["payment_tx"] = m["tx_hash"]
        else:
            item["tx_hash"] = m["tx_hash"]
            item["record_type"] = m["record_type"]
            item["record_status"] = m["status"]
            if memo.get("payment_tx"):
                item["kind"] = "solana_pay"
                item["payment_tx"] = item["payment_tx"] or memo["payment_tx"]
        if m["timestamp"] and (not item["at"] or str(m["timestamp"]) < str(item["at"])):
            item["at"] = m["timestamp"]

    direct = db.execute(
        text(
            """
            SELECT d.contribution_id, d.round_id, d.amount_usd, d.paid_at, d.tx_signature, d.record_tx_hash,
                   d.record_type, fr.title AS round_title, fr.region_id, r.name AS region_name
            FROM solana_pay_donations d
            LEFT JOIN funding_rounds fr ON fr.id = d.round_id
            LEFT JOIN regions r ON r.id = fr.region_id
            WHERE d.status = 'paid' AND d.recipient = :wallet
            """
        ),
        {"wallet": wallet},
    ).fetchall()
    for row in direct:
        m = row._mapping
        key = str(m["contribution_id"] or m["tx_signature"])
        if key in by_key:
            continue
        by_key[key] = {
            "receipt_id": key,
            "contribution_id": m["contribution_id"],
            "kind": "solana_pay",
            "via": "direct_wallet",
            "amount_usd": round(float(m["amount_usd"]), 2),
            "at": m["paid_at"],
            "round_id": m["round_id"],
            "round_title": m["round_title"],
            "region_id": m["region_id"],
            "region_name": m["region_name"],
            "record_type": m["record_type"],
            "record_status": None,
            "tx_hash": m["record_tx_hash"],
            "payment_tx": m["tx_signature"],
        }
    return sorted(by_key.values(), key=lambda d: (str(d["at"] or ""), d["receipt_id"]), reverse=True)


def totals_by_region(donations: list[dict]) -> dict:
    groups: dict[Optional[str], dict] = {}
    for d in donations:
        g = groups.setdefault(
            d["region_id"], {"region_id": d["region_id"], "region_name": d["region_name"], "amount_usd": 0.0, "count": 0}
        )
        g["amount_usd"] = round(g["amount_usd"] + float(d["amount_usd"]), 2)
        g["count"] += 1
    by_region = sorted(groups.values(), key=lambda g: (-g["amount_usd"], str(g["region_name"] or "")))
    return {
        "total_usd": round(sum(float(d["amount_usd"]) for d in donations), 2),
        "count": len(donations),
        "by_region": by_region,
    }


def region_status(db: Session, region_ids: list[str]) -> tuple[list[dict], list[dict]]:
    """(regions with score and funding gap, active alerts) for the NGO's regions, in its order."""
    if not region_ids:
        return [], []
    params = {f"r{i}": r for i, r in enumerate(region_ids)}
    placeholders = ", ".join(f":r{i}" for i in range(len(region_ids)))
    rows = {
        row._mapping["id"]: dict(row._mapping)
        for row in db.execute(
            text(
                f"SELECT id, name, current_score, funding_gap, alert_level, days_to_threshold, data_as_of "
                f"FROM regions WHERE id IN ({placeholders})"
            ),
            params,
        ).fetchall()
    }
    since = (voting.now_utc() - timedelta(days=CROSSING_WINDOW_DAYS)).isoformat()
    crossings: dict[str, dict] = {}
    for row in db.execute(
        text(
            f"SELECT region_id, score, threshold, created_at FROM alert_events "
            f"WHERE region_id IN ({placeholders}) AND status IN ('sent', 'would_send') AND created_at >= :since "
            f"ORDER BY created_at DESC"
        ),
        {**params, "since": since},
    ).fetchall():
        m = row._mapping
        crossings.setdefault(m["region_id"], dict(m))

    regions, alerts = [], []
    for rid in region_ids:
        m = rows.get(rid)
        if m is None:
            continue
        regions.append(
            {
                "id": rid,
                "name": m["name"],
                "threshold_proximity_score": m["current_score"],
                "funding_gap": m["funding_gap"],
                "alert_level": m["alert_level"],
                "days_to_threshold": m["days_to_threshold"],
                "data_as_of": m["data_as_of"],
            }
        )
        crossing = crossings.get(rid)
        if m["alert_level"] in ACTIVE_ALERT_LEVELS or crossing:
            alerts.append(
                {
                    "region_id": rid,
                    "region_name": m["name"],
                    "alert_level": m["alert_level"],
                    "threshold_proximity_score": m["current_score"],
                    "data_as_of": m["data_as_of"],
                    "last_crossing_at": crossing["created_at"] if crossing else None,
                    "last_crossing_score": crossing["score"] if crossing else None,
                    "last_crossing_threshold": crossing["threshold"] if crossing else None,
                }
            )
    return regions, alerts


CSV_COLUMNS = (
    "date", "kind", "amount_usd", "round_id", "round_title", "region_id", "region_name",
    "record_type", "receipt_id", "receipt_url", "record_tx", "payment_tx",
)


def _csv_safe(value: Any) -> Any:
    """Keep spreadsheet apps from running a cell as a formula."""
    if isinstance(value, str) and value[:1] in ("=", "+", "-", "@", "\t", "\r"):
        return "'" + value
    return "" if value is None else value


def donations_csv(donations: list[dict]) -> str:
    base = (settings.public_app_url or "").rstrip("/")
    out = io.StringIO()
    writer = csv.writer(out, lineterminator="\n")
    writer.writerow(CSV_COLUMNS)
    for d in donations:
        receipt_path = f"/receipt/{d['receipt_id']}"
        writer.writerow(
            [
                _csv_safe(v)
                for v in (
                    d["at"], d["kind"], f"{float(d['amount_usd']):.2f}", d["round_id"], d["round_title"], d["region_id"],
                    d["region_name"], d["record_type"], d["receipt_id"], f"{base}{receipt_path}" if base else receipt_path,
                    d["tx_hash"], d["payment_tx"],
                )
            ]
        )
    return out.getvalue()


def now_iso() -> str:
    return voting.iso(datetime.now(timezone.utc))


def map_features(db: Any) -> list[dict]:
    """Verified NGOs for the map (services/map_layers.py): one point per region
    the NGO works in, at that region's centre. Public profile fields only; the
    contact email and wallet are never included."""
    from services.map_layers import feature, point, region_index

    regions = region_index(db)
    rows = db.execute(
        text(
            "SELECT id, legal_name, ein, website, city, state, regions, reviewed_at "
            "FROM ngos WHERE status = :s ORDER BY legal_name, id"
        ),
        {"s": STATUS_VERIFIED},
    ).mappings().fetchall()
    out = []
    for row in rows:
        for rid in split_regions(row["regions"]):
            reg = regions.get(rid) or {}
            geom = point(reg.get("lat"), reg.get("lon"))
            out.append(feature(f"ngo:{row['id']}:{rid}", geom, {
                "kind": "ngo",
                "id": row["id"],
                "name": row["legal_name"],
                "ein": row["ein"],
                "website": row["website"] or None,
                "city": row["city"],
                "state": row["state"],
                "region_id": rid,
                "region_name": reg.get("name"),
                "position_basis": "region centre" if geom else None,
                "date": (row["reviewed_at"] or "")[:10] or None,
                "status": STATUS_VERIFIED,
                "link": f"/ngos/{row['id']}",
                "source": "THRESHOLD NGO portal (EIN checked on ProPublica, approved by an admin)",
                "source_url": propublica_url(row["ein"]),
            }))
    return out
