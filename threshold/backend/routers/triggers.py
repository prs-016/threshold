"""Parametric payout triggers (services/oracle.py).

Public:  GET /api/v1/triggers, /api/v1/triggers/rounds/{round_id}, /api/v1/triggers/checks
Admin:   PUT/DELETE /api/v1/admin/triggers/{round_id}/{trigger_index},
         POST /api/v1/admin/triggers/{round_id}/{trigger_index}/chain,
         POST /api/v1/admin/triggers/check
"""
from __future__ import annotations

import logging
from typing import Literal, Optional

from fastapi import APIRouter, Depends, HTTPException, Path, Query
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import text

from database import engine
from security import require_admin
from services import oracle

logger = logging.getLogger(__name__)
router = APIRouter()
admin_router = APIRouter(dependencies=[Depends(require_admin)])

MetricName = Literal["dhw", "score", "sst_anomaly", "bleaching_alert"]
TriggerIndex = Path(..., ge=0, le=3, description="0-3 (a round can carry up to four triggers)")


class TriggerConfig(BaseModel):
    metric: MetricName = Field(description="dhw (degree heating weeks), score (THRESHOLD 0-10), sst_anomaly (°C) or bleaching_alert (CRW level)")
    threshold: float = Field(description="Pays when the latest stored reading is at or above this value (two decimals are kept)")
    tranche_usdc: float = Field(gt=0, le=1_000_000, description="Devnet USDC paid to the NGO wallet on release")
    ngo_wallet: str = Field(description="NGO payout wallet (base58 pubkey); its USDC account is created on release if missing")
    ngo_name: Optional[str] = Field(default=None, max_length=120)
    oracle_authority: Optional[str] = Field(
        default=None, description="Pubkey allowed to release; empty means the ORACLE_KEYPAIR pubkey"
    )

    @field_validator("threshold")
    @classmethod
    def _finite(cls, value: float) -> float:
        if value != value or abs(value) > 1e12:
            raise ValueError("threshold must be a finite number")
        return value


def _pubkey_or_422(value: Optional[str], field: str) -> Optional[str]:
    if value is None or not value.strip():
        return None
    key = oracle.sol.tp.parse_pubkey(value) if oracle.sol.SOLANA_SDK_AVAILABLE else None
    if key is None or key == oracle.sol.tp.SYSTEM_PROGRAM_ID:
        raise HTTPException(status_code=422, detail=f"{field} is not a valid Solana public key")
    return str(key)


def _round_exists(round_id: str) -> bool:
    with engine.connect() as conn:
        return conn.execute(text("SELECT 1 FROM funding_rounds WHERE id = :id"), {"id": round_id}).fetchone() is not None


# ── public ──────────────────────────────────────────────────────────────────
@router.get("", summary="Every parametric payout trigger with its latest reading")
@router.get("/", include_in_schema=False)
def list_triggers() -> dict:
    return {
        "triggers": [oracle.trigger_view(engine, t) for t in oracle.get_triggers(engine)],
        "sending_enabled": oracle.rpc_is_devnet(oracle.settings.solana_rpc_url) and oracle.oracle_keypair() is not None,
        "cluster": "devnet",
    }


@router.get("/checks", summary="Trigger checks, newest first (one per trigger per ingestion run)")
def get_checks(round_id: Optional[str] = None, limit: int = Query(50, ge=1, le=oracle.CHECK_HISTORY_LIMIT)) -> dict:
    return {"checks": oracle.list_checks(engine, round_id, limit)}


@router.get(
    "/rounds/{round_id}",
    summary="A round's triggers, latest readings and check history",
    responses={404: {"description": "Funding round not found"}},
)
def get_round_triggers(round_id: str, limit: int = Query(50, ge=1, le=oracle.CHECK_HISTORY_LIMIT)) -> dict:
    if not _round_exists(round_id):
        raise HTTPException(status_code=404, detail="Funding round not found")
    return oracle.round_triggers_view(engine, round_id, limit)


# ── admin ───────────────────────────────────────────────────────────────────
@admin_router.put(
    "/{round_id}/{trigger_index}",
    summary="Set a round's payout trigger (requires X-Admin-Token)",
    responses={404: {"description": "Funding round not found"}, 409: {"description": "Trigger already on chain"}},
)
def put_trigger(body: TriggerConfig, round_id: str, trigger_index: int = TriggerIndex) -> dict:
    """Stores the trigger. It can be changed until it is sent on chain
    (POST .../chain); after that it is fixed."""
    if not _round_exists(round_id):
        raise HTTPException(status_code=404, detail="Funding round not found")
    ngo_wallet = _pubkey_or_422(body.ngo_wallet, "ngo_wallet")
    if ngo_wallet is None:
        raise HTTPException(status_code=422, detail="ngo_wallet is required")
    oracle_authority = _pubkey_or_422(body.oracle_authority, "oracle_authority") or oracle.oracle_pubkey()
    try:
        trigger = oracle.upsert_trigger(
            engine,
            round_id=round_id,
            trigger_index=trigger_index,
            metric=body.metric,
            threshold=body.threshold,
            tranche_usdc=body.tranche_usdc,
            ngo_wallet=ngo_wallet,
            ngo_name=(body.ngo_name or "").strip() or None,
            oracle_authority=oracle_authority,
        )
    except oracle.TriggerLocked as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return oracle.trigger_view(engine, trigger)


@admin_router.delete(
    "/{round_id}/{trigger_index}",
    summary="Remove a trigger that is not on chain yet (requires X-Admin-Token)",
    responses={404: {"description": "Trigger not found"}, 409: {"description": "Trigger already on chain"}},
)
def remove_trigger(round_id: str, trigger_index: int = TriggerIndex) -> dict:
    try:
        removed = oracle.delete_trigger(engine, round_id, trigger_index)
    except oracle.TriggerLocked as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    if not removed:
        raise HTTPException(status_code=404, detail="Trigger not found")
    return {"status": "deleted", "round_id": round_id, "trigger_index": trigger_index}


@admin_router.post(
    "/{round_id}/{trigger_index}/chain",
    summary="Send set_trigger to the devnet program (requires X-Admin-Token)",
    responses={
        404: {"description": "Trigger not found"},
        409: {"description": "Program not configured, or the round is not on chain"},
        502: {"description": "Solana RPC or transaction failed"},
    },
)
def send_trigger_on_chain(round_id: str, trigger_index: int = TriggerIndex) -> dict:
    """Signed by SOLANA_KEYPAIR (the round authority), devnet only. Idempotent."""
    from services.solana_service import ChainNotConfigured

    try:
        return oracle.send_set_trigger(engine, round_id, trigger_index)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail="Trigger not found") from exc
    except (ChainNotConfigured, ValueError) as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except Exception as exc:
        logger.warning("set_trigger failed for %s/%s: %s", round_id, trigger_index, exc)
        raise HTTPException(status_code=502, detail="Solana transaction failed; check the signer balance and program id") from exc


@admin_router.post("/check", summary="Run the trigger oracle now (requires X-Admin-Token)")
def run_check_now() -> dict:
    """The same check the ingestion runner does after every run."""
    return oracle.run_oracle(engine)
