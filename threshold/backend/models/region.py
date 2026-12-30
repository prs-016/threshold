from __future__ import annotations

from typing import Optional
from pydantic import BaseModel, Field

from ._types import DateStr, OptionalDateStr


class HealthResponse(BaseModel):
    status: str = Field(examples=["ok"])
    db_connected: bool = Field(examples=[True])
    models_loaded: bool = Field(examples=[True])
    last_data_refresh: Optional[str] = Field(default=None, examples=["2026-04-18T20:10:00Z"])
    database: str = Field(default="sqlite", examples=["sqlite"])
    data_mode: Optional[str] = Field(
        default=None,
        description='"live" (ingested within INGEST_STALE_HOURS), "stale" (older) or "empty" (nothing ingested yet)',
        examples=["live"],
    )


class RegionSummary(BaseModel):
    id: str
    name: str
    lat: float
    lon: float
    threshold_proximity_score: Optional[float] = Field(default=None, description="null when the region has no measured data")
    days_to_threshold: Optional[int] = None
    funding_gap: Optional[float] = None
    primary_threat: str
    alert_level: str = Field(description='critical | high | watch | normal | no_data')
    population_affected: Optional[int] = None
    primary_driver: Optional[str] = None
    data_coverage: Optional[float] = Field(
        default=None, description="0-1 share of the score's weight backed by measured inputs (null = no score)"
    )
    data_as_of: OptionalDateStr = None


class RegionDetail(RegionSummary):
    trend_summary: Optional[str] = None
    latest_sst_c: Optional[float] = None
    latest_sst_anomaly: Optional[float] = None
    latest_o2_current: Optional[float] = None
    latest_chlorophyll_anomaly: Optional[float] = None
    active_situation_reports: Optional[int] = None
    latest_co2_ppm: Optional[float] = None
    latest_dhw: Optional[float] = None
    latest_bleaching_alert: Optional[float] = None
    latest_nitrate_anomaly: Optional[float] = None
    latest_hotspot: Optional[float] = None
    latest_conflict_index: Optional[float] = Field(default=None, description="GDELT news-tone proxy, 0-1")
    data_source: Optional[str] = None
    fetched_at: Optional[str] = None


class TrajectoryPoint(BaseModel):
    date: DateStr
    predicted_score: float
    confidence_low: float
    confidence_high: float


class RegionTrajectory(BaseModel):
    region_id: str
    days_to_threshold: Optional[int] = None
    crossing_date: OptionalDateStr = None
    confidence_interval_low: Optional[int] = None
    confidence_interval_high: Optional[int] = None
    primary_driver: Optional[str] = None
    trajectory: list[TrajectoryPoint] = []


class StressSignalPoint(BaseModel):
    date: DateStr
    sst_anomaly: Optional[float] = None
    o2_current: Optional[float] = None
    chlorophyll_anomaly: Optional[float] = None
    co2_regional_ppm: Optional[float] = None
    nitrate_anomaly: Optional[float] = None
    threshold_proximity_score: Optional[float] = None
    scientific_event_flag: bool = False
    active_situation_reports: Optional[int] = None
    dhw_current: Optional[float] = None
    bleaching_alert_level: Optional[float] = None
    sst_c: Optional[float] = None
    hotspot: Optional[float] = None
    conflict_index: Optional[float] = None
    data_coverage: Optional[float] = None
    source: Optional[str] = None
    chlorophyll_mg_m3: Optional[float] = None
    o2_ml_l: Optional[float] = None
    nitrate_umol_l: Optional[float] = None


class TriageItem(BaseModel):
    id: str
    name: str
    current_score: Optional[float] = None
    days_to_threshold: Optional[int] = None
    funding_gap: Optional[float] = None
    threat_type: str
    population_affected: Optional[int] = None
    impact_value: Optional[float] = Field(default=None, description="funding_gap / population_affected; null without population data")
    primary_driver: Optional[str] = None
    alert_level: Optional[str] = None
    data_coverage: Optional[float] = None


class ScoreComponent(BaseModel):
    key: str
    label: str
    value: Optional[float] = None
    detail: str


class RegionScore(BaseModel):
    region_id: str
    threshold_proximity_score: Optional[float] = None
    method: str = Field(description="threshold_net when the PyTorch model ran, otherwise heuristic")
    method_note: Optional[str] = Field(default=None, description="Why ThresholdNet was not used, or why there is no score")
    model_available: bool
    as_of: Optional[DateStr] = None
    window_days: int
    alert_level: str
    data_coverage: float = Field(default=0.0, description="0-1 share of the score's weight backed by measured inputs")
    missing_inputs: list[str] = []
    inputs_as_of: dict[str, str] = Field(
        default_factory=dict,
        description="Date each sparse input (o2_current, nitrate_anomaly, chlorophyll_anomaly) was measured",
    )
    components: list[ScoreComponent] = []
    data_attestation: Optional[dict] = Field(
        default=None,
        description="The data attestation run the score's inputs came from (run id, run root, devnet link); "
        "null when the inputs were not attested (for example loaded from a snapshot)",
    )


class RegionWidgetSummary(BaseModel):
    """Exactly the fields the embeddable widget shows. Public, read-only, cacheable."""

    id: str
    name: str
    threshold_proximity_score: Optional[float] = Field(default=None, description="null when the region has no measured data")
    alert_level: str = Field(description='critical | high | watch | normal | no_data')
    data_coverage: Optional[float] = Field(default=None, description="0-1 share of the score backed by measured inputs")
    data_as_of: OptionalDateStr = None
