from __future__ import annotations

import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from config import settings
from database import SessionLocal, check_db_connection, engine, get_app_meta, get_last_data_refresh, init_db
from models.region import HealthResponse
from routers import admin, charities, counterfactual, fund, funding, news, regions, risk_assessment, tour, triage, tsunamis
from services.ml_service import model_registry
from services.solana_service import solana_service

logger = logging.getLogger(__name__)


def _seed_if_empty() -> None:
    """Fill a fresh SQLite/Postgres database with the deterministic demo dataset."""
    if engine.dialect.name == "snowflake":
        return
    try:
        from seed import regions_empty, seed

        if regions_empty(engine):
            seed(engine)
    except Exception as exc:  # never block startup on seeding
        logger.error("Demo seed failed: %s", exc)


@asynccontextmanager
async def lifespan(app: FastAPI):
    init_db()
    _seed_if_empty()
    model_registry.load()
    with SessionLocal() as db:
        app.state.last_data_refresh = get_last_data_refresh(db)
    app.state.models_loaded = model_registry.loaded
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
            data_mode = get_app_meta(db, "data_mode")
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
