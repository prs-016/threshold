from __future__ import annotations

from typing import Optional
from pydantic import BaseModel


class CharitySummary(BaseModel):
    ein: Optional[str] = None
    name: str
    overall_score: Optional[float] = None
    region_id: Optional[str] = None
    focus: Optional[str] = None
    url: Optional[str] = None
    source: str = "registry"
    verified: bool = False
    score_source: Optional[str] = None
    # From ProPublica Nonprofit Explorer (IRS data) once the EIN is verified.
    verified_name: Optional[str] = None
    city: Optional[str] = None
    state: Optional[str] = None
    ruling_year: Optional[int] = None
    latest_revenue: Optional[float] = None
    latest_revenue_year: Optional[int] = None
    verified_at: Optional[str] = None
    verification_url: Optional[str] = None


class CharityDetail(CharitySummary):
    financial_score: Optional[float] = None
    accountability_score: Optional[float] = None
    program_expense_ratio: Optional[float] = None
    active_regions: list[str] = []
    subsection_code: Optional[int] = None
    eligible_for_disbursement: bool
