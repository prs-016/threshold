from __future__ import annotations

from typing import Optional
from pydantic import BaseModel, Field

from ._types import DateStr


class FundingGapItem(BaseModel):
    region_id: str
    name: str
    threshold_score: Optional[float] = None
    funding_gap: Optional[float] = None
    threat_type: str
    population_affected: Optional[int] = None
    attention_gap: Optional[float] = None
    coverage_ratio: float
    primary_driver: Optional[str] = None
    data_coverage: Optional[float] = None


class FundingRoundSummary(BaseModel):
    id: str
    region_id: str
    region_name: str
    title: str
    target_amount: float
    raised_amount: float
    status: str
    deadline: DateStr
    cost_multiplier: Optional[float] = None
    threat_type: str
    partner_ein: Optional[str] = None
    partner_name: Optional[str] = None


class FundingRoundDetail(FundingRoundSummary):
    remaining_gap: float


class ContributionRequest(BaseModel):
    amount_usd: float = Field(gt=0, examples=[50])
    donor_email: Optional[str] = Field(default=None, max_length=254, examples=["donor@example.com"])


class ContributionResponse(BaseModel):
    status: str = Field(description="demo_pledge (no money moved) or requires_payment (confirm client_secret with Stripe.js)")
    mode: str = Field(description="demo or stripe_test")
    contribution_id: str
    round_id: str
    amount_usd: float
    stripe_payment_intent: str
    stripe_status: str
    client_secret: Optional[str] = None
    publishable_key: Optional[str] = None
    blockchain_hash: Optional[str] = None
    blockchain_status: str
    on_chain: bool = False
    explorer_url: Optional[str] = None
    record_type: Optional[str] = Field(
        default=None, description='"program", "memo" or "mock"; null while a Stripe payment is pending'
    )
    raised_amount: float


class FundingImpactItem(BaseModel):
    case_id: str
    region_id: str
    event_name: str
    prevention_cost: Optional[float] = None
    recovery_cost: Optional[float] = None
    cost_multiplier: Optional[float] = None
    source_url: Optional[str] = None


class FundingRoundCreateRequest(BaseModel):
    region_id: str
    title: str = Field(min_length=3, max_length=200)
    target_amount: float = Field(gt=0, le=1_000_000_000)
    deadline: str
    partner_ein: Optional[str] = None
