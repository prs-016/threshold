from __future__ import annotations

import logging

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy import inspect, text
from sqlalchemy.orm import Session

from config import settings
from database import engine, get_app_meta, get_db
from score_pipeline import gdelt_available
from security import require_admin

logger = logging.getLogger(__name__)
router = APIRouter()
admin_only = [Depends(require_admin)]


def _has_table(name: str) -> bool:
    try:
        insp = inspect(engine)
        return bool(insp.has_table(name.lower()) or insp.has_table(name))
    except Exception:
        return False

_score_update_running = False


class RefreshResponse(BaseModel):
    status: str
    message: str
    result: dict | None = None


@router.get("/data-sources", summary="Live data source statistics")
def get_data_sources(db: Session = Depends(get_db)):
    """
    Returns row counts and status for every data source feeding THRESHOLD —
    CalCOFI (Scripps), GDELT (Snowflake), and Gemini. Displayed in the
    war-room HUD so judges can see the live data pipeline at a glance.
    """
    sources = []

    data_mode = get_app_meta(db, "data_mode")

    # ── CalCOFI (Scripps IOC) — only present in the Snowflake deployment ───
    if _has_table("CALCOFI_TSUNAMI_FEATURES"):
        count = db.execute(text("SELECT COUNT(*) FROM CALCOFI_TSUNAMI_FEATURES")).scalar()
        sources.append({
            "name": "CalCOFI Ocean Biometrics",
            "provider": "Scripps Institution of Oceanography",
            "storage": "Snowflake",
            "rows": int(count or 0),
            "status": "live",
            "metrics": "Temp · O₂ · Salinity · Chlorophyll · Nitrate",
        })
    else:
        count = db.execute(text("SELECT COUNT(*) FROM region_features")).scalar()
        is_demo = data_mode == "demo_seed"
        sources.append({
            "name": "Ocean stress features",
            "provider": "Synthetic demo seed (deterministic)" if is_demo else "Local database",
            "storage": engine.dialect.name,
            "rows": int(count or 0),
            "status": "demo" if is_demo else "local",
            "metrics": "SST · O₂ · Chlorophyll · DHW · CO₂",
        })

    # ── GDELT (Snowflake) ──────────────────────────────────────────────────
    if gdelt_available(engine):
        count = db.execute(text("SELECT COUNT(*) FROM GDELT")).scalar()
        sources.append({
            "name": "GDELT Global Events",
            "provider": "GDELT Project",
            "storage": "Snowflake",
            "rows": int(count or 0),
            "status": "live",
            "metrics": "Conflict index · Goldstein scale · Media volume",
        })
    else:
        sources.append({
            "name": "GDELT Global Events",
            "provider": "GDELT Project",
            "storage": None,
            "rows": None,
            "status": "not_connected",
            "metrics": "Conflict index (neutral 0.33 used when not connected)",
        })

    # ── Gemini API ─────────────────────────────────────────────────────────
    sources.append({
        "name": f"Gemini ({settings.gemini_model})",
        "provider": "Google AI",
        "storage": "API",
        "rows": None,
        "status": "grounded" if settings.gemini_api_key else "not_configured",
        "metrics": "Grounded news search · Charity discovery",
    })

    return {
        "sources": sources,
        "database": engine.dialect.name,
        "data_mode": data_mode,
        "snowflake_database": settings.snowflake_database if engine.dialect.name == "snowflake" else None,
    }


@router.get("/solana-status", summary="Server Solana keypair status and balance")
def get_solana_status():
    """Returns the server keypair pubkey and devnet balance — use this to fund the keypair for live on-chain txs."""
    from services.solana_service import solana_service

    if not solana_service.is_ready:
        return {
            "ready": False,
            "sdk_available": solana_service.sdk_available,
            "signer_source": solana_service.signer_source,
            "pubkey": None,
            "balance_sol": None,
            "fund_command": None,
            "ledger_mode": solana_service.ledger_mode,
            "program_id": str(solana_service.program_id) if solana_service.program_id else None,
        }
    pubkey = solana_service.pubkey
    return {
        "ready": True,
        "sdk_available": True,
        "ledger_mode": solana_service.ledger_mode,
        "program_id": str(solana_service.program_id) if solana_service.program_id else None,
        "signer_source": solana_service.signer_source,
        "pubkey": pubkey,
        "balance_sol": solana_service.balance_sol(),
        "fund_command": f"solana airdrop 1 {pubkey} --url devnet",
    }


@router.post("/refresh-data", response_model=RefreshResponse, tags=["admin"], dependencies=admin_only)
def trigger_data_refresh() -> RefreshResponse:
    return RefreshResponse(
        status="disabled",
        message="The live ingestion pipeline is not part of this deployment. Use /admin/score-update to rescore.",
    )


@router.post("/refresh-data/sync", response_model=RefreshResponse, tags=["admin"], dependencies=admin_only)
def trigger_data_refresh_sync() -> RefreshResponse:
    return RefreshResponse(
        status="disabled",
        message="The live ingestion pipeline is not part of this deployment. Use /admin/score-update to rescore.",
    )


@router.post("/score-update", response_model=RefreshResponse, tags=["admin"], dependencies=admin_only)
def trigger_score_update(background_tasks: BackgroundTasks) -> RefreshResponse:
    """
    Recompute threshold_proximity_score for all REGION_FEATURES rows using
    IPCC/NOAA/EPA scientific thresholds + GDELT conflict signal from Snowflake.
    Runs in the background.
    """
    global _score_update_running
    if _score_update_running:
        raise HTTPException(status_code=409, detail="Score update already running")

    def _run():
        global _score_update_running
        try:
            from score_pipeline import run_score_update
            run_score_update(engine)
        except Exception as exc:
            logger.error("Score update failed: %s", exc)
        finally:
            _score_update_running = False

    _score_update_running = True
    background_tasks.add_task(_run)
    return RefreshResponse(
        status="accepted",
        message="Score update started in background. Uses IPCC/NOAA/EPA thresholds; GDELT conflict signal when the table exists.",
    )


@router.post("/score-update/sync", response_model=RefreshResponse, tags=["admin"], dependencies=admin_only)
def trigger_score_update_sync() -> RefreshResponse:
    """
    Synchronous version — waits for completion and returns the result.
    """
    global _score_update_running
    if _score_update_running:
        raise HTTPException(status_code=409, detail="Score update already running")

    _score_update_running = True
    try:
        from score_pipeline import run_score_update
        result = run_score_update(engine)
        return RefreshResponse(
            status="ok",
            message="Score update complete.",
            result=result,
        )
    except Exception as exc:
        logger.error("Score update failed: %s", exc)
        raise HTTPException(status_code=500, detail="Score update failed; see server logs") from exc
    finally:
        _score_update_running = False


# ── on-chain rounds ──────────────────────────────────────────────────────────
INIT_DEADLINE_MARGIN_SECS = 3600  # stay clear of the program's 366-day limit


def _charity_wallets(signer_pubkey) -> tuple[list, str]:
    """CHARITY_WALLETS (valid, de-duplicated, max 8), else the signer as a demo wallet."""
    from services import threshold_program as tp

    wallets: list = []
    for raw in settings.charity_wallets.split(","):
        key = tp.parse_pubkey(raw)
        if raw.strip() and key is None:
            logger.warning("Ignoring invalid CHARITY_WALLETS entry")
        if key is not None and key not in wallets and key != tp.SYSTEM_PROGRAM_ID:
            wallets.append(key)
    if wallets:
        return wallets[: tp.MAX_CHARITIES], "env"
    return [signer_pubkey], "signer_demo"


@router.post(
    "/chain/init-round/{round_id}",
    summary="Open a DB funding round on the THRESHOLD Solana program (requires X-Admin-Token)",
    dependencies=admin_only,
    responses={
        404: {"description": "Funding round not found"},
        409: {"description": "Program not configured, round not active, or deadline passed"},
        502: {"description": "Solana RPC or transaction failed"},
    },
)
def init_round_on_chain(round_id: str, db: Session = Depends(get_db)) -> dict:
    """Runs initialize_round (tranches 40/30/30, target in US cents, deadline
    clamped to at most 366 days ahead). Contributions and disbursements for this
    round then go through the program instead of SPL memos. Idempotent."""
    from datetime import datetime, timezone

    from routers.funding import round_deadline_utc
    from services.solana_service import ChainNotConfigured, solana_service

    row = db.execute(
        text("SELECT id, region_id, target_amount, status, deadline FROM funding_rounds WHERE id = :round_id"),
        {"round_id": round_id},
    ).fetchone()
    if row is None:
        raise HTTPException(status_code=404, detail="Funding round not found")
    if not solana_service.program_enabled:
        raise HTTPException(
            status_code=409,
            detail="The Solana program is not configured: set SOLANA_PROGRAM_ID, a devnet SOLANA_RPC_URL and SOLANA_KEYPAIR.",
        )
    if row.status != "active":
        raise HTTPException(status_code=409, detail=f"Funding round is {row.status}; only active rounds can be opened on chain")

    now = int(datetime.now(timezone.utc).timestamp())
    deadline_dt = round_deadline_utc(row.deadline)
    if deadline_dt is None:
        raise HTTPException(status_code=409, detail="Funding round has no valid deadline")
    deadline = int(deadline_dt.timestamp())
    if deadline <= now:
        raise HTTPException(status_code=409, detail="Funding round deadline has passed")
    from services import threshold_program as tp

    max_deadline = now + tp.MAX_ROUND_DURATION_SECS - INIT_DEADLINE_MARGIN_SECS
    clamped = deadline > max_deadline
    deadline = min(deadline, max_deadline)

    wallets, wallet_source = _charity_wallets(solana_service.keypair.pubkey())
    try:
        result = solana_service.initialize_round(
            round_id=row.id,
            region_id=row.region_id,
            target_amount_usd=float(row.target_amount),
            deadline_unix=deadline,
            charity_wallets=wallets,
        )
    except ChainNotConfigured as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except Exception as exc:
        logger.warning("initialize_round failed for %s: %s", round_id, exc)
        raise HTTPException(status_code=502, detail="Solana transaction failed; check the signer balance and program id") from exc
    return {
        "status": "already_initialized" if result["already_initialized"] else "initialized",
        "record_type": "program",
        "charity_wallet_source": wallet_source,
        "deadline_clamped": clamped and not result["already_initialized"],
        **result,
    }
