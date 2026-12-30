from __future__ import annotations

import logging
import threading
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from config import settings, snapshot_path
from database import SessionLocal, check_db_connection, compute_data_mode, engine, get_last_data_refresh, init_db
from models.region import HealthResponse
from public_cors import PublicSummaryCORSMiddleware
from routers import admin, charities, counterfactual, fund, funding, news, regions, risk_assessment, tour, triage, tsunamis
from routers import impact
from services.ml_service import model_registry
from services.solana_service import solana_service

logger = logging.getLogger(__name__)


def _prepare_data() -> None:
    """Reference seed, legacy demo purge and snapshot load. Never raises."""
    if engine.dialect.name == "snowflake":
        return
    try:
        from seed import purge_demo_seed, seed

        purge_demo_seed(engine)
        seed(engine)
    except Exception as exc:  # never block startup on seeding
        logger.error("Reference seed failed: %s", exc)
        return
    try:
        from sqlalchemy import text

        with engine.connect() as conn:
            empty = conn.execute(text("SELECT COUNT(*) FROM region_features")).scalar() == 0
        directory = snapshot_path()
        if empty and (directory / "manifest.json").exists():
            from ingest.snapshot import load_snapshot

            load_snapshot(engine, directory)
        elif not empty:
            from score_pipeline import run_score_update

            run_score_update(engine)  # funding gaps and coverage follow the latest rounds
    except Exception as exc:
        logger.error("Snapshot load / rescore failed: %s", exc)


def _background_ingest() -> None:
    try:
        from ingest.runner import IngestBusy, run_ingestion

        result = run_ingestion(engine)
        logger.info("Startup ingestion finished: %s", {k: v for k, v in result.items() if k != "score_update"})
    except IngestBusy:
        logger.info("Startup ingestion skipped: a run is already in progress")
    except Exception as exc:
        logger.error("Startup ingestion failed: %s", exc)


@asynccontextmanager
async def lifespan(app: FastAPI):
    init_db()
    _prepare_data()
    model_registry.load()
    with SessionLocal() as db:
        app.state.last_data_refresh = get_last_data_refresh(db)
        mode = compute_data_mode(db)
    app.state.models_loaded = model_registry.loaded
    app.state.ingest_thread = None
    if settings.ingest_on_startup and mode in ("empty", "stale") and engine.dialect.name != "snowflake":
        # Daemon thread: the API answers meanwhile and shutdown never waits on it.
        app.state.ingest_thread = threading.Thread(target=_background_ingest, name="startup-ingest", daemon=True)
        app.state.ingest_thread.start()
    solana_service.maybe_start_airdrop()  # no-op unless SOLANA_AUTO_AIRDROP=1
    yield


app = FastAPI(
    title=settings.project_name,
    version=settings.version,
    openapi_url=f"{settings.api_v1_str}/openapi.json",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origin_list,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)
# Outermost: opens CORS to any origin for the public GET paths only (embed summary, feeds, exports).
app.add_middleware(PublicSummaryCORSMiddleware)


@app.get("/", include_in_schema=False)
def root() -> dict:
    return {"service": settings.project_name, "version": settings.version, "health": "/health", "docs": "/docs"}


@app.get("/health", response_model=HealthResponse, tags=["health"])
def health_check() -> HealthResponse:
    db_ok = check_db_connection()
    last_refresh = data_mode = None
    if db_ok:
        with SessionLocal() as db:
            last_refresh = get_last_data_refresh(db)
            data_mode = compute_data_mode(db)
    return HealthResponse(
        status="ok" if db_ok else "degraded",
        db_connected=db_ok,
        models_loaded=getattr(app.state, "models_loaded", False),
        last_data_refresh=last_refresh,
        database=engine.dialect.name,
        data_mode=data_mode,
    )


@app.get(f"{settings.api_v1_str}/health", response_model=HealthResponse, tags=["health"])
def versioned_health_check() -> HealthResponse:
    return health_check()


app.include_router(regions.router, prefix=f"{settings.api_v1_str}/regions", tags=["regions"])
app.include_router(triage.router, prefix=f"{settings.api_v1_str}/triage", tags=["triage"])
app.include_router(funding.router, prefix=f"{settings.api_v1_str}/funding", tags=["funding"])
app.include_router(news.router, prefix=f"{settings.api_v1_str}/news", tags=["news"])
app.include_router(
    counterfactual.router,
    prefix=f"{settings.api_v1_str}/counterfactual",
    tags=["counterfactual"],
)
app.include_router(
    charities.router,
    prefix=f"{settings.api_v1_str}/charities",
    tags=["charities"],
)
app.include_router(fund.router, prefix=f"{settings.api_v1_str}/fund", tags=["fund"])
app.include_router(
    risk_assessment.router,
    prefix=f"{settings.api_v1_str}/risk-assessment",
    tags=["risk-assessment"],
)
app.include_router(admin.router, prefix=f"{settings.api_v1_str}/admin", tags=["admin"])
app.include_router(tsunamis.router, prefix=f"{settings.api_v1_str}/tsunamis", tags=["tsunamis"])
app.include_router(tour.router, prefix=f"{settings.api_v1_str}/tour", tags=["tour"])

from routers import solana_pay as solana_pay_router  # noqa: E402  (Solana Pay donations)

app.include_router(solana_pay_router.router, prefix=f"{settings.api_v1_str}/funding", tags=["funding"])

app.include_router(impact.router, prefix=f"{settings.api_v1_str}/impact", tags=["impact"])

from routers import alerts as alerts_router  # noqa: E402

app.include_router(alerts_router.router, prefix=f"{settings.api_v1_str}/alerts", tags=["alerts"])

from routers import receipts as receipts_router  # noqa: E402  (verifiable donation receipts)

app.include_router(receipts_router.router, prefix=f"{settings.api_v1_str}/receipts", tags=["receipts"])

from routers import voting as voting_router  # noqa: E402  (donor voting, wallet-signed)

app.include_router(voting_router.router, prefix=settings.api_v1_str, tags=["voting"])

from routers import backtest as backtest_router  # noqa: E402  (score lead times before past events)

app.include_router(backtest_router.router, prefix=f"{settings.api_v1_str}/backtest", tags=["backtest"])

from routers import open_data as open_data_router  # noqa: E402  (public feeds and exports)

app.include_router(open_data_router.feeds_router, prefix=f"{settings.api_v1_str}/feeds", tags=["open-data"])
app.include_router(open_data_router.export_router, prefix=f"{settings.api_v1_str}/export", tags=["open-data"])

from routers import attestations as attestations_router  # noqa: E402  (data fingerprints: Merkle roots, proofs)

app.include_router(attestations_router.router, prefix=f"{settings.api_v1_str}/attestations", tags=["attestations"])

from routers import briefs as briefs_router  # noqa: E402  (weekly region briefs)

app.include_router(briefs_router.router, prefix=f"{settings.api_v1_str}/briefs", tags=["briefs"])
app.include_router(briefs_router.admin_router, prefix=f"{settings.api_v1_str}/admin", tags=["admin"])

from routers import matching as matching_router  # noqa: E402  (sponsor matching pools)

app.include_router(matching_router.router, prefix=f"{settings.api_v1_str}/matching", tags=["matching"])

from routers import ngos as ngos_router  # noqa: E402  (NGO sign-up, directory, dashboard and admin review)

app.include_router(ngos_router.router, prefix=settings.api_v1_str, tags=["ngos"])

from routers import triggers as triggers_router  # noqa: E402  (parametric payouts on Solana devnet)

app.include_router(triggers_router.router, prefix=f"{settings.api_v1_str}/triggers", tags=["triggers"])
app.include_router(triggers_router.admin_router, prefix=f"{settings.api_v1_str}/admin/triggers", tags=["triggers"])

from routers import map as map_router  # noqa: E402  (everything on the globe)

app.include_router(map_router.router, prefix=f"{settings.api_v1_str}/map", tags=["map"])
