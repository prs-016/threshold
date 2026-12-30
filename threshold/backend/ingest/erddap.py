"""Helpers for NOAA ERDDAP servers (griddap and tabledap ``.csv`` answers).

ERDDAP's ``.csv`` file type (documented at
https://coastwatch.pfeg.noaa.gov/erddap/griddap/documentation.html and
.../tabledap/documentation.html) is: one header row of variable names, one
row of units, then data rows. Missing values are ``NaN`` (or empty). Times
are ISO 8601 UTC, e.g. ``2024-01-16T00:00:00Z``. A query that matches no
data answers HTTP 404 with a body that contains "no matching results".
"""
from __future__ import annotations

import csv
import io
import re
from datetime import date
from typing import Optional
from urllib.parse import quote

from .common import SourceError

# Characters kept as-is in an ERDDAP query; brackets, comparison operators
# and spaces are percent-encoded as the ERDDAP docs ask.
_SAFE = "&=,():/-_.!~*'"


def encode_query(query: str) -> str:
    return quote(query, safe=_SAFE)


def no_matching_results(body: str) -> bool:
    return "no matching results" in (body or "").lower()


def _norm(name: str) -> str:
    return re.sub(r"[^a-z0-9]", "", (name or "").lower())


def read_csv(content: str, label: str) -> tuple[list[str], list[list[str]]]:
    """(normalised header, data rows). Skips ERDDAP's units row.

    Raises SourceError for an HTML page, an ERDDAP error text or an empty table.
    """
    text = (content or "").lstrip("\ufeff")
    head = text.lstrip()[:200].lower()
    if not text.strip() or head.startswith("<") or head.startswith("error"):
        raise SourceError(f"{label}: not an ERDDAP CSV table ({head[:80]!r})")
    rows = list(csv.reader(io.StringIO(text)))
    rows = [r for r in rows if r and any(cell.strip() for cell in r)]
    if not rows:
        raise SourceError(f"{label}: empty response")
    header = [_norm(h) for h in rows[0]]
    body = rows[1:]
    # Units row: its time cell is "UTC" (or the row has no number at all).
    if body and (body[0][0].strip().upper() == "UTC" or not any(_looks_numeric(c) for c in body[0])):
        body = body[1:]
    return header, body


def _looks_numeric(cell: str) -> bool:
    try:
        float(cell)
        return True
    except (TypeError, ValueError):
        return False


def column(header: list[str], aliases: tuple[str, ...]) -> Optional[int]:
    for alias in aliases:
        key = _norm(alias)
        if key in header:
            return header.index(key)
    return None


def parse_day(value: str) -> Optional[date]:
    value = (value or "").strip()
    if len(value) < 10:
        return None
    try:
        return date.fromisoformat(value[:10])
    except ValueError:
        return None
