from __future__ import annotations

import logging
import re
import urllib.parse
from contextlib import contextmanager
from typing import Any, Iterator, Optional

from sqlalchemy import create_engine, text
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session, sessionmaker

from config import settings

logger = logging.getLogger(__name__)


def _sqlite_engine() -> Engine:
    url = settings.database_url
    return create_engine(
        url,
        connect_args={"check_same_thread": False} if url.startswith("sqlite") else {},
        future=True,
    )


def _get_engine() -> Engine:
    """Snowflake when all of account/user/password are set, otherwise SQLite.

    No network is touched unless Snowflake credentials are configured.
    """
    if settings.snowflake_account and settings.snowflake_user and settings.snowflake_password:
        try:
            safe_user = urllib.parse.quote_plus(settings.snowflake_user)
            safe_password = urllib.parse.quote_plus(settings.snowflake_password)
            snowflake_url = (
                f"snowflake://{safe_user}:{safe_password}@{settings.snowflake_account}"
                f"/{settings.snowflake_database}/{settings.snowflake_schema}"
            )
            if settings.snowflake_warehouse:
                snowflake_url += f"?warehouse={urllib.parse.quote_plus(settings.snowflake_warehouse)}"
            eng = create_engine(snowflake_url, future=True)
            with eng.connect():
                pass
            logger.info("Connected to Snowflake database %s", settings.snowflake_database)
            return eng
        except Exception as exc:  # pragma: no cover - needs real Snowflake
            logger.warning("Snowflake connection failed, falling back to SQLite: %s", exc)

    logger.info("Using SQL database at %s", settings.database_url.split("://", 1)[0])
    return _sqlite_engine()


def is_sqlite(eng: Engine | None = None) -> bool:
    return (eng or engine).dialect.name == "sqlite"


engine = _get_engine()
SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine, future=True)


def get_db() -> Iterator[Session]:
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


@contextmanager
def session_scope() -> Iterator[Session]:
    db = SessionLocal()
    try:
        yield db
        db.commit()
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


# Columns that real sources may not cover. They must accept NULL: a missing
# measurement is stored as NULL and never filled with a made-up value.
NULLABLE_COLUMNS: dict[str, tuple[str, ...]] = {
    "regions": (
        "current_score", "days_to_threshold", "funding_gap", "population_affected",
        "primary_driver", "trend_summary",
    ),
    "funding_rounds": ("cost_multiplier",),
    "region_features": (
        "sst_anomaly", "o2_current", "chlorophyll_anomaly", "co2_regional_ppm", "nitrate_anomaly",
        "threshold_proximity_score", "dhw_current", "bleaching_alert_level", "active_situation_reports",
    ),
    "counterfactual_cases": ("prevention_cost", "recovery_cost", "cost_multiplier"),
    "news_reports": ("body_summary", "urgency_score"),
    "charity_registry": ("overall_score",),
    "media_attention": ("severity_score", "normalized_attention_score", "attention_gap"),
}

_TABLES = (
    """
    CREATE TABLE IF NOT EXISTS app_meta (
        key TEXT PRIMARY KEY,
        value TEXT NOT NULL
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS regions (
        id TEXT PRIMARY KEY,
        name TEXT NOT NULL,
        lat REAL NOT NULL,
        lon REAL NOT NULL,
        current_score REAL,
        days_to_threshold INTEGER,
        funding_gap REAL,
        primary_threat TEXT NOT NULL,
        alert_level TEXT NOT NULL,
        population_affected INTEGER,
        primary_driver TEXT,
        trend_summary TEXT
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS funding_rounds (
        id TEXT PRIMARY KEY,
        region_id TEXT NOT NULL,
        title TEXT NOT NULL,
        target_amount REAL NOT NULL,
        raised_amount REAL NOT NULL,
        status TEXT NOT NULL,
        deadline TEXT NOT NULL,
        cost_multiplier REAL,
        partner_ein TEXT,
        FOREIGN KEY(region_id) REFERENCES regions(id)
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS region_features (
        region_id TEXT NOT NULL,
        date TEXT NOT NULL,
        sst_anomaly REAL,
        o2_current REAL,
        chlorophyll_anomaly REAL,
        co2_regional_ppm REAL,
        nitrate_anomaly REAL,
        threshold_proximity_score REAL,
        scientific_event_flag INTEGER NOT NULL DEFAULT 0,
        active_situation_reports INTEGER,
        dhw_current REAL,
        bleaching_alert_level REAL,
        PRIMARY KEY (region_id, date),
        FOREIGN KEY(region_id) REFERENCES regions(id)
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS counterfactual_cases (
        case_id TEXT PRIMARY KEY,
        region_id TEXT NOT NULL,
        event_name TEXT NOT NULL,
        year_crossed INTEGER NOT NULL,
        prevention_cost REAL,
        recovery_cost REAL,
        cost_multiplier REAL,
        early_warning_date TEXT,
        threshold_crossed_date TEXT,
        data_source TEXT,
        FOREIGN KEY(region_id) REFERENCES regions(id)
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS news_reports (
        id TEXT PRIMARY KEY,
        region_id TEXT NOT NULL,
        title TEXT NOT NULL,
        source_type TEXT NOT NULL,
        source_org TEXT NOT NULL,
        date TEXT NOT NULL,
        body_summary TEXT,
        url TEXT NOT NULL,
        urgency_score REAL,
        disaster_type TEXT,
        FOREIGN KEY(region_id) REFERENCES regions(id)
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS charity_registry (
        ein TEXT PRIMARY KEY,
        region_id TEXT,
        name TEXT NOT NULL,
        overall_score REAL,
        financial_score REAL,
        accountability_score REAL,
        program_expense_ratio REAL,
        active_regions TEXT
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS media_attention (
        region_id TEXT PRIMARY KEY,
        severity_score REAL,
        normalized_attention_score REAL,
        attention_gap REAL,
        FOREIGN KEY(region_id) REFERENCES regions(id)
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS stripe_transactions (
        payment_intent_id TEXT PRIMARY KEY,
        amount_usd REAL NOT NULL,
        donor_email_hash TEXT,
        round_id TEXT NOT NULL,
        status TEXT NOT NULL,
        created_at TEXT NOT NULL
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS solana_transactions (
        tx_hash TEXT PRIMARY KEY,
        from_wallet TEXT NOT NULL,
        to_wallet TEXT NOT NULL,
        amount_usdc REAL NOT NULL,
        memo TEXT NOT NULL,
        round_id TEXT NOT NULL,
        tranche INTEGER NOT NULL,
        timestamp TEXT NOT NULL,
        status TEXT NOT NULL
    )
    """,
    # One row per ingestion source: when it last worked, its last error, rows written.
    """
    CREATE TABLE IF NOT EXISTS data_sources (
        source TEXT PRIMARY KEY,
        last_attempt TEXT,
        last_success TEXT,
        last_error TEXT,
        rows INTEGER,
        url TEXT
    )
    """,
    # NOAA GML Mauna Loa daily mean CO2 (a global background value, not regional).
    """
    CREATE TABLE IF NOT EXISTS co2_daily (
        date TEXT PRIMARY KEY,
        ppm REAL NOT NULL,
        source TEXT,
        fetched_at TEXT
    )
    """,
    # GDELT DOC 2.0 per-region daily article volume and average tone.
    """
    CREATE TABLE IF NOT EXISTS gdelt_daily (
        region_id TEXT NOT NULL,
        date TEXT NOT NULL,
        article_count REAL,
        total_articles REAL,
        volume_intensity REAL,
        avg_tone REAL,
        source TEXT,
        fetched_at TEXT,
        PRIMARY KEY (region_id, date)
    )
    """,
    # Solana Pay donation requests (devnet USDC). reference is the unique
    # pubkey the donor's wallet adds to its transfer; status pending|paid|expired.
    """
    CREATE TABLE IF NOT EXISTS solana_pay_donations (
        reference TEXT PRIMARY KEY,
        round_id TEXT NOT NULL,
        contribution_id TEXT NOT NULL,
        amount_usd REAL NOT NULL,
        amount_base_units INTEGER NOT NULL,
        recipient TEXT NOT NULL,
        mint TEXT NOT NULL,
        label TEXT,
        message TEXT,
        memo TEXT,
        status TEXT NOT NULL,
        created_at TEXT NOT NULL,
        expires_at TEXT NOT NULL,
        paid_at TEXT,
        tx_signature TEXT UNIQUE,
        payer TEXT,
        record_tx_hash TEXT,
        record_type TEXT
    )
    """,
    # Threshold alerts: who asked to be told when a region crosses their score.
    # region_id is a region id or "all". Tokens are random URL-safe strings.
    """
    CREATE TABLE IF NOT EXISTS alert_subscriptions (
        id TEXT PRIMARY KEY,
        region_id TEXT NOT NULL,
        channel TEXT NOT NULL,
        target TEXT NOT NULL,
        threshold REAL NOT NULL DEFAULT 7.0,
        created_at TEXT NOT NULL,
        active INTEGER NOT NULL DEFAULT 0,
        verify_token TEXT NOT NULL,
        verified INTEGER NOT NULL DEFAULT 0,
        last_notified_at TEXT,
        unsubscribe_token TEXT NOT NULL,
        link_base TEXT
    )
    """,
    # Last non-null region score seen by the alert evaluator.
    """
    CREATE TABLE IF NOT EXISTS alert_state (
        region_id TEXT PRIMARY KEY,
        last_score REAL,
        data_as_of TEXT,
        updated_at TEXT NOT NULL
    )
    """,
    # Donor voting: admin-created proposals (2-6 options) with open/close times.
    """
    CREATE TABLE IF NOT EXISTS proposals (
        id TEXT PRIMARY KEY,
        question TEXT NOT NULL,
        description TEXT,
        opens_at TEXT NOT NULL,
        closes_at TEXT NOT NULL,
        created_at TEXT NOT NULL
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS proposal_options (
        id TEXT PRIMARY KEY,
        proposal_id TEXT NOT NULL,
        label TEXT NOT NULL,
        position INTEGER NOT NULL,
        FOREIGN KEY(proposal_id) REFERENCES proposals(id)
    )
    """,
    # One vote per wallet per proposal; a later signed vote replaces it while open.
    # signature/message keep the wallet's ed25519 proof so anyone can re-check it.
    """
    CREATE TABLE IF NOT EXISTS votes (
        proposal_id TEXT NOT NULL,
        wallet TEXT NOT NULL,
        option_id TEXT NOT NULL,
        signature TEXT NOT NULL,
        message TEXT NOT NULL,
        nonce TEXT NOT NULL,
        created_at TEXT NOT NULL,
        updated_at TEXT NOT NULL,
        PRIMARY KEY (proposal_id, wallet),
        FOREIGN KEY(proposal_id) REFERENCES proposals(id)
    )
    """,
    # Single-use vote nonces (5 minute TTL).
    """
    CREATE TABLE IF NOT EXISTS vote_nonces (
        nonce TEXT PRIMARY KEY,
        issued_at TEXT NOT NULL,
        expires_at TEXT NOT NULL,
        used_at TEXT
    )
    """,
    # One row per alert decision: sent, failed, would_send or skipped_cooldown.
    """
    CREATE TABLE IF NOT EXISTS alert_events (
        id TEXT PRIMARY KEY,
        subscription_id TEXT NOT NULL,
        region_id TEXT NOT NULL,
        channel TEXT NOT NULL,
        score REAL,
        previous_score REAL,
        threshold REAL,
        status TEXT NOT NULL,
        detail TEXT,
        created_at TEXT NOT NULL
    )
    """,
    # Data fingerprints (services/data_attestation.py): one row per ingestion
    # run with the combined Merkle root and its devnet memo signature.
    """
    CREATE TABLE IF NOT EXISTS data_attestation_runs (
        run_id TEXT PRIMARY KEY,
        fetched_at TEXT NOT NULL,
        created_at TEXT NOT NULL,
        run_root TEXT NOT NULL,
        attestation_count INTEGER NOT NULL,
        row_count INTEGER NOT NULL,
        status TEXT NOT NULL,
        tx_signature TEXT,
        memo TEXT,
        error TEXT,
        canon_version INTEGER NOT NULL
    )
    """,
    # One Merkle root per source and region per run, with the fetch URLs.
    """
    CREATE TABLE IF NOT EXISTS data_attestations (
        id TEXT PRIMARY KEY,
        run_id TEXT NOT NULL,
        source TEXT NOT NULL,
        region_id TEXT NOT NULL,
        row_count INTEGER NOT NULL,
        root TEXT NOT NULL,
        run_leaf TEXT NOT NULL,
        fetched_at TEXT NOT NULL,
        date_from TEXT,
        date_to TEXT,
        fetch_urls TEXT,
        canon_version INTEGER NOT NULL,
        created_at TEXT NOT NULL
    )
    """,
    # The canonical rows behind each root, kept for the newest runs so proofs can be built.
    """
    CREATE TABLE IF NOT EXISTS data_attestation_leaves (
        attestation_id TEXT NOT NULL,
        idx INTEGER NOT NULL,
        date TEXT NOT NULL,
        canonical TEXT NOT NULL,
        PRIMARY KEY (attestation_id, idx)
    )
    """,
    # Matching pools: a sponsor matches Solana Pay donations to a region or a
    # round (exactly one of region_id / round_id) at a ratio, up to cap_usd,
    # between starts_at and ends_at. status open|closed|settled.
    """
    CREATE TABLE IF NOT EXISTS matching_pools (
        id TEXT PRIMARY KEY,
        sponsor_name TEXT NOT NULL,
        sponsor_wallet TEXT NOT NULL,
        ngo_wallet TEXT,
        region_id TEXT,
        round_id TEXT,
        ratio REAL NOT NULL,
        cap_usd REAL NOT NULL,
        starts_at TEXT NOT NULL,
        ends_at TEXT NOT NULL,
        status TEXT NOT NULL,
        created_at TEXT NOT NULL,
        closed_at TEXT,
        note TEXT,
        settlement_tx TEXT UNIQUE,
        settled_at TEXT,
        settled_usd REAL,
        settlement_record_tx TEXT,
        settlement_record_status TEXT
    )
    """,
    # One match pledge per pool and donation; status pledged|paid. record_* is
    # the devnet memo (or the local mock record) for the pledge.
    """
    CREATE TABLE IF NOT EXISTS matching_matches (
        pool_id TEXT NOT NULL,
        donation_reference TEXT NOT NULL,
        donation_signature TEXT NOT NULL,
        contribution_id TEXT,
        round_id TEXT NOT NULL,
        donation_usd REAL NOT NULL,
        matched_usd REAL NOT NULL,
        matched_at TEXT NOT NULL,
        status TEXT NOT NULL,
        paid_at TEXT,
        record_tx_hash TEXT,
        record_status TEXT,
        record_type TEXT,
        PRIMARY KEY (pool_id, donation_reference),
        FOREIGN KEY(pool_id) REFERENCES matching_pools(id)
    )
    """,
    # NGO portal: a charity's application and, once an admin approves it, its
    # public profile and payout wallet. Only public organisation details plus an
    # optional contact email (never shown publicly). status: pending | verified |
    # rejected | revoked. ein_check: matched | unavailable (ProPublica could not
    # be reached; an admin re-checks), or name_mismatch | not_found after such a
    # re-check. wallet_message/wallet_signature keep the
    # ed25519 proof that the applicant controls the wallet.
    """
    CREATE TABLE IF NOT EXISTS ngos (
        id TEXT PRIMARY KEY,
        legal_name TEXT NOT NULL,
        ein TEXT NOT NULL,
        website TEXT,
        regions TEXT NOT NULL,
        description TEXT,
        contact_email TEXT,
        wallet TEXT NOT NULL,
        status TEXT NOT NULL,
        ein_check TEXT NOT NULL,
        ein_check_detail TEXT,
        propublica_name TEXT,
        city TEXT,
        state TEXT,
        ntee_code TEXT,
        subsection_code INTEGER,
        propublica_checked_at TEXT,
        wallet_message TEXT NOT NULL,
        wallet_signature TEXT NOT NULL,
        status_reason TEXT,
        reviewed_at TEXT,
        created_at TEXT NOT NULL,
        updated_at TEXT NOT NULL
    )
    """,
)

# (table, column, SQL type) added to older databases. All nullable.
_ADDED_COLUMNS: tuple[tuple[str, str, str], ...] = (
    ("regions", "primary_driver", "TEXT"),
    ("regions", "trend_summary", "TEXT"),
    ("regions", "data_coverage", "REAL"),
    ("regions", "data_as_of", "TEXT"),
    ("funding_rounds", "title", "TEXT NOT NULL DEFAULT ''"),
    ("funding_rounds", "partner_ein", "TEXT"),
    ("region_features", "scientific_event_flag", "INTEGER NOT NULL DEFAULT 0"),
    ("region_features", "active_situation_reports", "INTEGER"),
    ("region_features", "dhw_current", "REAL"),
    ("region_features", "bleaching_alert_level", "REAL"),
    ("region_features", "sst_c", "REAL"),
    ("region_features", "hotspot", "REAL"),
    ("region_features", "conflict_index", "REAL"),
    ("region_features", "data_coverage", "REAL"),
    ("region_features", "source", "TEXT"),
    ("region_features", "fetched_at", "TEXT"),
    ("counterfactual_cases", "early_warning_date", "TEXT"),
    ("counterfactual_cases", "threshold_crossed_date", "TEXT"),
    ("counterfactual_cases", "data_source", "TEXT"),
    ("counterfactual_cases", "source_url", "TEXT"),
    ("news_reports", "source_type", "TEXT NOT NULL DEFAULT 'reliefweb'"),
    ("news_reports", "disaster_type", "TEXT"),
    ("news_reports", "fetched_at", "TEXT"),
    ("charity_registry", "financial_score", "REAL"),
    ("charity_registry", "accountability_score", "REAL"),
    ("charity_registry", "program_expense_ratio", "REAL"),
    ("charity_registry", "active_regions", "TEXT"),
    ("charity_registry", "verified", "INTEGER NOT NULL DEFAULT 0"),
    ("charity_registry", "verified_name", "TEXT"),
    ("charity_registry", "city", "TEXT"),
    ("charity_registry", "state", "TEXT"),
    ("charity_registry", "ruling_year", "INTEGER"),
    ("charity_registry", "latest_revenue", "REAL"),
    ("charity_registry", "latest_revenue_year", "INTEGER"),
    ("charity_registry", "subsection_code", "INTEGER"),
    ("charity_registry", "verification_error", "TEXT"),
    ("charity_registry", "source", "TEXT"),
    ("charity_registry", "fetched_at", "TEXT"),
    ("media_attention", "article_count", "REAL"),
    ("media_attention", "avg_tone", "REAL"),
    ("media_attention", "window_days", "INTEGER"),
    ("media_attention", "source", "TEXT"),
    ("media_attention", "fetched_at", "TEXT"),
    # "program" | "memo" | "mock"; NULL on rows written before this column existed.
    ("solana_transactions", "record_type", "TEXT"),
    # Raw ocean chemistry, stored on the measurement date only.
    ("region_features", "chlorophyll_mg_m3", "REAL"),
    ("region_features", "o2_ml_l", "REAL"),
    ("region_features", "nitrate_umol_l", "REAL"),
    # Data fingerprints: the attestation run the region's score inputs came from.
    ("regions", "attestation_run_id", "TEXT"),
    # Weekly region brief by email (services/briefs.py): opt-in, off by default.
    ("alert_subscriptions", "weekly_brief", "INTEGER NOT NULL DEFAULT 0"),
)


def init_db(eng: Engine | None = None) -> None:
    """Create tables, add missing columns and relax NOT NULL where real data can be missing."""
    eng = eng or engine
    with eng.begin() as conn:
        for ddl in _TABLES:
            conn.execute(text(ddl))
        for table, column, sql_type in _ADDED_COLUMNS:
            _ensure_column(conn, table, column, sql_type)
    for table, columns in NULLABLE_COLUMNS.items():
        make_columns_nullable(eng, table, columns)


def _not_null_columns(conn: Any, table: str) -> set[str]:
    return {row[1].lower() for row in conn.execute(text(f"PRAGMA table_info({table})")).fetchall() if row[3]}


def make_columns_nullable(eng: Engine, table: str, columns: tuple[str, ...]) -> bool:
    """Drop NOT NULL from ``columns`` of ``table``. Returns True when something changed.

    SQLite cannot ALTER a column constraint, so the table is rebuilt the way the
    SQLite docs describe (create new, copy rows, drop old, rename new) inside one
    transaction. The new CREATE statement is the stored one with NOT NULL removed
    from just those columns, so keys, defaults and foreign keys are kept. Other
    databases use ALTER COLUMN ... DROP NOT NULL.
    """
    wanted = {c.lower() for c in columns}
    if eng.dialect.name != "sqlite":
        changed = False
        for column in columns:
            try:
                with eng.begin() as conn:
                    conn.execute(text(f"ALTER TABLE {table} ALTER COLUMN {column} DROP NOT NULL"))
                changed = True
            except Exception as exc:  # pragma: no cover - depends on the server
                logger.debug("DROP NOT NULL skipped for %s.%s: %s", table, column, exc)
        return changed

    with eng.connect() as conn:
        to_relax = _not_null_columns(conn, table) & wanted
        if not to_relax:
            return False
        create_sql = conn.execute(
            text("SELECT sql FROM sqlite_master WHERE type = 'table' AND name = :t"), {"t": table}
        ).scalar()
    if not create_sql:
        return False

    new_sql = create_sql
    for column in to_relax:
        new_sql = re.sub(
            rf'([(,]\s*"?{re.escape(column)}"?\s+[A-Za-z]+)\s+NOT\s+NULL',
            r"\1",
            new_sql,
            flags=re.IGNORECASE,
        )
    tmp = f"{table}__rebuild"
    new_sql = re.sub(
        rf'^\s*CREATE\s+TABLE\s+(IF\s+NOT\s+EXISTS\s+)?"?{re.escape(table)}"?',
        f"CREATE TABLE {tmp}",
        new_sql,
        count=1,
        flags=re.IGNORECASE,
    )
    with eng.begin() as conn:
        cols = [row[1] for row in conn.execute(text(f"PRAGMA table_info({table})")).fetchall()]
        col_list = ", ".join(f'"{c}"' for c in cols)
        conn.execute(text(f"DROP TABLE IF EXISTS {tmp}"))
        conn.execute(text(new_sql))
        conn.execute(text(f"INSERT INTO {tmp} ({col_list}) SELECT {col_list} FROM {table}"))
        conn.execute(text(f"DROP TABLE {table}"))
        conn.execute(text(f"ALTER TABLE {tmp} RENAME TO {table}"))
        remaining = _not_null_columns(conn, table) & wanted
        if remaining:
            raise RuntimeError(f"Could not relax NOT NULL on {table}: {sorted(remaining)}")
    logger.info("Rebuilt %s to allow NULL in %s", table, sorted(to_relax))
    return True


def _upsert_app_meta(conn: Any, key: str, value: str) -> None:
    if conn.dialect.name == "snowflake":
        conn.execute(
            text(
                """
                MERGE INTO app_meta USING (SELECT :key as k, :value as v) src
                ON app_meta.key = src.k
                WHEN MATCHED THEN UPDATE SET value = src.v
                WHEN NOT MATCHED THEN INSERT (key, value) VALUES (src.k, src.v)
                """
            ),
            {"key": key, "value": value},
        )
    else:
        conn.execute(
            text(
                """
                INSERT INTO app_meta (key, value) VALUES (:key, :value)
                ON CONFLICT(key) DO UPDATE SET value = excluded.value
                """
            ),
            {"key": key, "value": value},
        )


def _ensure_column(conn: Any, table_name: str, column_name: str, column_sql: str) -> None:
    if conn.dialect.name == "snowflake":
        query = f"SELECT COLUMN_NAME FROM INFORMATION_SCHEMA.COLUMNS WHERE TABLE_NAME = '{table_name.upper()}'"
        existing_columns = {row[0].lower() for row in conn.execute(text(query)).fetchall()}
    elif conn.dialect.name == "sqlite":
        existing_columns = {
            row[1].lower()
            for row in conn.execute(text(f"PRAGMA table_info({table_name})")).fetchall()
        }
    else:
        from sqlalchemy import inspect as sa_inspect

        existing_columns = {col["name"].lower() for col in sa_inspect(conn).get_columns(table_name)}
    if column_name.lower() not in existing_columns:
        conn.execute(text(f"ALTER TABLE {table_name} ADD COLUMN {column_name} {column_sql}"))


def get_app_meta(db: Session, key: str) -> Optional[str]:
    try:
        row = db.execute(text("SELECT value FROM app_meta WHERE key = :key"), {"key": key}).fetchone()
    except Exception:
        return None
    return row[0] if row else None


def get_last_data_refresh(db: Session) -> Optional[str]:
    return get_app_meta(db, "last_data_refresh")


def check_db_connection() -> bool:
    try:
        with engine.connect() as conn:
            conn.execute(text("SELECT 1"))
        return True
    except Exception as exc:
        logger.warning("Database health check failed: %s", exc)
        return False


def set_app_meta(eng: Engine, key: str, value: str) -> None:
    with eng.begin() as conn:
        _upsert_app_meta(conn, key, value)


def _parse_utc(value: Optional[str]):
    from datetime import datetime, timezone

    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed


def compute_data_mode(db: Session) -> str:
    """"live" when real data was ingested within INGEST_STALE_HOURS, "stale" when older,
    "empty" when no measurements have been stored yet."""
    from datetime import datetime, timezone

    try:
        has_rows = db.execute(
            text(
                "SELECT 1 FROM region_features WHERE sst_c IS NOT NULL OR sst_anomaly IS NOT NULL "
                "OR dhw_current IS NOT NULL OR threshold_proximity_score IS NOT NULL LIMIT 1"
            )
        ).fetchone()
    except Exception:
        return "empty"
    if not has_rows:
        return "empty"
    refreshed = _parse_utc(get_last_data_refresh(db))
    if refreshed is None:
        return "stale"
    age_hours = (datetime.now(timezone.utc) - refreshed).total_seconds() / 3600.0
    return "live" if age_hours <= settings.ingest_stale_hours else "stale"
