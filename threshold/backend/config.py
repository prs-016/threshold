from __future__ import annotations

from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict


BACKEND_DIR = Path(__file__).resolve().parent
REPO_ROOT = BACKEND_DIR.parent

DEFAULT_CORS_ORIGINS = (
    "http://localhost:3000",
    "http://127.0.0.1:3000",
    "http://localhost:5173",
    "http://127.0.0.1:5173",
)


class Settings(BaseSettings):
    """All runtime configuration comes from environment variables (or threshold/.env).

    Every secret defaults to an empty string so the app runs in demo mode with
    no configuration at all.
    """

    model_config = SettingsConfigDict(
        env_file=str(REPO_ROOT / ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    project_name: str = "THRESHOLD API"
    version: str = "1.1.0"
    api_v1_str: str = "/api/v1"

    # Comma-separated list, e.g. "https://threshold.vercel.app,http://localhost:5173".
    # Kept as a plain string so pydantic-settings does not try to JSON-decode it.
    cors_origins: str = ""

    database_url: str = f"sqlite:///{(BACKEND_DIR / 'threshold.db').as_posix()}"
    demo_mode: bool = True
    # Largest single contribution accepted while demo_mode is on.
    demo_max_contribution_usd: float = 10_000.0

    # Shared secret for admin and fund-management writes (X-Admin-Token header).
    # Empty means those endpoints are closed (403).
    admin_token: str = ""

    stripe_secret_key: str = ""
    stripe_publishable_key: str = ""
    stripe_webhook_secret: str = ""

    solana_rpc_url: str = "https://api.devnet.solana.com"
    solana_program_id: str = ""
    solana_usdc_mint: str = "4zMMC9srt5Ri5X14GAgXhaHii3GnPAEERYPJgZJDncDU"
    # Signer for devnet memos: a JSON array of 64 ints or a base58 secret key.
    solana_keypair: str = ""
    solana_auto_airdrop: bool = False
    # Comma-separated charity wallet pubkeys for on-chain rounds (max 8). Empty:
    # the signer's own pubkey is used as a demo wallet.
    charity_wallets: str = ""
    # Solana Pay donations (devnet USDC): the wallet that receives transfers.
    # Empty: the SOLANA_KEYPAIR signer's pubkey; neither set: Solana Pay is off.
    solana_pay_recipient: str = ""

    # Public impact page: the authority pubkey whose round PDAs are read from
    # chain. Empty: the SOLANA_KEYPAIR signer's pubkey (when it is set).
    solana_authority_pubkey: str = ""

    # Anonymous POST /funding/rounds/{id}/contribute: max requests per client IP
    # per minute (0 disables). TRUST_PROXY=1 reads the client IP from the first
    # X-Forwarded-For hop (only behind a proxy that sets it).
    contribute_rate_limit: int = 5
    trust_proxy: bool = False

    orthogonal_api_key: str = ""
    google_maps_api_key: str = ""
    gemini_api_key: str = ""
    gemini_model: str = "gemini-2.5-flash"
    elevenlabs_api_key: str = ""
    elevenlabs_voice_id: str = "pNInz6obpgDQGcFmaJgB"  # Adam — deep, authoritative

    # ── Real-data ingestion (backend/ingest) ───────────────────────────────
    # Run ingestion in a background task after startup when the data is empty or
    # stale. Off by default so a bare `uvicorn main:app` makes no network calls;
    # the production deploy sets INGEST_ON_STARTUP=true. Tests keep it false.
    ingest_on_startup: bool = False
    # Data older than this (hours) is reported as data_mode "stale".
    ingest_stale_hours: float = 48.0
    # Days of history kept per source (CRW files hold decades).
    ingest_history_days: int = 365
    # GDELT asks clients to wait about 5 s between DOC API requests.
    ingest_gdelt_delay_s: float = 5.0
    # Folder with snapshot CSVs + manifest.json (default: threshold/data/snapshot).
    snapshot_dir: str = ""
    # Optional override of the CRW virtual station files per region:
    # "great_barrier_reef:stationA|stationB,coral_triangle:stationC"
    crw_stations: str = ""
    # Backtest (services/backtest.py): also keep every CRW station's full daily
    # history (back to 1985) in the region_history table on each ingestion run.
    # Off by default to keep startup light; POST /admin/ingest?backtest=true
    # runs it once on demand.
    ingest_backtest_history: bool = False

    # ── Ocean chemistry (backend/ingest/chlorophyll.py, calcofi.py) ─────────
    # NOAA CoastWatch ERDDAP griddap: satellite chlorophyll-a. The default
    # dataset (VIIRS SNPP science-quality monthly, 4 km) needs a live check.
    erddap_base_url: str = "https://coastwatch.pfeg.noaa.gov/erddap"
    erddap_chl_dataset: str = "nesdisVHNSQchlaMonthly"
    erddap_chl_variable: str = "chlor_a"
    # Value for the dataset's altitude dimension; empty when it has none.
    erddap_chl_altitude: str = "0.0"
    # First composite fetched: the monthly climatology needs several years.
    erddap_chl_start: str = "2015-01-01"
    # Half-width (degrees) of the box averaged around each region's sea point.
    erddap_box_half_deg: float = 0.25
    # CalCOFI bottle data via ERDDAP tabledap (California Current only).
    calcofi_erddap_base_url: str = ""  # empty: same as ERDDAP_BASE_URL
    calcofi_dataset: str = "siocalcofiHydroBottle"
    calcofi_o2_var: str = "o2ml_l"
    calcofi_no3_var: str = "no3um"
    calcofi_depth_var: str = "depthm"
    calcofi_start: str = "1990-01-01"
    calcofi_depth_min_m: float = 0.0
    calcofi_depth_max_m: float = 50.0
    # Most recent cruises stored (each on its own cruise date, never forward-filled).
    calcofi_store_cruises: int = 4
    # Scoring uses a sparse reading (O2, nitrate, chlorophyll) on later days
    # only while it is at most this many days old.
    ocean_sparse_window_days: int = 120

    snowflake_account: str = ""
    snowflake_user: str = ""
    snowflake_password: str = ""
    snowflake_database: str = "THRESHOLD_DB"
    snowflake_schema: str = "PUBLIC"
    snowflake_warehouse: str = ""

    # ── Threshold alerts (routers/alerts.py, services/alerts.py) ───────────
    # Deliver alerts (webhook POSTs and alert emails). Off by default: matching
    # crossings are only logged as "would send".
    alerts_send_enabled: bool = False
    # HMAC-SHA256 key for the X-Threshold-Signature header on webhook POSTs.
    # Webhooks are never sent without it.
    alerts_webhook_secret: str = ""
    # POST /alerts/subscribe: max requests per client IP per hour (0 disables).
    alerts_subscribe_rate_limit: int = 10
    # Minimum hours between two alerts to the same subscription.
    alerts_cooldown_hours: float = 24.0
    # Public frontend URL used for the region link in alerts (empty = no link).
    alerts_app_url: str = ""
    # Public API URL used for verify/unsubscribe links (empty = the URL the
    # subscribe request came in on).
    alerts_public_api_url: str = ""
    # SMTP for email alerts. Email alerts are off unless SMTP_HOST and
    # ALERTS_FROM_EMAIL are set.
    smtp_host: str = ""
    smtp_port: int = 587
    smtp_user: str = ""
    smtp_password: str = ""
    alerts_from_email: str = ""

    # ── Donor voting (routers/voting.py, services/voting.py) ───────────────
    # 1: wallets with no verified Solana Pay donation cannot vote. 0 (default):
    # they can, with weight 0, and are counted separately in the results.
    voting_require_donation: bool = False
    # GET /votes/nonce: max requests per client IP per minute (0 disables).
    voting_nonce_rate_limit: int = 30

    # ── Public feeds and open-data export (routers/open_data.py) ───────────
    # Public frontend URL for region links in the status feeds (empty = no links).
    public_app_url: str = ""
    # Cap on the uncompressed size of GET /api/v1/export/all.zip (MB).
    export_zip_max_mb: float = 50.0

    # ── Data fingerprints (services/data_attestation.py, /api/v1/attestations) ─
    # Keep the canonical rows (needed to build proofs) of this many newest
    # ingestion runs; older runs keep only their roots. 0 keeps every run.
    attestation_keep_leaf_runs: int = 10

    # ── Weekly region briefs (routers/briefs.py, services/briefs.py) ───────
    # Written with GEMINI_API_KEY when set, else from a fixed template.
    # GDELT headlines given to the brief per region and week.
    briefs_news_limit: int = 5
    # Email the weekly brief to email subscribers who opted in. Off by default;
    # also needs ALERTS_SEND_ENABLED=1 and SMTP (see the alerts settings).
    briefs_email_enabled: bool = False

    # ── NGO portal (routers/ngos.py, services/ngos.py) ─────────────────────
    # HMAC-SHA256 key for NGO dashboard session tokens. Empty: a random key is
    # made at process start, so sessions end on restart and are not shared
    # between instances.
    ngo_session_secret: str = ""
    # Lifetime of an NGO dashboard session token (minutes).
    ngo_session_ttl_minutes: int = 30
    # GET /ngos/nonce: max requests per client IP per minute (0 disables).
    ngo_nonce_rate_limit: int = 30
    # POST /ngos/register: max requests per client IP per hour (0 disables).
    ngo_register_rate_limit: int = 5

    # ── Parametric payouts (services/oracle.py, routers/triggers.py) ───────
    # Signer for release_on_trigger: a JSON array of 64 ints or a base58 secret
    # key. Empty: crossings are only recorded as "would_release". Releases are
    # sent only when SOLANA_RPC_URL is a devnet host.
    oracle_keypair: str = ""

    # ── Map layers (routers/map.py, services/map_layers.py) ─────────────────
    # Seconds GET /api/v1/map/layers keeps its payload in memory (0 = no cache).
    map_layers_cache_seconds: int = 60

    @property
    def cors_origin_list(self) -> list[str]:
        parsed = [origin.strip().rstrip("/") for origin in self.cors_origins.split(",") if origin.strip()]
        return parsed or list(DEFAULT_CORS_ORIGINS)


settings = Settings()


def snapshot_path() -> Path:
    return Path(settings.snapshot_dir) if settings.snapshot_dir else REPO_ROOT / "data" / "snapshot"
