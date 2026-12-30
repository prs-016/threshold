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

SCORE_SOURCE = "Demo placeholder score (not a Charity Navigator rating)"


def _registry_rows(db: Session, region_id: Optional[str], min_score: float) -> list[CharitySummary]:
    rows = db.execute(
        text(
            """
            SELECT ein, name, overall_score, region_id, active_regions
            FROM charity_registry
            WHERE overall_score >= :min_score
            ORDER BY overall_score DESC, name ASC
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
        out.append(
            CharitySummary(
                ein=m["ein"],
                name=m["name"],
                overall_score=m["overall_score"],
                region_id=m["region_id"],
                source="registry",
                verified=True,
                score_source=SCORE_SOURCE,
            )
        )
    return out


@router.get("/", response_model=list[CharitySummary], include_in_schema=False)
@router.get(
    "",
    response_model=list[CharitySummary],
    summary="List charities: the local registry first, then live suggestions when Gemini/Openmart are configured",
)
async def get_charities(
    region_id: Optional[str] = Query(default=None),
    min_score: float = Query(default=0.0, ge=0.0, le=100.0),
    db: Session = Depends(get_db),
) -> list[CharitySummary]:
    results = _registry_rows(db, region_id, min_score)

    # Live discovery only adds unscored, unverified leads, so skip it when a
    # minimum score is requested.
    if min_score <= 0:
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
    row = db.execute(
        text("SELECT * FROM charity_registry WHERE ein = :ein"),
        {"ein": ein},
    ).fetchone()
    if row is None:
        raise HTTPException(status_code=404, detail="Charity not found")
    data = dict(row._mapping)
    data["source"] = "registry"
    data["verified"] = True
    data["score_source"] = SCORE_SOURCE
    data["active_regions"] = [part for part in (data.get("active_regions") or "").split(",") if part]
    data["eligible_for_disbursement"] = (
        (data.get("overall_score") or 0) >= 75 and (data.get("accountability_score") or 0) >= 80
    )
    return CharityDetail(**data)
