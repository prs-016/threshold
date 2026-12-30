from __future__ import annotations

from typing import Optional
from pydantic import BaseModel, Field

from ._types import DateStr, OptionalDateStr


class CounterfactualTimelinePoint(BaseModel):
    date: DateStr
    event: str
    score: Optional[float] = None


class CounterfactualCaseSummary(BaseModel):
    case_id: str
    region_id: str
    event_name: str
    year_crossed: Optional[int] = None
    # null until a sourced figure (with source_url) is added
    prevention_cost: Optional[float] = None
    recovery_cost: Optional[float] = None
    cost_multiplier: Optional[float] = None
    source_url: Optional[str] = None


class CounterfactualCaseDetail(CounterfactualCaseSummary):
    early_warning_date: OptionalDateStr = None
    threshold_crossed_date: OptionalDateStr = None
    data_source: Optional[str] = None
    timeline: list[CounterfactualTimelinePoint] = []


class CounterfactualEstimate(BaseModel):
    region_id: str
    region_name: str
    available: bool = Field(description="false when no sourced case costs exist for this region")
    note: Optional[str] = None
    prevention_cost_usd: Optional[float] = None
    recovery_cost_usd: Optional[float] = None
    cost_multiplier: Optional[float] = None
    optimal_intervention_type: Optional[str] = None
    prevention_breakdown: dict[str, float] = {}
    recovery_breakdown: dict[str, float] = {}
    source_url: Optional[str] = None
