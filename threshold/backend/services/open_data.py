"""Public feeds and open-data exports, built only from stored measurements.

Status feed
    One item per region per day where the stored daily threshold score
    (``region_features.threshold_proximity_score``) changes alert level, or
    moves by at least ``MIN_SCORE_DELTA``, compared with the region's previous
    scored day. Days without a score (no regional input measured) are skipped,
    never treated as a change. A region's first scored day has nothing to
    compare against, so it is not an item. No data means an empty feed.

Exports
    The region's ``region_features`` rows exactly as stored: every column,
    nulls kept as nulls (empty cells in CSV). ``export_meta`` describes each
    column and source, with licence notes only where they are well known.
"""
from __future__ import annotations

import csv
import io
import json
import re
from dataclasses import dataclass
from datetime import date, datetime, timezone
from email.utils import format_datetime
from typing import Any, Iterable, Iterator, Optional
from xml.etree import ElementTree as ET

from sqlalchemy import text

from score_pipeline import NO_DATA_ALERT, _alert_from_score

MIN_SCORE_DELTA = 0.5
ALERT_ORDER = {"normal": 0, "watch": 1, "high": 2, "critical": 3}

JSON_FEED_VERSION = "https://jsonfeed.org/version/1.1"
JSON_FEED_MEDIA_TYPE = "application/feed+json"
RSS_MEDIA_TYPE = "application/rss+xml; charset=utf-8"
CSV_MEDIA_TYPE = "text/csv; charset=utf-8"
ATOM_NS = "http://www.w3.org/2005/Atom"

FEED_TITLE = "THRESHOLD region status changes"
FEED_DESCRIPTION = (
    "Days when a monitored ocean region's measured daily threshold score changed alert level "
    f"or moved by {MIN_SCORE_DELTA} or more. Built only from stored measurements."
)

# First columns of every export, in this order; the rest follow table order.
LEAD_COLUMNS = ("region_id", "date")

_ISO_DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


# ---------------------------------------------------------------------------
# Change detection
# ---------------------------------------------------------------------------
@dataclass(frozen=True)
class StatusChange:
    region_id: str
    region_name: str
    date: str
    score: float
    previous_score: float
    previous_date: str
    alert_level: str
    previous_alert_level: str
    coverage: Optional[float]

    @property
    def delta(self) -> float:
        return round(self.score - self.previous_score, 3)

    @property
    def alert_changed(self) -> bool:
        return self.alert_level != self.previous_alert_level

    @property
    def guid(self) -> str:
        # Stable: one item per region per day, whatever its wording.
        return f"threshold-region-status:{self.region_id}:{self.date}"


def detect_changes(
    rows: Iterable[dict], names: Optional[dict[str, str]] = None, min_delta: float = MIN_SCORE_DELTA
) -> list[StatusChange]:
    """Rows need region_id, date, threshold_proximity_score and optionally
    data_coverage. Returns changes oldest first, per region in date order."""
    names = names or {}
    by_region: dict[str, list[dict]] = {}
    for row in rows:
        by_region.setdefault(str(row["region_id"]), []).append(row)
    out: list[StatusChange] = []
    for rid, items in by_region.items():
        items.sort(key=lambda r: str(r["date"])[:10])
        prev: Optional[dict] = None
        for row in items:
            score = row.get("threshold_proximity_score")
            if score is None:
                continue
            score = float(score)
            if prev is not None:
                prev_score = float(prev["threshold_proximity_score"])
                alert, prev_alert = _alert_from_score(score), _alert_from_score(prev_score)
                # Small epsilon so 0.5 stored as 0.49999... still counts.
                if alert != prev_alert or abs(score - prev_score) >= min_delta - 1e-9:
                    out.append(StatusChange(
                        region_id=rid,
                        region_name=names.get(rid, rid),
                        date=str(row["date"])[:10],
                        score=round(score, 3),
                        previous_score=round(prev_score, 3),
                        previous_date=str(prev["date"])[:10],
                        alert_level=alert,
                        previous_alert_level=prev_alert,
                        coverage=row.get("data_coverage"),
                    ))
            prev = row
    return out


def load_changes(db, region_id: Optional[str] = None) -> list[StatusChange]:
    names = {r[0]: r[1] for r in db.execute(text("SELECT id, name FROM regions")).fetchall()}
    query = (
        "SELECT region_id, date, threshold_proximity_score, data_coverage FROM region_features "
        "WHERE threshold_proximity_score IS NOT NULL"
    )
    params: dict[str, Any] = {}
    if region_id:
        query += " AND region_id = :rid"
        params["rid"] = region_id
    rows = [dict(r._mapping) for r in db.execute(text(query), params).fetchall()]
    return detect_changes(rows, names)


def newest_first(changes: list[StatusChange], limit: int) -> list[StatusChange]:
    return sorted(changes, key=lambda c: (c.date, c.region_id), reverse=True)[:limit]


def _fmt(score: float) -> str:
    return f"{score:.2f}"


def change_title(c: StatusChange) -> str:
    if c.alert_changed:
        direction = "up" if ALERT_ORDER.get(c.alert_level, 0) > ALERT_ORDER.get(c.previous_alert_level, 0) else "down"
        return f"{c.region_name}: alert level {direction} to {c.alert_level} (score {_fmt(c.score)})"
    direction = "rose" if c.delta > 0 else "fell"
    return f"{c.region_name}: score {direction} {abs(c.delta):.2f} to {_fmt(c.score)} ({c.alert_level})"


def change_text(c: StatusChange) -> str:
    parts = [
        f"Measured daily threshold score on {c.date}: {_fmt(c.score)} of 10 ({c.alert_level}).",
        f"Previous scored day {c.previous_date}: {_fmt(c.previous_score)} ({c.previous_alert_level}).",
        f"Change: {c.delta:+.2f}.",
    ]
    if c.coverage is not None:
        parts.append(f"Data coverage that day: {round(float(c.coverage) * 100)}% of the score's inputs were measured.")
    else:
        parts.append("Data coverage that day: not recorded.")
    return " ".join(parts)


def region_page_url(app_url: str, region_id: str) -> Optional[str]:
    from urllib.parse import quote

    return f"{app_url}/region/{quote(region_id, safe='')}" if app_url else None


def clean_app_url(value: str) -> str:
    """PUBLIC_APP_URL trimmed, or "" unless it is an absolute http(s) URL."""
    value = (value or "").strip().rstrip("/")
    return value if re.match(r"^https?://[^\s/?#]+[^\s]*$", value) else ""


def _day_start(day: str) -> datetime:
    d = date.fromisoformat(day[:10])
    return datetime(d.year, d.month, d.day, tzinfo=timezone.utc)


def parse_utc(value: Optional[str]) -> Optional[datetime]:
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return None
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)


def build_time(changes: list[StatusChange], last_refresh: Optional[str]) -> Optional[datetime]:
    """When the feed's content last changed: the last data refresh, else the newest item's day."""
    refreshed = parse_utc(last_refresh)
    if refreshed is not None:
        return refreshed
    return _day_start(max(c.date for c in changes)) if changes else None


def json_feed(changes: list[StatusChange], *, app_url: str, feed_url: str, last_refresh: Optional[str]) -> dict:
    feed: dict[str, Any] = {
        "version": JSON_FEED_VERSION,
        "title": FEED_TITLE,
        "description": FEED_DESCRIPTION,
        "feed_url": feed_url,
        "language": "en",
        "items": [],
    }
    if app_url:
        feed["home_page_url"] = app_url
    for c in changes:
        item: dict[str, Any] = {
            "id": c.guid,
            "title": change_title(c),
            "content_text": change_text(c),
            "date_published": _day_start(c.date).isoformat().replace("+00:00", "Z"),
            "tags": [c.region_id, c.alert_level],
            "_threshold": {
                "region_id": c.region_id,
                "date": c.date,
                "score": c.score,
                "previous_score": c.previous_score,
                "previous_date": c.previous_date,
                "delta": c.delta,
                "alert_level": c.alert_level,
                "previous_alert_level": c.previous_alert_level,
                "data_coverage": c.coverage,
            },
        }
        url = region_page_url(app_url, c.region_id)
        if url:
            item["url"] = url
        feed["items"].append(item)
    built = build_time(changes, last_refresh)
    if built is not None:
        feed["_threshold"] = {"last_build": built.isoformat().replace("+00:00", "Z")}
    return feed


def rss_feed(changes: list[StatusChange], *, app_url: str, feed_url: str, site_url: str,
             last_refresh: Optional[str]) -> bytes:
    """RSS 2.0, built with ElementTree so every text value is escaped."""
    ET.register_namespace("atom", ATOM_NS)
    rss = ET.Element("rss", {"version": "2.0"})
    channel = ET.SubElement(rss, "channel")
    ET.SubElement(channel, "title").text = FEED_TITLE
    ET.SubElement(channel, "link").text = app_url or site_url
    ET.SubElement(channel, "description").text = FEED_DESCRIPTION
    ET.SubElement(channel, "language").text = "en"
    ET.SubElement(channel, f"{{{ATOM_NS}}}link", {"href": feed_url, "rel": "self", "type": "application/rss+xml"})
    built = build_time(changes, last_refresh)
    if built is not None:
        ET.SubElement(channel, "lastBuildDate").text = format_datetime(built.astimezone(timezone.utc), usegmt=True)
    ET.SubElement(channel, "ttl").text = "60"
    for c in changes:
        item = ET.SubElement(channel, "item")
        ET.SubElement(item, "title").text = change_title(c)
        url = region_page_url(app_url, c.region_id)
        if url:
            ET.SubElement(item, "link").text = url
        ET.SubElement(item, "description").text = change_text(c)
        ET.SubElement(item, "guid", {"isPermaLink": "false"}).text = c.guid
        ET.SubElement(item, "pubDate").text = format_datetime(_day_start(c.date), usegmt=True)
        ET.SubElement(item, "category").text = c.region_id
    body = ET.tostring(rss, encoding="utf-8", xml_declaration=True)
    return body


# ---------------------------------------------------------------------------
# Exports
# ---------------------------------------------------------------------------
def parse_date_param(value: Optional[str], name: str) -> Optional[str]:
    if value is None or value == "":
        return None
    if not _ISO_DATE.match(value):
        raise ValueError(f"{name} must be a date as YYYY-MM-DD")
    try:
        date.fromisoformat(value)
    except ValueError as exc:
        raise ValueError(f"{name} is not a real date") from exc
    return value


def feature_columns(db) -> list[str]:
    """Every region_features column, region_id and date first, then table order."""
    result = db.execute(text("SELECT * FROM region_features LIMIT 0"))
    cols = list(result.keys())
    return [c for c in LEAD_COLUMNS if c in cols] + [c for c in cols if c not in LEAD_COLUMNS]


def series_rows(db, region_id: str, date_from: Optional[str] = None, date_to: Optional[str] = None,
                columns: Optional[list[str]] = None) -> tuple[list[str], list[dict]]:
    columns = columns or feature_columns(db)
    query = f"SELECT {', '.join(columns)} FROM region_features WHERE region_id = :rid"
    params: dict[str, Any] = {"rid": region_id}
    if date_from:
        query += " AND substr(date, 1, 10) >= :dfrom"
        params["dfrom"] = date_from
    if date_to:
        query += " AND substr(date, 1, 10) <= :dto"
        params["dto"] = date_to
    query += " ORDER BY date"
    rows = [dict(r._mapping) for r in db.execute(text(query), params).fetchall()]
    for row in rows:
        if row.get("date") is not None:
            row["date"] = str(row["date"])[:10]
    return columns, rows


def _cell(value: Any) -> Any:
    return "" if value is None else value


def csv_text(columns: list[str], rows: Iterable[dict]) -> str:
    buf = io.StringIO()
    writer = csv.writer(buf, lineterminator="\r\n")
    writer.writerow(columns)
    for row in rows:
        writer.writerow([_cell(row.get(c)) for c in columns])
    return buf.getvalue()


def csv_lines(columns: list[str], rows: Iterable[dict]) -> Iterator[str]:
    buf = io.StringIO()
    writer = csv.writer(buf, lineterminator="\r\n")
    writer.writerow(columns)
    yield buf.getvalue()
    for row in rows:
        buf.seek(0)
        buf.truncate()
        writer.writerow([_cell(row.get(c)) for c in columns])
        yield buf.getvalue()


# Per-column descriptions. Unknown columns (added later) are listed without one.
COLUMN_INFO: dict[str, dict[str, Optional[str]]] = {
    "region_id": {"unit": None, "source": None, "description": "THRESHOLD region id"},
    "date": {"unit": "YYYY-MM-DD (UTC)", "source": None, "description": "Measurement date"},
    "sst_c": {"unit": "°C", "source": "noaa_crw, else open_meteo_marine",
              "description": "Sea surface temperature (Coral Reef Watch when available, Open-Meteo otherwise)"},
    "sst_anomaly": {"unit": "°C", "source": "noaa_crw", "description": "SST anomaly as published by Coral Reef Watch"},
    "hotspot": {"unit": "°C", "source": "noaa_crw", "description": "Coral Reef Watch HotSpot"},
    "dhw_current": {"unit": "°C-weeks", "source": "noaa_crw", "description": "Degree Heating Weeks"},
    "bleaching_alert_level": {"unit": "level 0-4+", "source": "noaa_crw",
                              "description": "Bleaching Alert Area (7-day max)"},
    "o2_current": {"unit": "ml/L", "source": "calcofi_bottle",
                   "description": "Dissolved oxygen used by the score (same value as o2_ml_l, on cruise dates only)"},
    "o2_ml_l": {"unit": "ml/L", "source": "calcofi_bottle", "description": "Dissolved oxygen, cruise mean in the depth band"},
    "nitrate_umol_l": {"unit": "µmol/L", "source": "calcofi_bottle", "description": "Nitrate, cruise mean in the depth band"},
    "nitrate_anomaly": {"unit": "µmol/L", "source": "calcofi_bottle (anomaly computed by THRESHOLD)",
                        "description": "Nitrate minus the same-quarter mean of other cruises"},
    "chlorophyll_mg_m3": {"unit": "mg/m³", "source": "noaa_coastwatch_chl",
                          "description": "Satellite chlorophyll-a, box mean per composite"},
    "chlorophyll_anomaly": {"unit": "mg/m³", "source": "noaa_coastwatch_chl (anomaly computed by THRESHOLD)",
                            "description": "Chlorophyll-a minus the same month in other years"},
    "co2_regional_ppm": {"unit": "ppm", "source": "noaa_gml_co2",
                         "description": "Mauna Loa daily mean CO2 on the same date (a global value, not regional)"},
    "conflict_index": {"unit": "0-1", "source": "gdelt_doc (computed by THRESHOLD)",
                       "description": "News-tone pressure proxy from GDELT average tone; not a measure of conflict"},
    "threshold_proximity_score": {"unit": "0-10", "source": "THRESHOLD",
                                  "description": "Daily threshold proximity score over the inputs measured (null when no regional input)"},
    "data_coverage": {"unit": "0-1", "source": "THRESHOLD",
                      "description": "Share of the score's input weight that was measured that day"},
    "scientific_event_flag": {"unit": "0/1", "source": "THRESHOLD",
                              "description": "1 when the bleaching alert level is 3 or more"},
    "active_situation_reports": {"unit": "count", "source": None,
                                 "description": "Situation reports (not filled by any current source)"},
    "source": {"unit": None, "source": None,
               "description": "Source that first wrote the row (other sources may add columns on the same date)"},
    "fetched_at": {"unit": "ISO 8601 UTC", "source": None, "description": "When that source was fetched"},
}

# Licence notes: only well-known facts; everything else points to the provider.
SOURCE_LICENCES: dict[str, str] = {
    "noaa_crw": "NOAA data is public domain (US government work); see provider terms for citation guidance",
    "noaa_gml_co2": "NOAA data is public domain (US government work); NOAA GML asks users to cite the data, see provider terms",
    "noaa_coastwatch_chl": "NOAA data is public domain (US government work); see provider terms",
    "open_meteo_marine": "Open-Meteo data is offered under CC BY 4.0 (attribution required); see provider terms",
    "gdelt_doc": "GDELT terms apply (free use with a citation of and link to the GDELT Project); see provider terms",
    "calcofi_bottle": "see provider terms",
}

FEATURE_SOURCES = ("noaa_crw", "open_meteo_marine", "noaa_coastwatch_chl", "calcofi_bottle", "noaa_gml_co2", "gdelt_doc")

NULL_NOTE = "Empty cells (CSV) and null values (JSON) mean the value was not measured. Nothing is filled in or interpolated."


def source_entries(db=None) -> list[dict]:
    from ingest.runner import SOURCE_INFO

    stored: dict[str, dict] = {}
    if db is not None:
        try:
            for r in db.execute(text("SELECT source, last_success, url FROM data_sources")).fetchall():
                stored[str(r[0]).split(":", 1)[-1]] = dict(r._mapping)
        except Exception:
            stored = {}
    out = []
    for key in FEATURE_SOURCES:
        info = SOURCE_INFO.get(key, {})
        out.append({
            "source": key,
            "name": info.get("name", key),
            "provider": info.get("provider"),
            "url": info.get("url"),
            "licence": SOURCE_LICENCES.get(key, "see provider terms"),
            "columns": sorted(c for c, meta in COLUMN_INFO.items() if meta.get("source") and key in str(meta["source"])),
            "last_success": (stored.get(key) or {}).get("last_success"),
        })
    return out


def export_meta(db, region: dict, columns: list[str], *, date_from: Optional[str], date_to: Optional[str],
                row_count: int, row_sources: list[str], generated_at: str) -> dict:
    return {
        "region": {"id": region["id"], "name": region["name"], "lat": region.get("lat"), "lon": region.get("lon"),
                   "primary_threat": region.get("primary_threat")},
        "generated_at": generated_at,
        "filters": {"from": date_from, "to": date_to},
        "rows": row_count,
        "nulls": NULL_NOTE,
        "row_sources": row_sources,
        "columns": [{"name": c, **COLUMN_INFO.get(c, {"unit": None, "source": None, "description": None})} for c in columns],
        "sources": source_entries(db),
        "method": "Scores are computed by THRESHOLD from the measured inputs (backend/score_pipeline.py); "
                  "derived columns are marked with source THRESHOLD.",
    }


def utc_now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def dumps(obj: Any) -> str:
    return json.dumps(obj, ensure_ascii=False, indent=2, default=str)


# ---------------------------------------------------------------------------
# Streaming zip
# ---------------------------------------------------------------------------
class ChunkSink:
    """Write-only file object for zipfile on an unseekable stream; read back with take()."""

    def __init__(self) -> None:
        self._chunks: list[bytes] = []

    def write(self, data: bytes) -> int:
        self._chunks.append(bytes(data))
        return len(data)

    def flush(self) -> None:  # zipfile calls this
        pass

    def take(self) -> bytes:
        out = b"".join(self._chunks)
        self._chunks.clear()
        return out
