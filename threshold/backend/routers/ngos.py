"""NGO portal: sign-up with a wallet proof, admin review, public directory and a signed-in dashboard.

Mounted under /api/v1:

GET   /ngos/nonce                     -> single-use nonce (5 min) for one wallet-signed message
POST  /ngos/register                  -> apply (EIN checked on ProPublica, wallet signature checked)
GET   /ngos                           -> verified NGOs (optional ?region_id=)
GET   /ngos/{id}                      -> one verified NGO
POST  /ngos/session                   -> sign in with a wallet signature; short-lived session token
GET   /ngos/me                        -> the signed-in NGO (Authorization: Bearer <token>)
PATCH /ngos/me                        -> edit description, website and regions
GET   /ngos/me/dashboard              -> donations received, totals by region, region scores and alerts
GET   /ngos/me/donations.csv          -> the same donations as CSV
GET   /admin/ngos                     -> every application (X-Admin-Token)
POST  /admin/ngos/{id}/recheck        -> run the ProPublica EIN check again (X-Admin-Token)
POST  /admin/ngos/{id}/approve        -> pending -> verified, only when the EIN matched (X-Admin-Token)
POST  /admin/ngos/{id}/reject         -> pending -> rejected (X-Admin-Token)
POST  /admin/ngos/{id}/revoke         -> verified -> revoked (X-Admin-Token)

See services/ngos.py for the signed messages, the EIN check and the session token.
"""
from __future__ import annotations

import logging
import uuid
from typing import Optional

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Request, Response
from pydantic import BaseModel, Field
from sqlalchemy import text
from sqlalchemy.orm import Session

from config import settings
from database import get_db
from rate_limit import SlidingWindowLimiter, client_ip
from security import require_admin
from services import ngos as svc
from services import voting

logger = logging.getLogger(__name__)
router = APIRouter()

# NGO_NONCE_RATE_LIMIT per minute and NGO_REGISTER_RATE_LIMIT per hour, per client IP (0 disables).
nonce_limiter = SlidingWindowLimiter(limit=lambda: settings.ngo_nonce_rate_limit, window_seconds=60.0)
register_limiter = SlidingWindowLimiter(limit=lambda: settings.ngo_register_rate_limit, window_seconds=3600.0)


def _limit(limiter: SlidingWindowLimiter, what: str):
    def dependency(request: Request) -> None:
        retry_after = limiter.check(client_ip(request))
        if retry_after is not None:
            raise HTTPException(
                status_code=429,
                detail=f"Too many {what} from this address. Try again shortly.",
                headers={"Retry-After": str(retry_after)},
            )

    return dependency


limit_nonces = _limit(nonce_limiter, "nonce requests")
limit_registrations = _limit(register_limiter, "NGO registrations")


def _http(exc: svc.NgoError) -> HTTPException:
    return HTTPException(status_code=exc.status, detail=exc.detail)


# ─────────────────────────────────────────────────────────────── models ──
class NonceResponse(BaseModel):
    nonce: str
    issued: str = Field(description="Server time to put on the signed message's issued: line")
    expires_at: str
    registration_format: str
    signin_format: str


class SignedFields(BaseModel):
    wallet: str = Field(..., min_length=32, max_length=44)
    nonce: str = Field(..., min_length=8, max_length=64)
    issued: str = Field(..., min_length=10, max_length=40)
    signature: str = Field(..., min_length=64, max_length=100, description="base58 ed25519 signature")


class RegisterRequest(SignedFields):
    legal_name: str = Field(..., min_length=3, max_length=200)
    ein: str = Field(..., min_length=9, max_length=12, description="US EIN, e.g. 12-3456789")
    website: str = Field(..., max_length=svc.MAX_WEBSITE)
    regions: list[str] = Field(..., min_length=1, max_length=svc.MAX_REGIONS)
    contact_email: Optional[str] = Field(default=None, max_length=svc.MAX_EMAIL)
    description: Optional[str] = Field(default=None, max_length=svc.MAX_DESCRIPTION)


class SessionRequest(SignedFields):
    pass


class UpdateRequest(BaseModel):
    description: Optional[str] = Field(default=None, max_length=svc.MAX_DESCRIPTION)
    website: Optional[str] = Field(default=None, max_length=svc.MAX_WEBSITE)
    regions: Optional[list[str]] = Field(default=None, min_length=1, max_length=svc.MAX_REGIONS)


class ReviewRequest(BaseModel):
    reason: Optional[str] = Field(default=None, max_length=500)


class RegionRef(BaseModel):
    id: str
    name: Optional[str] = None


class WalletProof(BaseModel):
    message: str
    signature: str


class NgoPublic(BaseModel):
    id: str
    name: str
    ein: str
    website: Optional[str]
    description: Optional[str]
    regions: list[RegionRef]
    city: Optional[str]
    state: Optional[str]
    ntee_code: Optional[str]
    irs_name: Optional[str]
    propublica_url: str
    wallet: str
    verified_at: Optional[str]
    wallet_proof: WalletProof


class NgoPrivate(NgoPublic):
    status: str
    status_reason: Optional[str]
    ein_check: str
    ein_check_detail: Optional[str]
    propublica_checked_at: Optional[str]
    subsection_code: Optional[int]
    contact_email: Optional[str]
    created_at: str
    updated_at: str
    editable: bool


class RegisterResponse(BaseModel):
    ngo: NgoPrivate
    message: str


class SessionResponse(BaseModel):
    token: str
    token_type: str = "bearer"
    expires_at: str
    ngo: NgoPrivate


class Donation(BaseModel):
    receipt_id: str
    contribution_id: Optional[str]
    kind: str = Field(description='"solana_pay" or "round_contribution"')
    via: str = Field(description='"partner_round" (round names this NGO as partner) or "direct_wallet"')
    amount_usd: float
    at: Optional[str]
    round_id: Optional[str]
    round_title: Optional[str]
    region_id: Optional[str]
    region_name: Optional[str]
    record_type: Optional[str]
    record_status: Optional[str]
    tx_hash: Optional[str]
    payment_tx: Optional[str]


class RegionTotal(BaseModel):
    region_id: Optional[str]
    region_name: Optional[str]
    amount_usd: float
    count: int


class Totals(BaseModel):
    total_usd: float
    count: int
    by_region: list[RegionTotal]


class RegionStatus(BaseModel):
    id: str
    name: str
    threshold_proximity_score: Optional[float]
    funding_gap: Optional[float]
    alert_level: Optional[str]
    days_to_threshold: Optional[int]
    data_as_of: Optional[str]


class RegionAlert(BaseModel):
    region_id: str
    region_name: str
    alert_level: Optional[str]
    threshold_proximity_score: Optional[float]
    data_as_of: Optional[str]
    last_crossing_at: Optional[str]
    last_crossing_score: Optional[float]
    last_crossing_threshold: Optional[float]


class Dashboard(BaseModel):
    ngo: NgoPrivate
    donations: list[Donation]
    totals: Totals
    regions: list[RegionStatus]
    alerts: list[RegionAlert]
    payout_wallet_active: bool
    donation_sources: str


DONATION_SOURCES = (
    "Contributions to funding rounds that name this NGO's EIN as partner (Solana Pay donations and other "
    "round contributions in THRESHOLD's ledger), plus paid Solana Pay donations sent to this NGO's wallet. "
    "Devnet only: no real money."
)


# ────────────────────────────────────────────────────────────── helpers ──
_COLUMNS = """
    id, legal_name, ein, website, regions, description, contact_email, wallet, status, ein_check, ein_check_detail,
    propublica_name, city, state, ntee_code, subsection_code, propublica_checked_at, wallet_message, wallet_signature,
    status_reason, reviewed_at, created_at, updated_at
"""


def _region_names(db: Session) -> dict[str, str]:
    return dict(db.execute(text("SELECT id, name FROM regions")).fetchall())


def _public_fields(m, names: dict[str, str]) -> dict:
    return dict(
        id=m["id"],
        name=m["legal_name"],
        ein=m["ein"],
        website=m["website"],
        description=m["description"],
        regions=[RegionRef(id=r, name=names.get(r)) for r in svc.split_regions(m["regions"])],
        city=m["city"],
        state=m["state"],
        ntee_code=m["ntee_code"],
        irs_name=m["propublica_name"],
        propublica_url=svc.propublica_url(m["ein"]),
        wallet=m["wallet"],
        verified_at=m["reviewed_at"] if m["status"] == svc.STATUS_VERIFIED else None,
        wallet_proof=WalletProof(message=m["wallet_message"], signature=m["wallet_signature"]),
    )


def _public(m, names: dict[str, str]) -> NgoPublic:
    return NgoPublic(**_public_fields(m, names))


def _private(m, names: dict[str, str]) -> NgoPrivate:
    return NgoPrivate(
        **_public_fields(m, names),
        status=m["status"],
        status_reason=m["status_reason"],
        ein_check=m["ein_check"],
        ein_check_detail=m["ein_check_detail"],
        propublica_checked_at=m["propublica_checked_at"],
        subsection_code=m["subsection_code"],
        contact_email=m["contact_email"],
        created_at=m["created_at"],
        updated_at=m["updated_at"],
        editable=m["status"] in svc.EDITABLE_STATUSES,
    )


def _row(db: Session, ngo_id: str):
    row = db.execute(text(f"SELECT {_COLUMNS} FROM ngos WHERE id = :id"), {"id": ngo_id}).fetchone()
    return row._mapping if row is not None else None


def _row_or_404(db: Session, ngo_id: str):
    m = _row(db, ngo_id)
    if m is None:
        raise HTTPException(status_code=404, detail="NGO not found")
    return m


def _no_store(response: Response) -> None:
    response.headers["Cache-Control"] = "no-store"


def current_ngo(
    authorization: Optional[str] = Header(default=None, alias="Authorization"),
    db: Session = Depends(get_db),
):
    """The NGO a valid ``Authorization: Bearer <session token>`` belongs to (401 otherwise)."""
    scheme, _, token = (authorization or "").partition(" ")
    if scheme.lower() != "bearer" or not token.strip():
        raise HTTPException(status_code=401, detail="Sign in with your NGO wallet first", headers={"WWW-Authenticate": "Bearer"})
    try:
        claims = svc.read_session_token(token.strip())
    except svc.NgoError as exc:
        raise HTTPException(status_code=exc.status, detail=exc.detail, headers={"WWW-Authenticate": "Bearer"}) from None
    m = _row(db, str(claims["ngo"]))
    if m is None or m["wallet"] != claims["wallet"]:
        raise HTTPException(status_code=401, detail="This session no longer matches an NGO; sign in again")
    return m


# ──────────────────────────────────────────────────────── public routes ──
@router.get(
    "/ngos/nonce",
    response_model=NonceResponse,
    summary="A single-use nonce for one wallet-signed NGO registration or sign-in (valid 5 minutes)",
    dependencies=[Depends(limit_nonces)],
    responses={429: {"description": "Rate limited (NGO_NONCE_RATE_LIMIT per IP per minute)"}},
)
def get_nonce(response: Response, db: Session = Depends(get_db)) -> NonceResponse:
    nonce, issued, expires = voting.issue_nonce(db)
    db.commit()
    _no_store(response)
    return NonceResponse(
        nonce=nonce,
        issued=issued,
        expires_at=expires,
        registration_format=svc.build_registration_message("<EIN as NN-NNNNNNN>", "<wallet>", "<nonce>", "<issued>"),
        signin_format=svc.build_signin_message("<wallet>", "<nonce>", "<issued>"),
    )


@router.post(
    "/ngos/register",
    response_model=RegisterResponse,
    status_code=201,
    summary="Apply as an NGO: EIN checked on ProPublica, wallet ownership proven with signMessage",
    dependencies=[Depends(limit_registrations)],
    responses={
        400: {"description": "Unknown nonce"},
        401: {"description": "Signature does not match the wallet and registration"},
        409: {"description": "Nonce used, or EIN or wallet already registered"},
        410: {"description": "Nonce or signed issued time expired"},
        422: {"description": "Bad field, EIN unknown to ProPublica, or IRS name does not match"},
        429: {"description": "Rate limited (NGO_REGISTER_RATE_LIMIT per IP per hour)"},
    },
)
def register(payload: RegisterRequest, response: Response, db: Session = Depends(get_db)) -> RegisterResponse:
    try:
        legal_name = " ".join(payload.legal_name.split())
        if len(legal_name) < 3:
            raise svc.NgoError(422, "legal_name is too short")
        ein = svc.normalize_ein(payload.ein)
        website = svc.clean_website(payload.website)
        email = svc.clean_email(payload.contact_email)
        description = svc.clean_description(payload.description)
        regions = svc.clean_regions(db, payload.regions)
        now = voting.now_utc()
        message = svc.build_registration_message(ein, payload.wallet.strip(), payload.nonce, payload.issued)
        # Signature first: a bad request must not burn someone's nonce.
        wallet = svc.verify_signed(payload.wallet, message, payload.signature, payload.issued, "registration", now)
        # A pending application does not lock its EIN: anyone can read an EIN and
        # legal name on ProPublica, so a squatter must not block the real charity.
        # Several pending applications for one EIN can wait; an admin approves at
        # most one (admin_approve refuses a second verified NGO for an EIN).
        clash = db.execute(
            text(
                "SELECT ein, wallet FROM ngos WHERE "
                "(status IN ('verified', 'revoked') AND REPLACE(ein, '-', '') = :digits) "
                "OR (status IN ('pending', 'verified', 'revoked') AND wallet = :wallet)"
            ),
            {"digits": svc.ein_digits(ein), "wallet": wallet},
        ).fetchone()
        if clash is not None:
            what = "EIN" if svc.ein_digits(clash.ein) == svc.ein_digits(ein) else "wallet"
            raise svc.NgoError(409, f"This {what} already has an NGO application or profile")
        check = svc.check_ein(ein, legal_name)
        if check.status == svc.EIN_NOT_FOUND:
            raise svc.NgoError(422, "ProPublica's Nonprofit Explorer has no organisation with this EIN")
        if check.status == svc.EIN_NAME_MISMATCH:
            raise svc.NgoError(422, f"{check.detail}. Enter your legal name as the IRS has it.")
        svc.consume_nonce(db, payload.nonce, now)
        stamp = voting.iso(now)
        ngo_id = f"ngo_{uuid.uuid4().hex[:12]}"
        db.execute(
            text(
                """
                INSERT INTO ngos (
                    id, legal_name, ein, website, regions, description, contact_email, wallet, status, ein_check,
                    ein_check_detail, propublica_name, city, state, ntee_code, subsection_code, propublica_checked_at,
                    wallet_message, wallet_signature, status_reason, reviewed_at, created_at, updated_at
                ) VALUES (
                    :id, :name, :ein, :website, :regions, :description, :email, :wallet, 'pending', :check,
                    :check_detail, :pp_name, :city, :state, :ntee, :sub, :checked_at,
                    :message, :signature, NULL, NULL, :now, :now
                )
                """
            ),
            {
                "id": ngo_id, "name": legal_name, "ein": ein, "website": website, "regions": ",".join(regions),
                "description": description, "email": email, "wallet": wallet, "check": check.status,
                "check_detail": check.detail, "pp_name": check.propublica_name, "city": check.city,
                "state": check.state, "ntee": check.ntee_code, "sub": check.subsection_code,
                "checked_at": check.checked_at, "message": message, "signature": payload.signature.strip(),
                "now": stamp,
            },
        )
        db.commit()
    except svc.NgoError as exc:
        db.rollback()
        raise _http(exc) from None
    _no_store(response)
    logger.info("NGO application %s received (EIN check %s)", ngo_id, check.status)
    note = (
        "Application received. An admin reviews it before the profile is public."
        if check.status == svc.EIN_MATCHED
        else "Application received, but ProPublica could not be reached to check the EIN. An admin will re-check it."
    )
    return RegisterResponse(ngo=_private(_row_or_404(db, ngo_id), _region_names(db)), message=note)


@router.get("/ngos", response_model=list[NgoPublic], summary="Verified NGOs (optionally only those working in a region)")
def list_ngos(region_id: Optional[str] = Query(default=None, max_length=64), db: Session = Depends(get_db)) -> list[NgoPublic]:
    names = _region_names(db)
    rows = db.execute(
        text(f"SELECT {_COLUMNS} FROM ngos WHERE status = 'verified' ORDER BY legal_name, id")
    ).fetchall()
    out = []
    for row in rows:
        m = row._mapping
        if region_id and region_id not in svc.split_regions(m["regions"]):
            continue
        out.append(_public(m, names))
    return out


# ───────────────────────────────────────────────────── signed-in routes ──
@router.post(
    "/ngos/session",
    response_model=SessionResponse,
    summary="Sign in to the NGO dashboard by signing a nonce with the NGO's wallet",
    responses={
        400: {"description": "Unknown nonce"},
        401: {"description": "Signature does not match the wallet"},
        404: {"description": "No NGO uses this wallet"},
        409: {"description": "Nonce already used"},
        410: {"description": "Nonce or signed issued time expired"},
    },
)
def sign_in(payload: SessionRequest, response: Response, db: Session = Depends(get_db)) -> SessionResponse:
    try:
        now = voting.now_utc()
        message = svc.build_signin_message(payload.wallet.strip(), payload.nonce, payload.issued)
        wallet = svc.verify_signed(payload.wallet, message, payload.signature, payload.issued, "sign-in", now)
        row = db.execute(
            text("SELECT id FROM ngos WHERE wallet = :w ORDER BY created_at DESC, id LIMIT 1"), {"w": wallet}
        ).fetchone()
        if row is None:
            raise svc.NgoError(404, "No NGO is registered with this wallet")
        svc.consume_nonce(db, payload.nonce, now)
        db.commit()
    except svc.NgoError as exc:
        db.rollback()
        raise _http(exc) from None
    token, expires = svc.issue_session_token(row.id, wallet, now)
    _no_store(response)
    return SessionResponse(token=token, expires_at=expires, ngo=_private(_row_or_404(db, row.id), _region_names(db)))


@router.get("/ngos/me", response_model=NgoPrivate, summary="The signed-in NGO (Authorization: Bearer <session token>)")
def get_me(response: Response, ngo=Depends(current_ngo), db: Session = Depends(get_db)) -> NgoPrivate:
    _no_store(response)
    return _private(ngo, _region_names(db))


@router.patch(
    "/ngos/me",
    response_model=NgoPrivate,
    summary="Edit the signed-in NGO's description, website and regions",
    responses={409: {"description": "Rejected or revoked NGOs cannot edit"}, 422: {"description": "Bad field"}},
)
def update_me(payload: UpdateRequest, response: Response, ngo=Depends(current_ngo), db: Session = Depends(get_db)) -> NgoPrivate:
    _no_store(response)
    if ngo["status"] not in svc.EDITABLE_STATUSES:
        raise HTTPException(status_code=409, detail=f"This NGO is {ngo['status']} and cannot be edited")
    fields = payload.model_fields_set
    updates: dict[str, object] = {}
    try:
        if "description" in fields:
            updates["description"] = svc.clean_description(payload.description)
        if "website" in fields:
            updates["website"] = svc.clean_website(payload.website)
        if "regions" in fields:
            updates["regions"] = ",".join(svc.clean_regions(db, payload.regions or []))
    except svc.NgoError as exc:
        raise _http(exc) from None
    if updates:
        updates["updated_at"] = svc.now_iso()
        assignments = ", ".join(f"{k} = :{k}" for k in updates)
        db.execute(text(f"UPDATE ngos SET {assignments} WHERE id = :id"), {**updates, "id": ngo["id"]})
        db.commit()
    return _private(_row_or_404(db, ngo["id"]), _region_names(db))


def _visible_donations(db: Session, ngo: dict) -> list[dict]:
    """Donations are tied to an EIN, so only a verified NGO sees them: an
    application that an admin has not approved could belong to anyone."""
    if ngo["status"] != svc.STATUS_VERIFIED:
        return []
    return svc.donations_received(db, ngo["ein"], ngo["wallet"])


@router.get("/ngos/me/dashboard", response_model=Dashboard, summary="Donations received, totals by region, region scores and alerts")
def get_dashboard(response: Response, ngo=Depends(current_ngo), db: Session = Depends(get_db)) -> Dashboard:
    _no_store(response)
    donations = _visible_donations(db, ngo)
    regions, alerts = svc.region_status(db, svc.split_regions(ngo["regions"]))
    return Dashboard(
        ngo=_private(ngo, _region_names(db)),
        donations=[Donation(**d) for d in donations],
        totals=Totals(**svc.totals_by_region(donations)),
        regions=[RegionStatus(**r) for r in regions],
        alerts=[RegionAlert(**a) for a in alerts],
        payout_wallet_active=ngo["status"] == svc.STATUS_VERIFIED,
        donation_sources=DONATION_SOURCES,
    )


@router.get(
    "/ngos/me/donations.csv",
    summary="The signed-in NGO's donations as CSV",
    response_class=Response,
    responses={200: {"content": {"text/csv": {}}}},
)
def get_donations_csv(ngo=Depends(current_ngo), db: Session = Depends(get_db)) -> Response:
    body = svc.donations_csv(_visible_donations(db, ngo))
    return Response(
        content=body,
        media_type="text/csv; charset=utf-8",
        headers={
            "Content-Disposition": f'attachment; filename="threshold-{ngo["id"]}-donations.csv"',
            "Cache-Control": "no-store",
        },
    )


@router.get(
    "/ngos/{ngo_id}",
    response_model=NgoPublic,
    summary="One verified NGO's public profile",
    responses={404: {"description": "Unknown or not verified"}},
)
def get_ngo(ngo_id: str, db: Session = Depends(get_db)) -> NgoPublic:
    m = _row(db, ngo_id)
    if m is None or m["status"] != svc.STATUS_VERIFIED:
        raise HTTPException(status_code=404, detail="NGO not found or not verified")
    return _public(m, _region_names(db))


# ────────────────────────────────────────────────────────── admin routes ──
admin_only = [Depends(require_admin)]
_ADMIN_RESPONSES = {403: {"description": "Missing or wrong X-Admin-Token"}, 404: {"description": "Unknown NGO"}}


@router.get("/admin/ngos", response_model=list[NgoPrivate], dependencies=admin_only, summary="Every NGO application (admin)")
def admin_list(
    response: Response,
    status: Optional[str] = Query(default=None, pattern="^(pending|verified|rejected|revoked)$"),
    db: Session = Depends(get_db),
) -> list[NgoPrivate]:
    _no_store(response)
    names = _region_names(db)
    sql = f"SELECT {_COLUMNS} FROM ngos" + (" WHERE status = :s" if status else "") + " ORDER BY created_at DESC, id"
    return [_private(r._mapping, names) for r in db.execute(text(sql), {"s": status}).fetchall()]


def _set_status(db: Session, ngo_id: str, status: str, reason: Optional[str]) -> None:
    now = svc.now_iso()
    db.execute(
        text("UPDATE ngos SET status = :s, status_reason = :r, reviewed_at = :now, updated_at = :now WHERE id = :id"),
        {"s": status, "r": (reason or "").strip() or None, "now": now, "id": ngo_id},
    )
    db.commit()
    logger.info("NGO %s is now %s", ngo_id, status)


@router.post(
    "/admin/ngos/{ngo_id}/recheck",
    response_model=NgoPrivate,
    dependencies=admin_only,
    summary="Run the ProPublica EIN check again (admin)",
    responses={**_ADMIN_RESPONSES, 409: {"description": "Only pending applications are re-checked"}},
)
def admin_recheck(ngo_id: str, db: Session = Depends(get_db)) -> NgoPrivate:
    m = _row_or_404(db, ngo_id)
    if m["status"] != svc.STATUS_PENDING:
        raise HTTPException(status_code=409, detail=f"This NGO is {m['status']}; only pending applications are re-checked")
    check = svc.check_ein(m["ein"], m["legal_name"])
    db.execute(
        text(
            """
            UPDATE ngos SET ein_check = :check, ein_check_detail = :detail,
                propublica_name = COALESCE(:pp_name, propublica_name), city = COALESCE(:city, city),
                state = COALESCE(:state, state), ntee_code = COALESCE(:ntee, ntee_code),
                subsection_code = COALESCE(:sub, subsection_code), propublica_checked_at = :at, updated_at = :now
            WHERE id = :id
            """
        ),
        {
            "check": check.status, "detail": check.detail, "pp_name": check.propublica_name, "city": check.city,
            "state": check.state, "ntee": check.ntee_code, "sub": check.subsection_code, "at": check.checked_at,
            "now": svc.now_iso(), "id": ngo_id,
        },
    )
    db.commit()
    return _private(_row_or_404(db, ngo_id), _region_names(db))


@router.post(
    "/admin/ngos/{ngo_id}/approve",
    response_model=NgoPrivate,
    dependencies=admin_only,
    summary="Approve a pending NGO whose EIN matched (admin); its wallet becomes a payout wallet",
    responses={**_ADMIN_RESPONSES, 409: {"description": "Not pending, EIN not matched, or EIN/wallet already verified"}},
)
def admin_approve(ngo_id: str, payload: Optional[ReviewRequest] = None, db: Session = Depends(get_db)) -> NgoPrivate:
    m = _row_or_404(db, ngo_id)
    if m["status"] != svc.STATUS_PENDING:
        raise HTTPException(status_code=409, detail=f"This NGO is {m['status']}; only pending applications are approved")
    if m["ein_check"] != svc.EIN_MATCHED:
        raise HTTPException(
            status_code=409, detail=f"The EIN check is '{m['ein_check']}', not 'matched'. Re-check the EIN or reject the application."
        )
    other = db.execute(
        text(
            "SELECT id FROM ngos WHERE status = 'verified' AND id != :id AND (REPLACE(ein, '-', '') = :d OR wallet = :w)"
        ),
        {"id": ngo_id, "d": svc.ein_digits(m["ein"]), "w": m["wallet"]},
    ).fetchone()
    if other is not None:
        raise HTTPException(status_code=409, detail="Another verified NGO already uses this EIN or wallet")
    _set_status(db, ngo_id, svc.STATUS_VERIFIED, payload.reason if payload else None)
    return _private(_row_or_404(db, ngo_id), _region_names(db))


@router.post(
    "/admin/ngos/{ngo_id}/reject",
    response_model=NgoPrivate,
    dependencies=admin_only,
    summary="Reject a pending NGO application (admin)",
    responses={**_ADMIN_RESPONSES, 409: {"description": "Not pending"}},
)
def admin_reject(ngo_id: str, payload: Optional[ReviewRequest] = None, db: Session = Depends(get_db)) -> NgoPrivate:
    m = _row_or_404(db, ngo_id)
    if m["status"] != svc.STATUS_PENDING:
        raise HTTPException(status_code=409, detail=f"This NGO is {m['status']}; only pending applications are rejected")
    _set_status(db, ngo_id, svc.STATUS_REJECTED, payload.reason if payload else None)
    return _private(_row_or_404(db, ngo_id), _region_names(db))


@router.post(
    "/admin/ngos/{ngo_id}/revoke",
    response_model=NgoPrivate,
    dependencies=admin_only,
    summary="Revoke a verified NGO (admin); its wallet stops being a payout wallet",
    responses={**_ADMIN_RESPONSES, 409: {"description": "Not verified"}},
)
def admin_revoke(ngo_id: str, payload: Optional[ReviewRequest] = None, db: Session = Depends(get_db)) -> NgoPrivate:
    m = _row_or_404(db, ngo_id)
    if m["status"] != svc.STATUS_VERIFIED:
        raise HTTPException(status_code=409, detail=f"This NGO is {m['status']}; only verified NGOs are revoked")
    _set_status(db, ngo_id, svc.STATUS_REVOKED, payload.reason if payload else None)
    return _private(_row_or_404(db, ngo_id), _region_names(db))
