"""Public, read-only feeds and open-data exports for NGOs and researchers.

GET /api/v1/feeds/status.json        JSON Feed 1.1 of region status changes
GET /api/v1/feeds/status.rss         RSS 2.0 of the same items
                                     (both also list stored weekly briefs; ?briefs=false leaves them out)
GET /api/v1/export/regions/{id}.csv  the region's stored time series (every column)
GET /api/v1/export/regions/{id}.json the same rows plus metadata
GET /api/v1/export/regions/{id}/meta.json  columns, sources, licence notes
GET /api/v1/export/all.zip           every region's CSV plus manifest.json (streamed, size-capped)

All of these may be read from any origin (see public_cors.py). Nothing here
writes, and nothing is invented: no data means an empty feed or a header-only CSV.
"""
from __future__ import annotations

import json
import re
import zipfile
from typing import Iterator, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import JSONResponse, Response, StreamingResponse
from sqlalchemy import text
from sqlalchemy.orm import Session

from config import settings
from database import SessionLocal, get_db, get_last_data_refresh
from services import open_data as od
from services import briefs as briefs_svc

feeds_router = APIRouter()
export_router = APIRouter()

CACHE_CONTROL = "public, max-age=300"
FEED_DEFAULT_LIMIT = 100
FEED_MAX_LIMIT = 500
# The zip stream opens its own session (tests point this at a temp database).
_session_factory = SessionLocal


def _app_url() -> str:
    return od.clean_app_url(settings.public_app_url)


def _region_or_404(db: Session, region_id: str) -> dict:
    row = db.execute(
        text("SELECT id, name, lat, lon, primary_threat FROM regions WHERE id = :rid"), {"rid": region_id}
    ).fetchone()
    if row is None:
        raise HTTPException(status_code=404, detail="Region not found")
    return dict(row._mapping)


def _feed_changes(db: Session, region: Optional[str], limit: int) -> list[od.StatusChange]:
    if region:
        _region_or_404(db, region)
    return od.newest_first(od.load_changes(db, region), limit)


BRIEFS_Q = Query(default=True, description="Also list stored weekly region briefs as items")


def _brief_rows(db: Session, region: Optional[str], limit: int, include: bool) -> list[dict]:
    return briefs_svc.feed_rows(db, region, limit) if include else []


# ---------------------------------------------------------------------------
# Feeds
# ---------------------------------------------------------------------------
@feeds_router.get(
    "/status.json",
    summary="JSON Feed 1.1: days a region's measured score changed alert level or moved by 0.5 or more",
    response_class=JSONResponse,
)
def status_json_feed(
    request: Request,
    region: Optional[str] = Query(default=None, description="Only this region id"),
    limit: int = Query(default=FEED_DEFAULT_LIMIT, ge=1, le=FEED_MAX_LIMIT),
    briefs: bool = BRIEFS_Q,
    db: Session = Depends(get_db),
) -> Response:
    changes = _feed_changes(db, region, limit)
    body = od.json_feed(changes, app_url=_app_url(), feed_url=str(request.url), last_refresh=get_last_data_refresh(db))
    brief_rows = _brief_rows(db, region, limit, briefs)
    if brief_rows:
        extra = [briefs_svc.json_feed_item(b, od.region_page_url(_app_url(), b["region_id"])) for b in brief_rows]
        body["items"] = briefs_svc.merge_json_items(body["items"], extra, limit)
    return Response(
        content=json.dumps(body, ensure_ascii=False),
        media_type=od.JSON_FEED_MEDIA_TYPE,
        headers={"Cache-Control": CACHE_CONTROL},
    )


@feeds_router.get(
    "/status.rss",
    summary="RSS 2.0: days a region's measured score changed alert level or moved by 0.5 or more",
    response_class=Response,
    responses={200: {"content": {"application/rss+xml": {}}}},
)
def status_rss_feed(
    request: Request,
    region: Optional[str] = Query(default=None, description="Only this region id"),
    limit: int = Query(default=FEED_DEFAULT_LIMIT, ge=1, le=FEED_MAX_LIMIT),
    briefs: bool = BRIEFS_Q,
    db: Session = Depends(get_db),
) -> Response:
    changes = _feed_changes(db, region, limit)
    body = od.rss_feed(
        changes,
        app_url=_app_url(),
        feed_url=str(request.url),
        site_url=str(request.base_url).rstrip("/"),
        last_refresh=get_last_data_refresh(db),
    )
    body = briefs_svc.merge_rss(
        body, _brief_rows(db, region, limit, briefs), lambda rid: od.region_page_url(_app_url(), rid), limit
    )
    return Response(content=body, media_type=od.RSS_MEDIA_TYPE, headers={"Cache-Control": CACHE_CONTROL})


# ---------------------------------------------------------------------------
# Exports
# ---------------------------------------------------------------------------
def _dates(date_from: Optional[str], date_to: Optional[str]) -> tuple[Optional[str], Optional[str]]:
    try:
        d_from = od.parse_date_param(date_from, "from")
        d_to = od.parse_date_param(date_to, "to")
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    if d_from and d_to and d_from > d_to:
        raise HTTPException(status_code=422, detail="from must be on or before to")
    return d_from, d_to


def _safe_name(value: str) -> str:
    return re.sub(r"[^A-Za-z0-9_-]", "_", value)[:80] or "region"


def _filename(region_id: str, d_from: Optional[str], d_to: Optional[str], ext: str) -> str:
    parts = ["threshold", _safe_name(region_id)]
    if d_from:
        parts.append(f"from-{d_from}")
    if d_to:
        parts.append(f"to-{d_to}")
    return "_".join(parts) + f".{ext}"


def _row_sources(rows: list[dict]) -> list[str]:
    return sorted({str(r["source"]) for r in rows if r.get("source")})


def _meta(db: Session, region: dict, columns: list[str], rows: list[dict], d_from, d_to) -> dict:
    return od.export_meta(
        db, region, columns, date_from=d_from, date_to=d_to, row_count=len(rows),
        row_sources=_row_sources(rows), generated_at=od.utc_now(),
    )


FROM_Q = Query(default=None, alias="from", description="First date, YYYY-MM-DD (inclusive)")
TO_Q = Query(default=None, alias="to", description="Last date, YYYY-MM-DD (inclusive)")


@export_router.get(
    "/regions/{region_id}.csv",
    summary="A region's stored time series as CSV (every column; empty cell = not measured)",
    response_class=Response,
    responses={200: {"content": {"text/csv": {}}}},
)
def export_region_csv(
    region_id: str,
    request: Request,
    date_from: Optional[str] = FROM_Q,
    date_to: Optional[str] = TO_Q,
    db: Session = Depends(get_db),
) -> Response:
    region = _region_or_404(db, region_id)
    d_from, d_to = _dates(date_from, date_to)
    columns, rows = od.series_rows(db, region["id"], d_from, d_to)
    meta_url = str(request.url_for("export_region_meta", region_id=region["id"]))
    return Response(
        content=od.csv_text(columns, rows),
        media_type=od.CSV_MEDIA_TYPE,
        headers={
            "Content-Disposition": f'attachment; filename="{_filename(region["id"], d_from, d_to, "csv")}"',
            "Cache-Control": CACHE_CONTROL,
            "Link": f'<{meta_url}>; rel="describedby"; type="application/json"',
        },
    )


@export_router.get(
    "/regions/{region_id}.json",
    summary="A region's stored time series as JSON, with column and source metadata (null = not measured)",
)
def export_region_json(
    region_id: str,
    date_from: Optional[str] = FROM_Q,
    date_to: Optional[str] = TO_Q,
    db: Session = Depends(get_db),
) -> Response:
    region = _region_or_404(db, region_id)
    d_from, d_to = _dates(date_from, date_to)
    columns, rows = od.series_rows(db, region["id"], d_from, d_to)
    body = {"meta": _meta(db, region, columns, rows, d_from, d_to), "columns": columns, "rows": rows}
    return Response(
        content=json.dumps(body, ensure_ascii=False, default=str),
        media_type="application/json",
        headers={
            "Content-Disposition": f'attachment; filename="{_filename(region["id"], d_from, d_to, "json")}"',
            "Cache-Control": CACHE_CONTROL,
        },
    )


@export_router.get(
    "/regions/{region_id}/meta.json",
    name="export_region_meta",
    summary="Columns, units, sources and licence notes for a region export",
)
def export_region_meta(
    region_id: str,
    date_from: Optional[str] = FROM_Q,
    date_to: Optional[str] = TO_Q,
    db: Session = Depends(get_db),
) -> Response:
    region = _region_or_404(db, region_id)
    d_from, d_to = _dates(date_from, date_to)
    columns, rows = od.series_rows(db, region["id"], d_from, d_to)
    return JSONResponse(_meta(db, region, columns, rows, d_from, d_to), headers={"Cache-Control": CACHE_CONTROL})


def _zip_stream(max_bytes: int) -> Iterator[bytes]:
    """Yield a zip of regions/<id>.csv for every region plus manifest.json.

    Uses its own session (the request's may close before streaming ends).
    Uncompressed CSV bytes are capped at ``max_bytes``: past the cap the
    current file stops at a whole row and the remaining regions are skipped;
    manifest.json says which.
    """
    sink = od.ChunkSink()
    written = 0
    capped = False
    files: list[dict] = []
    skipped: list[str] = []
    with _session_factory() as db:
        regions = [dict(r._mapping) for r in db.execute(text("SELECT id, name FROM regions ORDER BY id")).fetchall()]
        columns = od.feature_columns(db)
        last_refresh = get_last_data_refresh(db)
        sources = od.source_entries(db)
        with zipfile.ZipFile(sink, "w", compression=zipfile.ZIP_DEFLATED) as zf:
            for region in regions:
                if capped:
                    skipped.append(region["id"])
                    continue
                _, rows = od.series_rows(db, region["id"], columns=columns)
                name = f"regions/{_safe_name(region['id'])}.csv"
                count = 0
                truncated = False
                with zf.open(name, "w") as fh:
                    for i, line in enumerate(od.csv_lines(columns, rows)):
                        data = line.encode("utf-8")
                        if i > 0 and written + len(data) > max_bytes:
                            truncated = capped = True
                            break
                        fh.write(data)
                        written += len(data)
                        count += 0 if i == 0 else 1
                        chunk = sink.take()
                        if chunk:
                            yield chunk
                files.append({
                    "file": name, "region_id": region["id"], "region_name": region["name"], "rows": count,
                    "truncated": truncated, "first_date": rows[0]["date"] if count else None,
                    "last_date": rows[count - 1]["date"] if count else None,
                })
                chunk = sink.take()
                if chunk:
                    yield chunk
            manifest = {
                "title": "THRESHOLD open data export",
                "generated_at": od.utc_now(),
                "last_data_refresh": last_refresh,
                "nulls": od.NULL_NOTE,
                "columns": [{"name": c, **od.COLUMN_INFO.get(c, {"unit": None, "source": None, "description": None})}
                            for c in columns],
                "sources": sources,
                "files": files,
                "size_cap_bytes": max_bytes,
                "truncated": capped,
                "skipped_regions": skipped,
            }
            zf.writestr("manifest.json", od.dumps(manifest))
        tail = sink.take()
        if tail:
            yield tail


@export_router.get(
    "/all.zip",
    summary="Every region's CSV plus manifest.json (streamed; uncompressed size capped by EXPORT_ZIP_MAX_MB)",
    response_class=StreamingResponse,
    responses={200: {"content": {"application/zip": {}}}},
)
def export_all_zip() -> StreamingResponse:
    max_bytes = max(1, int(settings.export_zip_max_mb * 1024 * 1024))
    return StreamingResponse(
        _zip_stream(max_bytes),
        media_type="application/zip",
        headers={
            "Content-Disposition": 'attachment; filename="threshold_open_data.zip"',
            "Cache-Control": CACHE_CONTROL,
        },
    )


# ---------------------------------------------------------------------------
# Matching pools (services/matching.py): every match pledge with its pool terms
# ---------------------------------------------------------------------------
MATCHING_NOTE = (
    "One row per sponsor match on a paid Solana Pay donation (devnet USDC). matched_usd is the sponsor's "
    "pledge; match_status is paid once the pool's settlement transfer was checked on devnet. Donor wallets "
    "are not included."
)


@export_router.get(
    "/matching.csv",
    summary="Every sponsor match with its pool's terms, as CSV",
    response_class=Response,
    responses={200: {"content": {"text/csv": {}}}},
)
def export_matching_csv(db: Session = Depends(get_db)) -> Response:
    from services import matching

    rows = matching.export_rows(db)
    return Response(
        content=od.csv_text(list(matching.EXPORT_COLUMNS), rows),
        media_type=od.CSV_MEDIA_TYPE,
        headers={
            "Content-Disposition": 'attachment; filename="threshold_matching.csv"',
            "Cache-Control": CACHE_CONTROL,
        },
    )


@export_router.get("/matching.json", summary="Every matching pool and match, as JSON")
def export_matching_json(db: Session = Depends(get_db)) -> Response:
    from services import matching

    now = matching.now_utc()
    pools = [matching.pool_payload(db, p, now=now) for p in matching.all_pools(db)]
    body = {
        "meta": {"title": "THRESHOLD matching pools", "generated_at": od.utc_now(), "note": MATCHING_NOTE},
        "pools": pools,
        "columns": list(matching.EXPORT_COLUMNS),
        "matches": matching.export_rows(db),
    }
    return Response(
        content=json.dumps(body, ensure_ascii=False, default=str),
        media_type="application/json",
        headers={"Cache-Control": CACHE_CONTROL},
    )
