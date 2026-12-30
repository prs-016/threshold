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
        }
    pubkey = solana_service.pubkey
    return {
        "ready": True,
        "sdk_available": True,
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
