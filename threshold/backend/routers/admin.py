from __future__ import annotations

import logging

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Response
from pydantic import BaseModel
from sqlalchemy import text
from sqlalchemy.orm import Session

from config import settings
from database import compute_data_mode, engine, get_db, get_last_data_refresh
from security import require_admin

logger = logging.getLogger(__name__)
router = APIRouter()
admin_only = [Depends(require_admin)]


_score_update_running = False


def _rescore_and_alert() -> dict:
    """Rescore every region, then run the threshold-alert evaluator (as ingestion does).

    The evaluator never raises; its summary is returned under "alerts"."""
    from ingest.runner import evaluate_alerts_safely
    from score_pipeline import run_score_update

    result = run_score_update(engine)
    alerts = evaluate_alerts_safely(engine)
    return {**result, "alerts": alerts} if isinstance(result, dict) else {"score_update": result, "alerts": alerts}


class RefreshResponse(BaseModel):
    status: str
    message: str
    result: dict | None = None


def _source_status(row: dict) -> str:
    from datetime import datetime, timezone

    if not row.get("last_success"):
        return "error" if row.get("last_error") else "never_run"
    try:
        ts = datetime.fromisoformat(str(row["last_success"]).replace("Z", "+00:00"))
        if ts.tzinfo is None:
            ts = ts.replace(tzinfo=timezone.utc)
        age_h = (datetime.now(timezone.utc) - ts).total_seconds() / 3600
    except ValueError:
        age_h = None
    if row["source"].startswith("snapshot:"):
        return "snapshot"
    if age_h is not None and age_h > settings.ingest_stale_hours:
        return "stale"
    return "partial" if row.get("last_error") else "live"


@router.get("/data-sources", summary="Real data sources: last success, last error and rows per source")
def get_data_sources(db: Session = Depends(get_db)):
    """One entry per ingestion source (backend/ingest), from the data_sources
    table. Sources never run yet are listed with status "never_run"."""
    from ingest.runner import SOURCE_INFO, SOURCES, is_running

    stored = {row._mapping["source"]: dict(row._mapping) for row in db.execute(text("SELECT * FROM data_sources")).fetchall()}
    keys = list(SOURCES) + sorted(k for k in stored if k not in SOURCES)
    sources = []
    for key in keys:
        base = key.split(":", 1)[-1]
        info = SOURCE_INFO.get(base, {})
        row = stored.get(key, {"source": key})
        sources.append({
            "source": key,
            "name": info.get("name", key) + (" (snapshot)" if key.startswith("snapshot:") else ""),
            "provider": info.get("provider"),
            "metrics": info.get("metrics"),
            "url": row.get("url") or info.get("url"),
            "storage": engine.dialect.name,
            "rows": row.get("rows"),
            "status": _source_status(row),
            "last_attempt": row.get("last_attempt"),
            "last_success": row.get("last_success"),
            "last_error": row.get("last_error"),
        })
    return {
        "sources": sources,
        "database": engine.dialect.name,
        "data_mode": compute_data_mode(db),
        "last_data_refresh": get_last_data_refresh(db),
        "ingest_running": is_running(),
        "snowflake_database": settings.snowflake_database if engine.dialect.name == "snowflake" else None,
    }


def _run_ingest_sync(backtest: bool = False) -> dict:
    from ingest.runner import IngestBusy, run_ingestion

    try:
        return run_ingestion(engine, backtest=backtest or None)
    except IngestBusy as exc:
        raise HTTPException(status_code=409, detail="Ingestion already running") from exc


def _run_ingest_background(backtest: bool = False) -> None:
    from ingest.runner import IngestBusy, run_ingestion

    try:
        run_ingestion(engine, backtest=backtest or None)
    except IngestBusy:
        logger.info("Ingestion already running; background request skipped")
    except Exception as exc:
        logger.error("Background ingestion failed: %s", exc)


@router.post(
    "/ingest",
    response_model=RefreshResponse,
    tags=["admin"],
    dependencies=admin_only,
    responses={409: {"description": "Ingestion already running"}},
)
def trigger_ingest(background_tasks: BackgroundTasks, sync: bool = False, backtest: bool = False) -> RefreshResponse:
    """Fetch every real source (CRW, Open-Meteo, GML CO2, GDELT, ProPublica),
    store it and rescore. Runs in the background unless ?sync=true.

    ?backtest=true also stores each CRW station's full daily history (back to
    1985) in region_history for /api/v1/backtest (as INGEST_BACKTEST_HISTORY=1 does)."""
    from ingest.runner import is_running

    if sync:
        result = _run_ingest_sync(backtest)
        return RefreshResponse(status=result.get("status", "ok"), message="Ingestion finished.", result=result)
    if is_running():
        raise HTTPException(status_code=409, detail="Ingestion already running")
    if backtest:
        background_tasks.add_task(_run_ingest_background, True)
    else:
        background_tasks.add_task(_run_ingest_background)
    return RefreshResponse(status="accepted", message="Ingestion started in the background. See /admin/data-sources.")


@router.get(
    "/whoami",
    dependencies=admin_only,
    summary="Check an admin token (requires X-Admin-Token)",
    responses={403: {"description": "Admin endpoints disabled, or token missing or wrong"}},
)
def admin_whoami(response: Response) -> dict:
    """Answers {"ok": true} when X-Admin-Token is valid, so the /admin page can
    check a token before keeping it. It uses the same guard as every admin write,
    so a 403 says nothing more than those endpoints already do."""
    response.headers["Cache-Control"] = "no-store"
    return {"ok": True}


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
def trigger_data_refresh(background_tasks: BackgroundTasks) -> RefreshResponse:
    """Alias of POST /admin/ingest (background)."""
    return trigger_ingest(background_tasks, sync=False)


@router.post("/refresh-data/sync", response_model=RefreshResponse, tags=["admin"], dependencies=admin_only)
def trigger_data_refresh_sync(background_tasks: BackgroundTasks) -> RefreshResponse:
    """Alias of POST /admin/ingest?sync=true."""
    return trigger_ingest(background_tasks, sync=True)


@router.post("/score-update", response_model=RefreshResponse, tags=["admin"], dependencies=admin_only)
def trigger_score_update(background_tasks: BackgroundTasks) -> RefreshResponse:
    """
    Recompute threshold_proximity_score for all region_features rows from the
    stored measurements (IPCC/NOAA/EPA thresholds, missing inputs skipped),
    then evaluate threshold-crossing alerts. Runs in the background.
    """
    global _score_update_running
    if _score_update_running:
        raise HTTPException(status_code=409, detail="Score update already running")

    def _run():
        global _score_update_running
        try:
            _rescore_and_alert()
        except Exception as exc:
            logger.error("Score update failed: %s", exc)
        finally:
            _score_update_running = False

    _score_update_running = True
    background_tasks.add_task(_run)
    return RefreshResponse(
        status="accepted",
        message="Score update started in background. Uses IPCC/NOAA/EPA thresholds over the measured inputs.",
    )


@router.post("/score-update/sync", response_model=RefreshResponse, tags=["admin"], dependencies=admin_only)
def trigger_score_update_sync() -> RefreshResponse:
    """
    Synchronous version: waits for the rescore and the alert evaluation and
    returns both (alert summary under result["alerts"]).
    """
    global _score_update_running
    if _score_update_running:
        raise HTTPException(status_code=409, detail="Score update already running")

    _score_update_running = True
    try:
        result = _rescore_and_alert()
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


def _charity_wallets(signer_pubkey, db: Session | None = None, region_id: str | None = None) -> tuple[list, str]:
    """CHARITY_WALLETS plus verified NGO wallets working in the round's region
    (valid, de-duplicated, max 8), else the signer as a demo wallet.

    Source: "env", "env+ngo", "ngo" or "signer_demo"."""
    from services import threshold_program as tp

    wallets: list = []
    for raw in settings.charity_wallets.split(","):
        key = tp.parse_pubkey(raw)
        if raw.strip() and key is None:
            logger.warning("Ignoring invalid CHARITY_WALLETS entry")
        if key is not None and key not in wallets and key != tp.SYSTEM_PROGRAM_ID:
            wallets.append(key)
    from_env = bool(wallets)
    from_ngo = False
    if db is not None:
        from services.ngos import verified_wallets

        for raw in verified_wallets(db, region_id):
            key = tp.parse_pubkey(raw)
            if key is not None and key not in wallets and key != tp.SYSTEM_PROGRAM_ID:
                wallets.append(key)
                from_ngo = True
    if wallets:
        source = "env+ngo" if from_env and from_ngo else ("env" if from_env else "ngo")
        return wallets[: tp.MAX_CHARITIES], source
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

    wallets, wallet_source = _charity_wallets(solana_service.keypair.pubkey(), db, row.region_id)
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
