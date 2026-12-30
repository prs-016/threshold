"""GDELT DOC 2.0 API: real news volume, tone and article lists per region.

Requests (documented in GDELT's DOC 2.0 API announcement; need a live check):
``/api/v2/doc/doc?query=<q>&mode=<mode>&format=json&timespan=3months``

- ``timelinevolraw``: ``{"timeline": [{"series": "Article Count", "data":
  [{"date": "20261101T000000Z", "value": 37, "norm": 98012}, ...]}]}``
  value = matching articles, norm = all articles GDELT monitored that step.
- ``timelinevol``: same shape, value = percent of all monitored articles.
- ``timelinetone``: same shape, value = average tone (about -10..+10).
- ``artlist``: ``{"articles": [{"url", "title", "seendate":
  "20261101T121500Z", "domain", "language", "sourcecountry", ...}]}``

GDELT answers some bad queries with HTTP 200 and a plain-text message, so a
body that is not JSON raises SourceError. Timeline points are summed (counts)
or averaged (tone, intensity) per UTC day whatever the step size.

The tone series feeds conflict_index as a PROXY for negative media pressure
(score_pipeline.tone_to_conflict_index). It is not a conflict measurement.
"""
from __future__ import annotations

import hashlib
import json
from typing import Any

import httpx

from .common import SourceError, to_float
from .config import GDELT_DOC_URL, GDELT_TIMESPAN

SOURCE = "gdelt_doc"
TIMELINE_MODES = ("timelinevolraw", "timelinetone")


def request_params(query: str, mode: str) -> dict[str, Any]:
    params: dict[str, Any] = {"query": query, "mode": mode, "format": "json", "timespan": GDELT_TIMESPAN}
    if mode == "artlist":
        params.update(query=f"{query} sourcelang:english", maxrecords=15, sort="DateDesc")
    return params


# GDELT answers HTTP 429 when requests come too fast (shared CI and cloud IPs
# hit this often). Back off and retry a few times before giving up.
RETRY_WAITS_S = (10.0, 20.0, 40.0)


def fetch(client: httpx.Client, query: str, mode: str, sleep=None) -> Any:
    import time

    sleep = sleep or time.sleep
    response = client.get(GDELT_DOC_URL, params=request_params(query, mode))
    for wait in RETRY_WAITS_S:
        if response.status_code != 429:
            break
        sleep(wait)
        response = client.get(GDELT_DOC_URL, params=request_params(query, mode))
    response.raise_for_status()
    body = response.text.strip()
    if not body:
        return {}
    try:
        return json.loads(body)
    except ValueError as exc:
        raise SourceError(f"GDELT {mode}: non-JSON answer: {body[:120]!r}") from exc


def _day(stamp: str) -> str | None:
    s = str(stamp)
    if len(s) >= 8 and s[:8].isdigit():
        return f"{s[:4]}-{s[4:6]}-{s[6:8]}"
    return None


def parse_timeline(payload: Any, region_id: str, mode: str) -> list[dict]:
    """Daily rows with article_count/total_articles, volume_intensity or avg_tone."""
    if not isinstance(payload, dict):
        raise SourceError(f"GDELT {mode}: unexpected payload")
    timeline = payload.get("timeline") or []
    if not timeline:
        return []  # no matching articles in the window
    data = timeline[0].get("data") or []
    sums: dict[str, dict[str, float]] = {}
    counts: dict[str, int] = {}
    for point in data:
        day = _day(point.get("date", ""))
        value = to_float(point.get("value"))
        if day is None or value is None:
            continue
        acc = sums.setdefault(day, {"value": 0.0, "norm": 0.0})
        acc["value"] += value
        norm = to_float(point.get("norm"))
        if norm is not None:
            acc["norm"] += norm
        counts[day] = counts.get(day, 0) + 1
    rows = []
    for day in sorted(sums):
        acc, n = sums[day], counts[day]
        row: dict[str, Any] = {"region_id": region_id, "date": day}
        if mode == "timelinevolraw":
            row["article_count"] = acc["value"]
            row["total_articles"] = acc["norm"] or None
        elif mode == "timelinevol":
            row["volume_intensity"] = round(acc["value"] / n, 6)
        elif mode == "timelinetone":
            row["avg_tone"] = round(acc["value"] / n, 4)
        else:
            raise ValueError(f"unknown timeline mode {mode}")
        rows.append(row)
    return rows


def parse_artlist(payload: Any, region_id: str) -> list[dict]:
    if not isinstance(payload, dict):
        raise SourceError("GDELT artlist: unexpected payload")
    out = []
    for art in payload.get("articles") or []:
        url = str(art.get("url") or "").strip()
        title = " ".join(str(art.get("title") or "").split())[:300]
        day = _day(art.get("seendate", ""))
        if not url.startswith(("https://", "http://")) or not title or day is None:
            continue
        out.append({
            "id": "gdelt_" + hashlib.sha1(f"{region_id}|{url}".encode()).hexdigest()[:16],
            "region_id": region_id,
            "title": title,
            "url": url,
            "date": day,
            "domain": str(art.get("domain") or "").strip()[:120] or "unknown",
            "language": art.get("language"),
            "sourcecountry": art.get("sourcecountry"),
        })
    return out


def merge_daily(*series: list[dict]) -> list[dict]:
    """Merge per-mode daily rows into one row per (region, date)."""
    merged: dict[tuple[str, str], dict] = {}
    for rows in series:
        for r in rows:
            key = (r["region_id"], r["date"])
            merged.setdefault(key, {"region_id": r["region_id"], "date": r["date"]}).update(
                {k: v for k, v in r.items() if k not in ("region_id", "date")}
            )
    return [merged[k] for k in sorted(merged)]
