"""Sponsor matching pools. Mounted under /api/v1/matching.

GET  /pools                 -> all pools with live progress (filters: region_id, round_id)
GET  /pools/{id}            -> one pool with every match
GET  /quote                 -> what active pools would add to a donation now (round_id, amount_usd)
POST /pools                 -> create (X-Admin-Token)
POST /pools/{id}/close      -> close now (X-Admin-Token)
POST /pools/{id}/sync       -> match paid donations the pool has not seen yet (X-Admin-Token)
POST /pools/{id}/settle     -> record the sponsor's devnet USDC transfer to the NGO, checked on chain (X-Admin-Token)

See services/matching.py for how matches are made and settlements checked.
"""
from __future__ import annotations

import logging
import uuid
from typing import Any, Optional, Union

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from config import settings
from database import get_db
from security import require_admin
from services import matching as svc
from services.solana_service import rpc_is_devnet_or_local

logger = logging.getLogger(__name__)
router = APIRouter()

ADMIN_RESPONSES = {403: {"description": "Missing or wrong X-Admin-Token"}, 404: {"description": "Unknown pool"}}


# ─────────────────────────────────────────────────────────────── models ──
class PoolCreate(BaseModel):
    sponsor_name: str = Field(..., min_length=2, max_length=120)
    sponsor_wallet: str = Field(..., min_length=32, max_length=44, description="The sponsor's Solana wallet (base58)")
    ngo_wallet: Optional[str] = Field(
        default=None, min_length=32, max_length=44, description="The NGO wallet that receives the settlement (devnet USDC)"
    )
    region_id: Optional[str] = Field(default=None, max_length=64)
    round_id: Optional[str] = Field(default=None, max_length=64)
    ratio: Union[float, str] = Field(..., description='Match per $1 donated: 1, 2, "1:1" or "2:1" (at most 10:1)')
    cap_usd: float = Field(..., gt=0, le=svc.MAX_CAP_USD)
    starts_at: Optional[str] = Field(default=None, description="ISO 8601; default now")
    ends_at: str = Field(..., description="ISO 8601, after starts_at and in the future")
    note: Optional[str] = Field(default=None, max_length=500)

    @field_validator("sponsor_name")
    @classmethod
    def _name(cls, value: str) -> str:
        value = " ".join(value.split())
        if len(value) < 2:
            raise ValueError("sponsor_name is too short")
        return value

    @field_validator("ratio")
    @classmethod
    def _ratio(cls, value: Any) -> float:
        return svc.parse_ratio(value)


class SettleRequest(BaseModel):
    signature: str = Field(..., min_length=64, max_length=100, description="The sponsor's devnet USDC transfer signature")
    ngo_wallet: Optional[str] = Field(
        default=None, min_length=32, max_length=44, description="Needed when the pool was created without one"
    )


class Settlement(BaseModel):
    tx_signature: str
    explorer_url: Optional[str]
    settled_at: Optional[str]
    settled_usd: Optional[float]
    record_tx_hash: Optional[str]
    record_on_chain: bool
    record_explorer_url: Optional[str]


class PoolOut(BaseModel):
    id: str
    sponsor_name: str
    sponsor_wallet: str
    ngo_wallet: Optional[str]
    scope: str = Field(description='"region" or "round"')
    round_id: Optional[str]
    round_title: Optional[str]
    region_id: Optional[str]
    region_name: Optional[str]
    ratio: float
    ratio_label: str
    cap_usd: float
    match_count: int
    matched_usd: float = Field(description="Total pledged by matches so far (paid and not yet paid)")
    paid_usd: float
    pledged_usd: float = Field(description="Matched but not settled yet")
    donated_usd: float = Field(description="Donations these matches were made on")
    remaining_usd: float
    progress: Optional[float]
    starts_at: str
    ends_at: str
    closed_at: Optional[str]
    seconds_left: Optional[int]
    status: str = Field(description="open, closed or settled")
    phase: str = Field(description="upcoming, active, cap_reached, ended, closed or settled")
    note: Optional[str]
    created_at: str
    settlement: Optional[Settlement]


class MatchOut(BaseModel):
    pool_id: str
    donation_signature: str
    donation_explorer_url: Optional[str]
    contribution_id: Optional[str]
    round_id: str
    donation_usd: float
    matched_usd: float
    matched_at: str
    status: str = Field(description="pledged or paid")
    paid_at: Optional[str]
    record_tx_hash: Optional[str]
    record_type: str = Field(description="memo (on devnet) or mock (not on chain)")
    on_chain: bool
    record_explorer_url: Optional[str]


class PoolDetail(PoolOut):
    matches: list[MatchOut]
    rule: str


class QuotePool(BaseModel):
    pool_id: str
    sponsor_name: str
    ratio: float
    ratio_label: str
    matched_usd: float
    remaining_usd: float
    ends_at: str


class QuoteOut(BaseModel):
    round_id: str
    amount_usd: float
    matched_usd: float
    total_usd: float
    pools: list[QuotePool]
    note: str


class SyncOut(BaseModel):
    pool_id: str
    new_matches: int
    pool: PoolOut


# ────────────────────────────────────────────────────────────── helpers ──
def _pool_or_404(db: Session, pool_id: str):
    pool = svc.load_pool(db, pool_id)
    if pool is None:
        raise HTTPException(status_code=404, detail="Matching pool not found")
    return pool


def _detail(db: Session, pool_id: str) -> PoolDetail:
    pool = _pool_or_404(db, pool_id)
    return PoolDetail(**svc.pool_payload(db, pool), matches=svc.pool_matches(db, pool_id), rule=svc.NOTE)


# ──────────────────────────────────────────────────────────── endpoints ──
@router.get("/pools", response_model=list[PoolOut], summary="All matching pools with live progress")
def list_pools(
    region_id: Optional[str] = Query(default=None, description="Pools for this region or any of its rounds"),
    round_id: Optional[str] = Query(default=None, description="Pools that apply to this round (its own or its region's)"),
    db: Session = Depends(get_db),
) -> list[PoolOut]:
    now = svc.now_utc()
    return [PoolOut(**svc.pool_payload(db, p, now=now)) for p in svc.all_pools(db, region_id=region_id, round_id=round_id)]


@router.get(
    "/quote",
    response_model=QuoteOut,
    summary="What active pools would add to a Solana Pay donation made now (an estimate)",
    responses={404: {"description": "Unknown round"}},
)
def get_quote(
    round_id: str = Query(..., max_length=64),
    amount_usd: float = Query(..., gt=0, le=svc.MAX_CAP_USD),
    db: Session = Depends(get_db),
) -> QuoteOut:
    if db.execute(text("SELECT 1 FROM funding_rounds WHERE id = :r"), {"r": round_id}).fetchone() is None:
        raise HTTPException(status_code=404, detail="Funding round not found")
    amount = float(svc.cents(amount_usd))
    lines = svc.quote(db, round_id, amount)
    matched = float(svc.cents(sum(line.matched_usd for line in lines)))
    return QuoteOut(
        round_id=round_id,
        amount_usd=amount,
        matched_usd=matched,
        total_usd=float(svc.cents(amount + matched)),
        pools=[QuotePool(**line.__dict__) for line in lines],
        note=svc.NOTE,
    )


@router.get("/pools/{pool_id}", response_model=PoolDetail, responses={404: {"description": "Unknown pool"}})
def get_pool(pool_id: str, db: Session = Depends(get_db)) -> PoolDetail:
    return _detail(db, pool_id)


@router.post(
    "/pools",
    response_model=PoolDetail,
    status_code=201,
    summary="Create a matching pool (admin)",
    dependencies=[Depends(require_admin)],
    responses={403: {"description": "Missing or wrong X-Admin-Token"}, 404: {"description": "Unknown region or round"},
               422: {"description": "Bad scope, wallet, ratio, cap or times"}},
)
def create_pool(payload: PoolCreate, db: Session = Depends(get_db)) -> PoolDetail:
    region_id = (payload.region_id or "").strip() or None
    round_id = (payload.round_id or "").strip() or None
    if bool(region_id) == bool(round_id):
        raise HTTPException(status_code=422, detail="Give exactly one of region_id or round_id")
    if region_id and db.execute(text("SELECT 1 FROM regions WHERE id = :id"), {"id": region_id}).fetchone() is None:
        raise HTTPException(status_code=404, detail="Region not found")
    if round_id and db.execute(text("SELECT 1 FROM funding_rounds WHERE id = :id"), {"id": round_id}).fetchone() is None:
        raise HTTPException(status_code=404, detail="Funding round not found")
    sponsor_wallet = payload.sponsor_wallet.strip()
    if not svc.valid_pubkey(sponsor_wallet):
        raise HTTPException(status_code=422, detail="sponsor_wallet is not a valid Solana public key")
    ngo_wallet = (payload.ngo_wallet or "").strip() or None
    if ngo_wallet and not svc.valid_pubkey(ngo_wallet):
        raise HTTPException(status_code=422, detail="ngo_wallet is not a valid Solana public key")
    if ngo_wallet and ngo_wallet == sponsor_wallet:
        raise HTTPException(status_code=422, detail="ngo_wallet must differ from sponsor_wallet")
    now = svc.now_utc()
    starts = svc.parse_utc(payload.starts_at) if payload.starts_at else now
    ends = svc.parse_utc(payload.ends_at)
    if starts is None:
        raise HTTPException(status_code=422, detail="starts_at is not an ISO 8601 time")
    if ends is None:
        raise HTTPException(status_code=422, detail="ends_at is not an ISO 8601 time")
    if ends <= starts:
        raise HTTPException(status_code=422, detail="ends_at must be after starts_at")
    if ends <= now:
        raise HTTPException(status_code=422, detail="ends_at must be in the future")

    pool_id = f"pool_{uuid.uuid4().hex[:12]}"
    db.execute(
        text(
            """
            INSERT INTO matching_pools (
                id, sponsor_name, sponsor_wallet, ngo_wallet, region_id, round_id, ratio, cap_usd,
                starts_at, ends_at, status, created_at, note
            ) VALUES (
                :id, :sponsor_name, :sponsor_wallet, :ngo_wallet, :region_id, :round_id, :ratio, :cap_usd,
                :starts_at, :ends_at, :status, :created_at, :note
            )
            """
        ),
        {
            "id": pool_id,
            "sponsor_name": payload.sponsor_name,
            "sponsor_wallet": sponsor_wallet,
            "ngo_wallet": ngo_wallet,
            "region_id": region_id,
            "round_id": round_id,
            "ratio": payload.ratio,
            "cap_usd": float(svc.cents(payload.cap_usd)),
            "starts_at": svc.iso(starts),
            "ends_at": svc.iso(ends),
            "status": svc.STATUS_OPEN,
            "created_at": now.isoformat(),  # full precision keeps creation order
            "note": (payload.note or "").strip() or None,
        },
    )
    db.commit()
    # A pool that started in the past also matches donations already paid in its window.
    svc.reconcile_pool(db, pool_id)
    logger.info("Matching pool %s created by admin (%s, cap $%.2f)", pool_id, svc.ratio_label(payload.ratio), payload.cap_usd)
    return _detail(db, pool_id)


@router.post(
    "/pools/{pool_id}/close",
    response_model=PoolDetail,
    summary="Close a pool now (admin). Matches already made stay pledged.",
    dependencies=[Depends(require_admin)],
    responses=ADMIN_RESPONSES,
)
def close_pool(pool_id: str, db: Session = Depends(get_db)) -> PoolDetail:
    pool = _pool_or_404(db, pool_id)
    if pool.status == svc.STATUS_OPEN:
        svc.reconcile_pool(db, pool_id)  # donations paid before now still count
        db.execute(
            text("UPDATE matching_pools SET status = :closed, closed_at = :now WHERE id = :id AND status = :open"),
            {"closed": svc.STATUS_CLOSED, "open": svc.STATUS_OPEN, "now": svc.iso(svc.now_utc()), "id": pool_id},
        )
        db.commit()
    return _detail(db, pool_id)


@router.post(
    "/pools/{pool_id}/sync",
    response_model=SyncOut,
    summary="Match paid donations in scope that the pool has not matched yet (admin)",
    dependencies=[Depends(require_admin)],
    responses=ADMIN_RESPONSES,
)
def sync_pool(pool_id: str, db: Session = Depends(get_db)) -> SyncOut:
    _pool_or_404(db, pool_id)
    made = svc.reconcile_pool(db, pool_id)
    return SyncOut(pool_id=pool_id, new_matches=made, pool=PoolOut(**svc.pool_payload(db, svc.load_pool(db, pool_id))))


@router.post(
    "/pools/{pool_id}/settle",
    response_model=PoolDetail,
    summary="Record the sponsor's devnet USDC transfer to the NGO; checked on devnet before matches are marked paid (admin)",
    dependencies=[Depends(require_admin)],
    responses={
        **ADMIN_RESPONSES,
        409: {"description": "Pool still collecting, already settled, nothing owed, signature already used, or not devnet"},
        422: {"description": "The transaction does not pay what the pool owes (reason in detail)"},
        502: {"description": "Solana RPC unavailable"},
    },
)
def settle_pool(pool_id: str, payload: SettleRequest, db: Session = Depends(get_db)) -> PoolDetail:
    pool = _pool_or_404(db, pool_id)
    if pool.status == svc.STATUS_SETTLED:
        raise HTTPException(status_code=409, detail="Pool is already settled")
    phase = svc.pool_phase(
        status=pool.status, starts_at=pool.starts_at, ends_at=pool.ends_at, closed_at=pool.closed_at,
        matched_usd=svc.matched_total(db, pool_id), cap_usd=pool.cap_usd,
    )
    if phase not in svc.SETTLEABLE_PHASES:
        raise HTTPException(status_code=409, detail=f"Pool is {phase}; close it (or wait for its end or cap) before settling")
    if phase == svc.PHASE_ENDED:
        svc.reconcile_pool(db, pool_id)
    owed_row = db.execute(
        text(
            "SELECT COUNT(*) AS n, COALESCE(SUM(matched_usd), 0) AS owed FROM matching_matches "
            "WHERE pool_id = :p AND status = :pledged"
        ),
        {"p": pool_id, "pledged": svc.MATCH_PLEDGED},
    ).fetchone()
    owed = float(svc.cents(owed_row.owed))
    if owed <= 0:
        raise HTTPException(status_code=409, detail="Nothing to settle: the pool has no unpaid matches")
    ngo_wallet = (payload.ngo_wallet or "").strip() or pool.ngo_wallet
    if not ngo_wallet:
        raise HTTPException(status_code=422, detail="ngo_wallet is required: the pool was created without one")
    if not svc.valid_pubkey(ngo_wallet):
        raise HTTPException(status_code=422, detail="ngo_wallet is not a valid Solana public key")
    if pool.ngo_wallet and ngo_wallet != pool.ngo_wallet:
        raise HTTPException(status_code=422, detail="ngo_wallet differs from the wallet set on the pool")
    signature = payload.signature.strip()
    if db.execute(text("SELECT 1 FROM matching_pools WHERE settlement_tx = :s"), {"s": signature}).fetchone():
        raise HTTPException(status_code=409, detail="That transaction already settled a pool")
    # A donation already in the ledger (e.g. the sponsor's own Solana Pay gift to the NGO) is not a settlement:
    # counting it again would report the same USDC as both a donation and a paid match.
    if db.execute(
        text(
            "SELECT 1 FROM solana_pay_donations WHERE tx_signature = :s "
            "UNION SELECT 1 FROM solana_transactions WHERE tx_hash = :s"
        ),
        {"s": signature},
    ).fetchone():
        raise HTTPException(status_code=409, detail="That transaction is a recorded donation, not a settlement")
    if not rpc_is_devnet_or_local(settings.solana_rpc_url):
        raise HTTPException(status_code=409, detail="Settlements are checked on devnet only; SOLANA_RPC_URL is not devnet")
    mint = (settings.solana_usdc_mint or "").strip()
    if not svc.valid_pubkey(mint):
        raise HTTPException(status_code=409, detail="SOLANA_USDC_MINT is not a valid public key")

    try:
        tx = svc.fetch_transaction(signature)
    except Exception as exc:
        logger.warning("Settlement check for %s failed: %s", pool_id, exc)
        raise HTTPException(status_code=502, detail="Solana RPC unavailable, try again shortly") from exc
    try:
        received = svc.validate_settlement(
            tx,
            signature=signature,
            sponsor_wallet=pool.sponsor_wallet,
            ngo_wallet=ngo_wallet,
            mint=mint,
            min_base_units=svc.usd_to_base_units(owed),
        )
    except svc.SettlementInvalid as exc:
        raise HTTPException(status_code=422, detail=f"Settlement not accepted ({exc.reason}): {exc.detail}") from None

    settled_usd = round(received / 10 ** svc.USDC_DECIMALS, 6)
    now_iso = svc.iso(svc.now_utc())
    try:
        claimed = db.execute(
            text(
                """
                UPDATE matching_pools
                SET status = :settled, settlement_tx = :sig, settled_at = :now, settled_usd = :usd,
                    ngo_wallet = :ngo, closed_at = COALESCE(closed_at, :now)
                WHERE id = :id AND status != :settled
                """
            ),
            {"settled": svc.STATUS_SETTLED, "sig": signature, "now": now_iso, "usd": settled_usd, "ngo": ngo_wallet, "id": pool_id},
        ).rowcount
    except IntegrityError:
        db.rollback()
        raise HTTPException(status_code=409, detail="That transaction already settled a pool") from None
    if claimed != 1:
        db.rollback()
        raise HTTPException(status_code=409, detail="Pool is already settled")
    db.execute(
        text("UPDATE matching_matches SET status = :paid, paid_at = :now WHERE pool_id = :p AND status = :pledged"),
        {"paid": svc.MATCH_PAID, "now": now_iso, "p": pool_id, "pledged": svc.MATCH_PLEDGED},
    )
    db.commit()

    memo = svc.build_settlement_memo(pool_id=pool_id, settlement_tx=signature, settled_usd=settled_usd, matches=owed_row.n)
    record_tx, record_status, _ = svc.write_memo(memo)
    db.execute(
        text("UPDATE matching_pools SET settlement_record_tx = :h, settlement_record_status = :s WHERE id = :id"),
        {"h": record_tx, "s": record_status, "id": pool_id},
    )
    db.commit()
    logger.info("Matching pool %s settled by %s ($%.2f)", pool_id, signature, settled_usd)
    return _detail(db, pool_id)
