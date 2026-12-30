from __future__ import annotations

import asyncio
import logging
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import text
from sqlalchemy.orm import Session

from database import get_db
from models.charity import CharityDetail, CharitySummary
from services.gemini_service import search_charities
from services.openmart_service import search_nonprofits


logger = logging.getLogger(__name__)
router = APIRouter()

VERIFICATION_SOURCE = "ProPublica Nonprofit Explorer (IRS data)"
_VERIFIED_COLUMNS = """
    ein, name, overall_score, region_id, active_regions, verified_name, city, state, ruling_year,
    latest_revenue, latest_revenue_year, fetched_at
"""


def _verification_url(ein: str) -> str:
    return f"https://projects.propublica.org/nonprofits/organizations/{''.join(ch for ch in ein if ch.isdigit())}"


def _verified_fields(m) -> dict:
    return {
        "ein": m["ein"],
        "name": m["name"],
        "overall_score": m["overall_score"],
        "region_id": m["region_id"],
        "source": "registry",
        "verified": True,
        "score_source": None,
        "verified_name": m["verified_name"],
        "city": m["city"],
        "state": m["state"],
        "ruling_year": m["ruling_year"],
        "latest_revenue": m["latest_revenue"],
        "latest_revenue_year": m["latest_revenue_year"],
        "verified_at": m["fetched_at"],
        "verification_url": _verification_url(m["ein"]),
    }


def _registry_rows(db: Session, region_id: Optional[str], min_score: float) -> list[CharitySummary]:
    """Registry charities whose EIN ProPublica has verified. Unverified ones are hidden.

    No ratings are stored (overall_score is NULL unless a sourced rating is
    added), so min_score > 0 only keeps charities that have one.
    """
    rows = db.execute(
        text(
            f"""
            SELECT {_VERIFIED_COLUMNS}
            FROM charity_registry
            WHERE verified = 1 AND (:min_score <= 0 OR overall_score >= :min_score)
            ORDER BY (overall_score IS NULL), overall_score DESC, name ASC
            """
        ),
        {"min_score": min_score},
    ).fetchall()
    out = []
    for row in rows:
        m = row._mapping
        active = [part.strip() for part in (m["active_regions"] or "").split(",") if part.strip()]
        if region_id and region_id != m["region_id"] and region_id not in active and "global" not in active:
            continue
        out.append(CharitySummary(**_verified_fields(m)))
    return out


@router.get("/", response_model=list[CharitySummary], include_in_schema=False)
@router.get(
    "",
    response_model=list[CharitySummary],
    summary="List EIN-verified charities; unverified AI/Openmart leads only with include_leads=true",
)
async def get_charities(
    region_id: Optional[str] = Query(default=None),
    min_score: float = Query(default=0.0, ge=0.0, le=100.0),
    include_leads: bool = Query(default=False, description="Append unverified live suggestions (no EIN)"),
    db: Session = Depends(get_db),
) -> list[CharitySummary]:
    results = _registry_rows(db, region_id, min_score)

    # Live discovery only adds unscored, unverified leads: off unless asked for,
    # and skipped when a minimum score is requested.
    if include_leads and min_score <= 0:
        region_name, disaster_type = "Global coastal communities", "ocean and coastal disaster"
        if region_id:
            row = db.execute(
                text("SELECT name, primary_threat FROM regions WHERE id = :rid"), {"rid": region_id}
            ).fetchone()
            if row:
                region_name, disaster_type = row[0], row[1]
        found = await asyncio.gather(
            search_charities(region_name, disaster_type),
            search_nonprofits(region_name, disaster_type),
            return_exceptions=True,
        )
        seen = {c.name.lower() for c in results}
        for batch in found:
            if isinstance(batch, Exception) or not batch:
                continue
            for item in batch:
                name = str(item.get("name") or "").strip()
                if not name or name.lower() in seen:
                    continue
                seen.add(name.lower())
                results.append(
                    CharitySummary(
                        name=name,
                        url=item.get("url"),
                        focus=item.get("focus"),
                        region_id=region_id,
                        source=item.get("source", "live"),
                        verified=False,
                    )
                )
    return results


@router.get(
    "/{ein}",
    response_model=CharityDetail,
    summary="Get one charity profile",
)
def get_charity(ein: str, db: Session = Depends(get_db)) -> CharityDetail:
    """Only charities whose EIN ProPublica verified; others answer 404."""
    row = db.execute(
        text(
            f"SELECT {_VERIFIED_COLUMNS}, financial_score, accountability_score, program_expense_ratio, subsection_code "
            "FROM charity_registry WHERE ein = :ein AND verified = 1"
        ),
        {"ein": ein},
    ).fetchone()
    if row is None:
        raise HTTPException(status_code=404, detail="Charity not found or not verified")
    m = row._mapping
    return CharityDetail(
        **_verified_fields(m),
        financial_score=m["financial_score"],
        accountability_score=m["accountability_score"],
        program_expense_ratio=m["program_expense_ratio"],
        subsection_code=m["subsection_code"],
        active_regions=[part for part in (m["active_regions"] or "").split(",") if part],
        # Verified EIN and IRS 501(c)(3) status (subsection 3).
        eligible_for_disbursement=m["subsection_code"] == 3,
    )
