from __future__ import annotations

from typing import Optional

from pydantic import BaseModel, Field


class BriefFact(BaseModel):
    id: str = Field(examples=["dhw"])
    label: str = Field(examples=["Degree Heating Weeks"])
    display: str = Field(examples=["4.1 °C-weeks on 2026-12-27"])
    value: Optional[float] = None
    date: Optional[str] = None
    source: Optional[str] = None
    url: Optional[str] = Field(default=None, description="http(s) link for a GDELT headline")


class BriefSentence(BaseModel):
    text: str
    cites: list[str] = Field(description="Ids of the facts this sentence uses")


class RegionBrief(BaseModel):
    region_id: str
    region_name: str
    iso_week: str = Field(examples=["2026-W52"])
    week_start: str = Field(examples=["2026-12-21"])
    week_end: str = Field(examples=["2026-12-27"])
    text: str
    method: str = Field(description='"gemini" or "template"', examples=["template"])
    model: Optional[str] = None
    note: Optional[str] = Field(
        default=None,
        description='Why the template was used ("no_gemini_key", "gemini_failed", "gemini_output_rejected") '
        "and how many model sentences were dropped",
    )
    created_at: str
    sentences: list[BriefSentence]
    facts: list[BriefFact]
    not_measured: list[str]


class RegionLatestBrief(BaseModel):
    region_id: str
    region_name: str
    brief: Optional[RegionBrief] = Field(default=None, description="null until a brief is stored for the region")


class GenerateBriefsResponse(BaseModel):
    iso_week: str
    force: bool
    generated: list[dict]
    skipped: list[str]
    email: dict
