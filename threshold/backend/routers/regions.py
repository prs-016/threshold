from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Response
from sqlalchemy import text
from sqlalchemy.orm import Session

from database import get_db
from models.region import (
    RegionDetail,
    RegionScore,
    RegionSummary,
    RegionTrajectory,
    RegionWidgetSummary,
    StressSignalPoint,
)
from services.ml_service import model_registry


router = APIRouter()


_SUMMARY_COLUMNS = """
    id, name, lat, lon, current_score, days_to_threshold, funding_gap, primary_threat, alert_level,
    population_affected, primary_driver, data_coverage, data_as_of
"""


def _summary_fields(row) -> dict:
    m = row._mapping
    return {
        "id": m["id"],
        "name": m["name"],
        "lat": m["lat"],
        "lon": m["lon"],
        "threshold_proximity_score": m["current_score"],
        "days_to_threshold": m["days_to_threshold"],
        "funding_gap": m["funding_gap"],
        "primary_threat": m["primary_threat"],
        "alert_level": m["alert_level"],
        "population_affected": m["population_affected"],
        "primary_driver": m["primary_driver"],
        "data_coverage": m["data_coverage"],
        "data_as_of": m["data_as_of"],
    }


@router.get("/", response_model=list[RegionSummary], include_in_schema=False)
@router.get(
    "",
    response_model=list[RegionSummary],
    summary="List regions (scores are null until measured data exists)",
)
def get_all_regions(db: Session = Depends(get_db)) -> list[RegionSummary]:
    rows = db.execute(
        text(
            f"""
            SELECT {_SUMMARY_COLUMNS}
            FROM regions
            ORDER BY (current_score IS NULL), current_score DESC, (days_to_threshold IS NULL), days_to_threshold ASC, name
            """
        )
    ).fetchall()
    return [RegionSummary(**_summary_fields(row)) for row in rows]


@router.get(
    "/bio-overlay",
    summary="Latest measured ocean readings per region for the globe overlay",
)
def get_bio_overlay(db: Session = Depends(get_db)):
    """One point per region at its centre with the latest stored readings.

    Values are null where no source measures them on the region's latest
    row (dissolved oxygen and chlorophyll are measured on cruise and
    composite dates only). Regions with no feature rows are left out.
    """
    rows = db.execute(
        text("""
            SELECT r.id, r.name, r.lat, r.lon, rf.date, rf.chlorophyll_anomaly, rf.o2_current,
                   rf.sst_anomaly, rf.sst_c, rf.dhw_current
            FROM regions r
            JOIN region_features rf ON rf.region_id = r.id
            WHERE rf.date = (
                SELECT MAX(rf2.date) FROM region_features rf2 WHERE rf2.region_id = r.id
            )
            ORDER BY r.id
        """)
    ).fetchall()
    return [
        {
            "lat": float(m["lat"]),
            "lng": float(m["lon"]),
            "date": str(m["date"]),
            "chlorophyll_anomaly": m["chlorophyll_anomaly"],
            "o2_current": m["o2_current"],
            "sst_anomaly": m["sst_anomaly"],
            "sst_c": m["sst_c"],
            "dhw_current": m["dhw_current"],
            "region_id": m["id"],
            "region_name": m["name"],
        }
        for m in (row._mapping for row in rows)
    ]


@router.get(
    "/{region_id}",
    response_model=RegionDetail,
    summary="Get one region brief",
)
def get_region(region_id: str, db: Session = Depends(get_db)) -> RegionDetail:
    region = db.execute(
        text(f"SELECT {_SUMMARY_COLUMNS}, trend_summary FROM regions WHERE id = :region_id"),
        {"region_id": region_id},
    ).fetchone()
    if region is None:
        raise HTTPException(status_code=404, detail="Region not found")

    latest_feature = db.execute(
        text(
            """
            SELECT sst_c, sst_anomaly, o2_current, chlorophyll_anomaly, active_situation_reports,
                   co2_regional_ppm, dhw_current, bleaching_alert_level, nitrate_anomaly, hotspot,
                   conflict_index, source, fetched_at
            FROM region_features
            WHERE region_id = :region_id
            ORDER BY date DESC
            LIMIT 1
            """
        ),
        {"region_id": region_id},
    ).fetchone()
    f = dict(latest_feature._mapping) if latest_feature is not None else {}
    return RegionDetail(
        **_summary_fields(region),
        trend_summary=region._mapping["trend_summary"],
        latest_sst_c=f.get("sst_c"),
        latest_sst_anomaly=f.get("sst_anomaly"),
        latest_o2_current=f.get("o2_current"),
        latest_chlorophyll_anomaly=f.get("chlorophyll_anomaly"),
        active_situation_reports=f.get("active_situation_reports"),
        latest_co2_ppm=f.get("co2_regional_ppm"),
        latest_dhw=f.get("dhw_current"),
        latest_bleaching_alert=f.get("bleaching_alert_level"),
        latest_nitrate_anomaly=f.get("nitrate_anomaly"),
        latest_hotspot=f.get("hotspot"),
        latest_conflict_index=f.get("conflict_index"),
        data_source=f.get("source"),
        fetched_at=f.get("fetched_at"),
    )


@router.get(
    "/{region_id}/trajectory",
    response_model=RegionTrajectory,
    summary="Get threshold trajectory",
)
def get_region_trajectory(region_id: str, db: Session = Depends(get_db)) -> RegionTrajectory:
    try:
        return RegionTrajectory(**model_registry.region_trajectory(db, region_id))
    except LookupError as exc:
        raise HTTPException(status_code=404, detail="Region not found") from exc


@router.get(
    "/{region_id}/score",
    response_model=RegionScore,
    summary="Score a region now (ThresholdNet when available, otherwise the scientific heuristic)",
)
def get_region_score(region_id: str, db: Session = Depends(get_db)) -> RegionScore:
    try:
        scored = model_registry.score_region(db, region_id)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail="Region not found") from exc
    from services.data_attestation import score_attestation

    return RegionScore(**scored, data_attestation=score_attestation(db, region_id))


@router.get(
    "/{region_id}/stress-signals",
    response_model=list[StressSignalPoint],
    summary="Get recent region signals (empty list when nothing has been ingested)",
)
def get_stress_signals(region_id: str, db: Session = Depends(get_db)) -> list[StressSignalPoint]:
    if db.execute(text("SELECT 1 FROM regions WHERE id = :rid"), {"rid": region_id}).fetchone() is None:
        raise HTTPException(status_code=404, detail="Region not found")
    rows = db.execute(
        text(
            """
            SELECT date, sst_anomaly, o2_current, chlorophyll_anomaly,
                   co2_regional_ppm, nitrate_anomaly, threshold_proximity_score,
                   scientific_event_flag, active_situation_reports,
                   dhw_current, bleaching_alert_level, sst_c, hotspot, conflict_index,
                   data_coverage, source, chlorophyll_mg_m3, o2_ml_l, nitrate_umol_l
            FROM region_features
            WHERE region_id = :region_id
            ORDER BY date DESC
            LIMIT 2000
            """
        ),
        {"region_id": region_id},
    ).fetchall()
    rows = list(reversed(rows))  # newest 2000, returned oldest-first for charts
    return [
        StressSignalPoint(
            **{k: v for k, v in row._mapping.items() if k not in ("scientific_event_flag", "active_situation_reports")},
            scientific_event_flag=bool(row.scientific_event_flag),
            active_situation_reports=row.active_situation_reports,
        )
        for row in rows
    ]


SUMMARY_CACHE_CONTROL = "public, max-age=300"


@router.get(
    "/{region_id}/summary",
    response_model=RegionWidgetSummary,
    summary="Public widget summary: name, score, alert level, data coverage and data date (any origin, cached 5 min)",
)
def get_region_widget_summary(region_id: str, response: Response, db: Session = Depends(get_db)) -> RegionWidgetSummary:
    """Read-only and public: the embeddable widget reads this from any site.

    CORS for this one path is opened to every origin by
    ``public_cors.PublicSummaryCORSMiddleware``; other routes keep CORS_ORIGINS.
    Values stay null when the region has no measured data.
    """
    row = db.execute(
        text(
            "SELECT id, name, current_score, alert_level, data_coverage, data_as_of FROM regions WHERE id = :region_id"
        ),
        {"region_id": region_id},
    ).fetchone()
    if row is None:
        raise HTTPException(status_code=404, detail="Region not found")
    m = row._mapping
    response.headers["Cache-Control"] = SUMMARY_CACHE_CONTROL
    return RegionWidgetSummary(
        id=m["id"],
        name=m["name"],
        threshold_proximity_score=m["current_score"],
        alert_level=m["alert_level"],
        data_coverage=m["data_coverage"],
        data_as_of=m["data_as_of"],
    )
