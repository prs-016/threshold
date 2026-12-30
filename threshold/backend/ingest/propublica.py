"""ProPublica Nonprofit Explorer API v2: verify a charity's EIN.

Request (documented at https://projects.propublica.org/nonprofits/api; needs
a live check): ``/nonprofits/api/v2/organizations/<9-digit EIN>.json``.
Response JSON: ``{"organization": {"ein": 521693387, "strein": "52-1693387",
"name": "...", "city": "...", "state": "DC", "ruling_date": "...",
"subsection_code": 3, "revenue_amount": ...}, "filings_with_data":
[{"tax_prd_yr": 2023, "totrevenue": ...}, ...]}``. Unknown EINs answer 404.

ruling_date has appeared both as "YYYY-MM-DD" and "YYYYMM"; the year is the
first four digits either way. Latest revenue comes from the newest filing
with data, else organization.revenue_amount (year unknown then).
"""
from __future__ import annotations

import re
from typing import Any, Optional

import httpx

from .common import SourceError, to_float
from .config import PROPUBLICA_ORG_URL

SOURCE = "propublica_nonprofits"

_STOPWORDS = {"inc", "incorporated", "the", "of", "fund", "foundation", "corp", "corporation", "co", "and", "national", "usa", "us"}


def ein_digits(ein: str) -> str:
    digits = re.sub(r"\D", "", ein or "")
    if len(digits) != 9:
        raise ValueError(f"EIN must have 9 digits: {ein!r}")
    return digits


def org_url(ein: str) -> str:
    return PROPUBLICA_ORG_URL.format(ein=ein_digits(ein))


def fetch(client: httpx.Client, ein: str) -> Optional[dict]:
    """The JSON payload, or None when ProPublica has no such EIN (404)."""
    response = client.get(org_url(ein))
    if response.status_code == 404:
        return None
    response.raise_for_status()
    return response.json()


def _name_tokens(name: str) -> set[str]:
    return {t for t in re.findall(r"[a-z0-9]+", name.lower()) if t not in _STOPWORDS}


def names_match(ours: str, theirs: str) -> bool:
    """True when most of our display name's significant words appear in the IRS name."""
    a, b = _name_tokens(ours), _name_tokens(theirs)
    if not a or not b:
        return False
    return len(a & b) / len(a) >= 0.5


def parse(payload: Any, ein: str) -> dict:
    if not isinstance(payload, dict) or not isinstance(payload.get("organization"), dict):
        raise SourceError(f"ProPublica {ein}: no organization in response")
    org = payload["organization"]
    returned = re.sub(r"\D", "", str(org.get("strein") or org.get("ein") or "")).zfill(9)
    if returned != ein_digits(ein):
        raise SourceError(f"ProPublica {ein}: response is for EIN {returned}")
    ruling = str(org.get("ruling_date") or "")
    ruling_year = int(ruling[:4]) if ruling[:4].isdigit() else None
    revenue, revenue_year = None, None
    filings = [f for f in payload.get("filings_with_data") or [] if isinstance(f, dict)]
    filings.sort(key=lambda f: (f.get("tax_prd_yr") or 0, f.get("tax_prd") or 0), reverse=True)
    for filing in filings:
        value = to_float(filing.get("totrevenue"))
        if value is not None:
            revenue = value
            year = filing.get("tax_prd_yr")
            revenue_year = int(year) if str(year).isdigit() else None
            break
    if revenue is None:
        revenue = to_float(org.get("revenue_amount"))
    subsection = org.get("subsection_code", org.get("subseccd"))
    return {
        "ein": ein,
        "verified_name": str(org.get("name") or "").strip() or None,
        "city": (str(org.get("city") or "").strip().title() or None),
        "state": (str(org.get("state") or "").strip().upper() or None),
        "ruling_year": ruling_year,
        "latest_revenue": revenue,
        "latest_revenue_year": revenue_year,
        "subsection_code": int(subsection) if str(subsection).isdigit() else None,
    }


def parse_ntee(payload: Any) -> Optional[str]:
    """organization.ntee_code (e.g. "C32"), or None when ProPublica gives none."""
    org = payload.get("organization") if isinstance(payload, dict) else None
    if not isinstance(org, dict):
        return None
    code = str(org.get("ntee_code") or "").strip().upper()
    return code[:10] or None
