"""Shared HTTP client settings and provenance bookkeeping for ingestion."""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Optional

import httpx
from sqlalchemy import text
from sqlalchemy.engine import Engine

USER_AGENT = "threshold-ingest/1.0"
TIMEOUT_S = 20.0


def make_client() -> httpx.Client:
    """Generic client: 20 s timeout, generic User-Agent, nothing about the user."""
    return httpx.Client(timeout=TIMEOUT_S, headers={"User-Agent": USER_AGENT}, follow_redirects=True)


def utc_now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


class SourceError(RuntimeError):
    """A source answered but the content could not be used."""


def to_float(value, lo: Optional[float] = None, hi: Optional[float] = None) -> Optional[float]:
    """Parse a number. Blanks, NaN, NOAA fill values (-999, -999.99, -9999) and
    values outside the optional physical range [lo, hi] become None."""
    if value is None:
        return None
    try:
        num = float(value)
    except (TypeError, ValueError):
        return None
    if num != num or num <= -999:
        return None
    if (lo is not None and num < lo) or (hi is not None and num > hi):
        return None
    return num


def record_source(
    engine: Engine,
    source: str,
    *,
    rows: Optional[int] = None,
    error: Optional[str] = None,
    url: Optional[str] = None,
    at: Optional[str] = None,
) -> None:
    """Upsert one data_sources row.

    rows given (success): last_success = now, last_error = error (a partial
    failure note, or NULL). rows None with an error (failure): last_success
    is kept, last_error = error.
    """
    now = at or utc_now()
    params = {"s": source, "now": now, "rows": rows, "err": (error or "")[:500] or None, "url": url}
    with engine.begin() as conn:
        if rows is None:
            conn.execute(
                text(
                    """
                    INSERT INTO data_sources (source, last_attempt, last_success, last_error, rows, url)
                    VALUES (:s, :now, NULL, :err, NULL, :url)
                    ON CONFLICT (source) DO UPDATE SET last_attempt = excluded.last_attempt,
                        last_error = excluded.last_error, url = COALESCE(excluded.url, data_sources.url)
                    """
                ),
                params,
            )
        else:
            conn.execute(
                text(
                    """
                    INSERT INTO data_sources (source, last_attempt, last_success, last_error, rows, url)
                    VALUES (:s, :now, :now, :err, :rows, :url)
                    ON CONFLICT (source) DO UPDATE SET last_attempt = excluded.last_attempt,
                        last_success = excluded.last_success, last_error = excluded.last_error, rows = excluded.rows,
                        url = COALESCE(excluded.url, data_sources.url)
                    """
                ),
                params,
            )
