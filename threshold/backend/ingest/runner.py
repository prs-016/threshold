"""Fetch every source, parse it, store it, then rescore.

Two phases so the same code serves live ingestion, snapshots and snapshot
loading: ``collect`` (network + parse, no database) and ``store`` (database
writes + data_sources bookkeeping, no network).
"""
from __future__ import annotations

import logging
import threading
import time
from dataclasses import dataclass, field
from datetime import date, timedelta
from typing import Callable, Iterable, Optional

import httpx
from sqlalchemy import text
from sqlalchemy.engine import Engine

from config import settings
from database import set_app_meta

from . import calcofi, chlorophyll, co2, crw, gdelt, history, open_meteo, propublica, store
from . import stations as crw_stations_store
from .common import make_client, record_source, utc_now
from .config import GDELT_QUERIES, GML_CO2_DAILY_URL, MARINE_POINTS, OPEN_METEO_URL, crw_stations

logger = logging.getLogger(__name__)

SOURCES = (crw.SOURCE, open_meteo.SOURCE, co2.SOURCE, gdelt.SOURCE, propublica.SOURCE, chlorophyll.SOURCE,
           calcofi.SOURCE)

# Human-readable descriptions for /admin/data-sources.
SOURCE_INFO = {
    crw.SOURCE: {
        "name": "NOAA Coral Reef Watch 5km virtual stations",
        "provider": "NOAA Coral Reef Watch",
        "metrics": "SST · SST anomaly · HotSpot · Degree Heating Weeks · Bleaching Alert Area",
        "url": crw.CRW_VS_BASE_URL,
    },
    open_meteo.SOURCE: {
        "name": "Open-Meteo Marine SST (fallback)",
        "provider": "Open-Meteo",
        "metrics": "Sea surface temperature °C (raw, no anomaly)",
        "url": OPEN_METEO_URL,
    },
    co2.SOURCE: {
        "name": "Mauna Loa daily CO₂",
        "provider": "NOAA Global Monitoring Laboratory",
        "metrics": "Atmospheric CO₂ ppm (global background, applied to every region)",
        "url": GML_CO2_DAILY_URL,
    },
    gdelt.SOURCE: {
        "name": "GDELT DOC 2.0 news volume and tone",
        "provider": "The GDELT Project",
        "metrics": "Article counts · average tone (conflict index is a tone proxy) · headlines",
        "url": gdelt.GDELT_DOC_URL,
    },
    propublica.SOURCE: {
        "name": "ProPublica Nonprofit Explorer",
        "provider": "ProPublica (IRS filings)",
        "metrics": "EIN verification · city/state · ruling year · latest revenue",
        "url": "https://projects.propublica.org/nonprofits/api",
    },
    chlorophyll.SOURCE: {
        "name": "Satellite chlorophyll-a (ERDDAP griddap)",
        "provider": "NOAA CoastWatch",
        "metrics": "Chlorophyll-a mg/m³ per composite · anomaly vs the same month in other years",
        "url": chlorophyll.dataset_url(),
    },
    "noaa_crw_history": {
        "name": "NOAA Coral Reef Watch full station history (backtest)",
        "provider": "NOAA Coral Reef Watch",
        "metrics": "Daily SST anomaly · Degree Heating Weeks · Bleaching Alert Area back to 1985 (region_history)",
        "url": crw.CRW_VS_BASE_URL,
    },
    calcofi.SOURCE: {
        "name": "CalCOFI bottle data (ERDDAP tabledap)",
        "provider": "CalCOFI / NOAA",
        "metrics": "Dissolved O₂ ml/L · nitrate µmol/L (California Current, per cruise) · nitrate anomaly vs quarter",
        "url": calcofi.dataset_url(),
    },
}


@dataclass
class Collected:
    crw: list[dict] = field(default_factory=list)            # per-station daily rows
    crw_history: list[dict] = field(default_factory=list)    # full station files (backtest only)
    crw_meta: dict[str, dict] = field(default_factory=dict)  # station -> name, lat, lon from its file header
    backtest: bool = False
    open_meteo: list[dict] = field(default_factory=list)
    co2: list[dict] = field(default_factory=list)
    gdelt_daily: list[dict] = field(default_factory=list)
    gdelt_articles: list[dict] = field(default_factory=list)
    propublica: list[dict] = field(default_factory=list)
    chlorophyll: list[dict] = field(default_factory=list)   # per region and composite date
    calcofi: list[dict] = field(default_factory=list)       # per cruise (stored on the cruise date)
    errors: dict[str, list[str]] = field(default_factory=dict)
    attempted: set[str] = field(default_factory=set)
    fetched_at: str = field(default_factory=utc_now)

    def fail(self, source: str, message: str) -> None:
        logger.warning("ingest %s: %s", source, message)
        self.errors.setdefault(source, []).append(message[:300])


def _short(exc: Exception) -> str:
    if isinstance(exc, httpx.HTTPStatusError):
        return f"HTTP {exc.response.status_code} for {exc.request.url}"
    return f"{type(exc).__name__}: {exc}"


def collect(
    client: Optional[httpx.Client] = None,
    sources: Optional[Iterable[str]] = None,
    charity_eins: Optional[Iterable[str]] = None,
    sleep: Callable[[float], None] = time.sleep,
    backtest: bool = False,
) -> Collected:
    """Fetch and parse. Network errors are recorded per source, never raised.

    ``backtest=True`` also keeps each CRW station's whole file (same download)
    in ``crw_history`` for the region_history table."""
    wanted = set(sources or SOURCES)
    own_client = client is None
    client = client or make_client()
    out = Collected(backtest=backtest)
    since = date.today() - timedelta(days=settings.ingest_history_days)
    try:
        if crw.SOURCE in wanted:
            out.attempted.add(crw.SOURCE)
            for region_id, stations in crw_stations().items():
                for station in stations:
                    try:
                        content = crw.fetch(client, station)
                        if backtest:  # whole file, even when nothing is recent enough for the live table
                            out.crw_history.extend(crw.parse(content, region_id, station))
                        out.crw.extend(crw.parse(content, region_id, station, since=since))
                        out.crw_meta[station] = crw.parse_meta(content)
                    except Exception as exc:
                        out.fail(crw.SOURCE, f"{station}: {_short(exc)}")

        if open_meteo.SOURCE in wanted:
            out.attempted.add(open_meteo.SOURCE)
            for region_id, (lat, lon) in MARINE_POINTS.items():
                try:
                    out.open_meteo.extend(open_meteo.parse(open_meteo.fetch(client, lat, lon), region_id))
                except Exception as exc:
                    out.fail(open_meteo.SOURCE, f"{region_id}: {_short(exc)}")

        if co2.SOURCE in wanted:
            out.attempted.add(co2.SOURCE)
            try:
                out.co2 = co2.parse(co2.fetch(client), since=since)
            except Exception as exc:
                out.fail(co2.SOURCE, _short(exc))

        if gdelt.SOURCE in wanted:
            out.attempted.add(gdelt.SOURCE)
            first = True
            for region_id, query in GDELT_QUERIES.items():
                series = []
                for mode in (*gdelt.TIMELINE_MODES, "artlist"):
                    if not first and settings.ingest_gdelt_delay_s > 0:
                        sleep(settings.ingest_gdelt_delay_s)  # GDELT asks for ~5 s between requests
                    first = False
                    try:
                        payload = gdelt.fetch(client, query, mode, sleep=sleep)
                        if mode == "artlist":
                            out.gdelt_articles.extend(gdelt.parse_artlist(payload, region_id))
                        else:
                            series.append(gdelt.parse_timeline(payload, region_id, mode))
                    except Exception as exc:
                        out.fail(gdelt.SOURCE, f"{region_id} {mode}: {_short(exc)}")
                out.gdelt_daily.extend(gdelt.merge_daily(*series))

        if propublica.SOURCE in wanted:
            out.attempted.add(propublica.SOURCE)
            if charity_eins is None:
                from seed import CHARITIES

                charity_eins = [c["ein"] for c in CHARITIES]
            for ein in dict.fromkeys(charity_eins):
                try:
                    payload = propublica.fetch(client, ein)
                    out.propublica.append(
                        {"ein": ein, "not_found": True} if payload is None else propublica.parse(payload, ein)
                    )
                except Exception as exc:
                    out.fail(propublica.SOURCE, f"{ein}: {_short(exc)}")

        if chlorophyll.SOURCE in wanted:
            out.attempted.add(chlorophyll.SOURCE)
            for region_id, (lat, lon) in MARINE_POINTS.items():
                try:
                    rows = chlorophyll.add_anomalies(chlorophyll.parse(chlorophyll.fetch(client, lat, lon), region_id))
                    out.chlorophyll.extend(r for r in rows if date.fromisoformat(r["date"]) >= since)
                except Exception as exc:
                    out.fail(chlorophyll.SOURCE, f"{region_id}: {_short(exc)}")

        if calcofi.SOURCE in wanted:
            out.attempted.add(calcofi.SOURCE)
            for region_id in calcofi.REGIONS:
                try:
                    bottles = calcofi.parse(calcofi.fetch(client, region_id))
                    out.calcofi.extend(calcofi.latest(calcofi.add_anomalies(calcofi.cruises(bottles, region_id))))
                except Exception as exc:
                    out.fail(calcofi.SOURCE, f"{region_id}: {_short(exc)}")
    finally:
        if own_client:
            client.close()
    out.fetched_at = utc_now()
    return out


def store_all(engine: Engine, data: Collected, source_prefix: str = "") -> dict:
    """Write collected rows and update data_sources. Returns per-source counts."""
    at = data.fetched_at
    summary: dict[str, dict] = {}

    def done(source: str, rows: int, has_data: bool, extra_errors: Optional[list[str]] = None) -> None:
        errors = data.errors.get(source, []) + (extra_errors or [])
        note = "; ".join(errors)[:500] or None
        info = SOURCE_INFO.get(source, {})
        key = f"{source_prefix}{source}"
        if has_data:
            record_source(engine, key, rows=rows, error=note, url=info.get("url"), at=at)
        else:
            record_source(engine, key, error=note or "no rows returned", url=info.get("url"), at=at)
        summary[source] = {"rows": rows, "error": note}

    if crw.SOURCE in data.attempted:
        n = store.write_crw(engine, data.crw, at)
        done(crw.SOURCE, n, n > 0)
        try:  # per-station latest reading for the map; never fails the run
            crw_stations_store.write_stations(engine, data.crw, data.crw_meta, at)
        except Exception as exc:
            logger.warning("CRW station table not updated: %s", exc)
        if data.backtest:
            n_hist = history.write_history(engine, data.crw_history, at)
            info = SOURCE_INFO["noaa_crw_history"]
            errors = "; ".join(data.errors.get(crw.SOURCE, []))[:500] or None
            if n_hist > 0:
                record_source(engine, "noaa_crw_history", rows=n_hist, error=errors, url=info["url"], at=at)
                set_app_meta(engine, history.META_KEY, at)
            else:
                record_source(engine, "noaa_crw_history", error=errors or "no rows returned", url=info["url"], at=at)
            summary["noaa_crw_history"] = {"rows": n_hist, "error": errors}
    if open_meteo.SOURCE in data.attempted:
        n = store.write_open_meteo(engine, data.open_meteo, at)
        done(open_meteo.SOURCE, n, n > 0)
    if co2.SOURCE in data.attempted:
        n = store.write_co2(engine, data.co2, at)
        done(co2.SOURCE, n, n > 0)
    if gdelt.SOURCE in data.attempted:
        n = store.write_gdelt_daily(engine, data.gdelt_daily, at)
        articles = store.write_articles(engine, data.gdelt_articles, at)
        done(gdelt.SOURCE, n + articles, (n + articles) > 0)
    if propublica.SOURCE in data.attempted:
        verified, problems = store.write_charity_verification(engine, data.propublica, at)
        done(propublica.SOURCE, verified, bool(data.propublica), problems)
    if chlorophyll.SOURCE in data.attempted:
        n = store.write_chlorophyll(engine, data.chlorophyll, at)
        done(chlorophyll.SOURCE, n, n > 0)
    if calcofi.SOURCE in data.attempted:
        n = store.write_calcofi(engine, data.calcofi, at)
        done(calcofi.SOURCE, n, n > 0)
    return summary


_alerts_lock = threading.Lock()


def evaluate_alerts_safely(engine: Engine) -> dict:
    """Threshold-crossing alerts after a rescore (services/alerts.py). Never raises.

    Called at the end of every ingestion run and by POST /admin/score-update.
    Runs one at a time, so an ingestion and a manual rescore that finish together
    cannot both see the same crossing and alert twice."""
    try:
        from services.alerts import evaluate_alerts

        with _alerts_lock:
            return evaluate_alerts(engine)
    except Exception as exc:
        logger.error("Alert evaluation failed: %s", exc)
        return {"error": type(exc).__name__}


_lock = threading.Lock()


class IngestBusy(RuntimeError):
    pass


def is_running() -> bool:
    return _lock.locked()


def run_ingestion(
    engine: Engine,
    client: Optional[httpx.Client] = None,
    sources: Optional[Iterable[str]] = None,
    sleep: Callable[[float], None] = time.sleep,
    backtest: Optional[bool] = None,
) -> dict:
    """Fetch, store and rescore. Raises IngestBusy if a run is already going.

    ``backtest`` (default: INGEST_BACKTEST_HISTORY) also stores full CRW
    station history in region_history."""
    if engine.dialect.name == "snowflake":
        return {"status": "skipped", "reason": "ingestion writes are not supported on the Snowflake backend"}
    if not _lock.acquire(blocking=False):
        raise IngestBusy("ingestion already running")
    try:
        with engine.connect() as conn:
            eins = [row[0] for row in conn.execute(text("SELECT ein FROM charity_registry")).fetchall()]
        started = time.monotonic()
        if backtest is None:
            backtest = settings.ingest_backtest_history
        data = collect(client=client, sources=sources, charity_eins=eins or None, sleep=sleep, backtest=backtest)
        summary = store_all(engine, data)
        # Fingerprint what was just stored (Merkle roots, run root on devnet when configured).
        from services.data_attestation import attest_run_safely

        attestation = attest_run_safely(engine, data)
        from score_pipeline import run_score_update

        score = run_score_update(engine)
        alerts = evaluate_alerts_safely(engine)
        from services.oracle import run_oracle_safely

        triggers = run_oracle_safely(engine)  # parametric payouts read the fresh data
        measured = sum(summary.get(s, {}).get("rows", 0) for s in (crw.SOURCE, open_meteo.SOURCE, chlorophyll.SOURCE, calcofi.SOURCE))
        if measured > 0:
            set_app_meta(engine, "last_data_refresh", data.fetched_at)
            set_app_meta(engine, "data_origin", "live_ingest")
        return {
            "status": "ok" if not data.errors else "partial",
            "fetched_at": data.fetched_at,
            "seconds": round(time.monotonic() - started, 1),
            "sources": summary,
            "score_update": score,
            "alerts": alerts,
            "attestation": attestation,

            "triggers": triggers,
        }
    finally:
        _lock.release()

