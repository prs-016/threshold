"""Response and request models for the public impact page (/api/v1/impact)."""
from __future__ import annotations

from typing import Literal, Optional

from pydantic import BaseModel, Field, model_validator

from ._types import OptionalDateStr
from .transaction import LedgerRecord

ImpactSource = Literal["chain", "database", "unavailable"]


class ChainRoundInfo(BaseModel):
    program_id: str
    authority: str
    round_pda: str
    explorer_url: Optional[str] = None
    # On-chain values that have no database twin.
    status: Optional[str] = None
    region_id: Optional[str] = None
    raised_amount_cents: Optional[int] = None
    target_amount_cents: Optional[int] = None
    deadline_unix: Optional[int] = None
    fetched_at: Optional[str] = None
    cached: bool = False


class TrancheStep(BaseModel):
    index: int  # 1, 2, 3 (the program's 0, 1, 2)
    percentage: int
    released: bool
    amount_usd: Optional[float] = None
    tx_hash: Optional[str] = None
    explorer_url: Optional[str] = None
    record_type: Optional[str] = None
    timestamp: OptionalDateStr = None


class ProgressReportEntry(BaseModel):
    report_number: Optional[int] = None
    report_hash: Optional[str] = None
    report_url: Optional[str] = None
    tx_hash: Optional[str] = None
    explorer_url: Optional[str] = None
    record_type: Optional[str] = None
    on_chain: bool = False
    # "app": submitted through POST .../progress-report. "chain": counted by the
    # program with no app record (e.g. filed automatically before a tranche).
    origin: str = "app"
    created_at: OptionalDateStr = None


class ProgressReports(BaseModel):
    count: int = 0
    latest_hash: Optional[str] = None
    reports: list[ProgressReportEntry] = Field(default_factory=list)


class ImpactScores(BaseModel):
    recorded: bool = False
    pre_score: Optional[int] = None
    post_score: Optional[int] = None
    change: Optional[int] = None
    verified_on_chain: bool = False
    tx_hash: Optional[str] = None
    explorer_url: Optional[str] = None
    record_type: Optional[str] = None
    recorded_at: OptionalDateStr = None


class ImpactRound(BaseModel):
    round_id: str
    title: str
    region_id: str
    region_name: Optional[str] = None
    db_status: str
    status: str
    source: ImpactSource
    note: Optional[str] = None
    raised_usd: float
    target_usd: float
    progress_pct: Optional[float] = None
    deadline: OptionalDateStr = None
    charity_wallets: list[str] = Field(default_factory=list)
    tranches: list[TrancheStep]
    progress_reports: ProgressReports
    impact: ImpactScores
    chain: Optional[ChainRoundInfo] = None
    ledger_count: int = 0
    ledger: Optional[list[LedgerRecord]] = None


class ImpactRoundList(BaseModel):
    network: str
    chain_configured: bool
    program_id: Optional[str] = None
    authority: Optional[str] = None
    note: Optional[str] = None
    rounds: list[ImpactRound]


class ProgressReportRequest(BaseModel):
    report_hash: Optional[str] = Field(default=None, max_length=64)
    report_url: Optional[str] = Field(default=None, max_length=500)

    @model_validator(mode="after")
    def _one_given(self) -> "ProgressReportRequest":
        if not (self.report_hash or self.report_url):
            raise ValueError("Give report_hash or report_url")
        return self


class ImpactScoreRequest(BaseModel):
    pre_score: int = Field(ge=0, le=100)
    post_score: int = Field(ge=0, le=100)


class ImpactWriteResponse(BaseModel):
    status: str
    round_id: str
    kind: str
    tx_hash: str
    blockchain_status: str
    on_chain: bool
    record_type: str
    explorer_url: Optional[str] = None
    fallback_reason: Optional[str] = None
    report_number: Optional[int] = None
    report_hash: Optional[str] = None
    report_url: Optional[str] = None
    pre_score: Optional[int] = None
    post_score: Optional[int] = None
