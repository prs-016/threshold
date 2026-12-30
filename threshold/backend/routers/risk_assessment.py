from __future__ import annotations

import asyncio

from fastapi import APIRouter, HTTPException

from models.risk_assessment import (
    CharityResult,
    DisasterInference,
    EnrichRiskResponse,
    Headline,
    QuickRiskResponse,
    RiskAssessmentRequest,
    WeatherSummary,
)
from services.disaster_inference import infer_disaster, PIN_COLORS
from services.gdelt_service import get_headlines
from services.gemini_service import search_charities
from services.geocoding_service import reverse_geocode
from services.nyne_service import search_relief_orgs
from services.openmart_service import search_nonprofits
from services.precip_service import get_weather


router = APIRouter()


def _valid(model, items) -> list:
    """Build models from provider dicts, skipping malformed entries instead of failing the request."""
    out = []
    for item in items or []:
        try:
            out.append(model(**item))
        except Exception:
            continue
    return out


@router.post(
    "/quick",
    response_model=QuickRiskResponse,
    summary="Geocode + weather + disaster inference",
)
async def risk_quick(req: RiskAssessmentRequest) -> QuickRiskResponse:
    geo = await reverse_geocode(req.lat, req.lon)  # never raises; falls back to coordinates

    try:
        weather_raw = await get_weather(req.lat, req.lon)
    except Exception as exc:
        raise HTTPException(status_code=502, detail="Weather service unavailable") from exc

    if geo.get("is_ocean"):
        disaster_raw = {
            "disaster_type": "none",
            "risk_level": "low",
            "trigger_factors": ["open ocean — land disaster metrics not applicable"],
            "pin_color": PIN_COLORS["low"],
        }
    else:
        disaster_raw = infer_disaster(weather_raw)

    return QuickRiskResponse(
        region_name=geo["region_name"],
        country=geo["country"],
        lat=req.lat,
        lon=req.lon,
        weather=WeatherSummary(**weather_raw),
        disaster=DisasterInference(**disaster_raw),
    )


@router.post(
    "/enrich",
    response_model=EnrichRiskResponse,
    summary="News headlines + charity lookup (run after /quick)",
)
async def risk_enrich(req: RiskAssessmentRequest) -> EnrichRiskResponse:
    # Re-run geocode (fast, cached by Maps) and infer disaster so this endpoint
    # is independently callable from the frontend.
    geo = await reverse_geocode(req.lat, req.lon)  # never raises; falls back to coordinates

    try:
        weather_raw = await get_weather(req.lat, req.lon)
    except Exception:
        weather_raw = {}

    is_ocean = geo.get("is_ocean", False)
    if is_ocean:
        disaster_raw = {
            "disaster_type": "none",
            "risk_level": "low",
            "trigger_factors": ["open ocean — land disaster metrics not applicable"],
            "pin_color": PIN_COLORS["low"],
        }
    else:
        disaster_raw = infer_disaster(weather_raw)
    disaster_type = disaster_raw["disaster_type"]
    region_name = geo["region_name"]

    if is_ocean:
        return EnrichRiskResponse(
            region_name=region_name,
            lat=req.lat,
            lon=req.lon,
            disaster_type="none",
            headlines=[],
            charities=[],
            errors={"news": None, "charities": None},
        )

    # Fire news + charities in parallel (Hybrid: Orthogonal + Gemini)
    results = await asyncio.gather(
        get_headlines(region_name, disaster_type),
        search_charities(region_name, disaster_type),
        search_nonprofits(region_name, disaster_type),
        search_relief_orgs(region_name, disaster_type),
        return_exceptions=True,
    )
    headlines_raw, gemini_raw, openmart_raw, nyne_raw = results

    errors: dict[str, str | None] = {"news": None, "charities": None}

    headlines: list[Headline] = []
    if isinstance(headlines_raw, Exception):
        errors["news"] = "News search unavailable"
    else:
        headlines = _valid(Headline, headlines_raw)

    charities: list[CharityResult] = []
    for batch in (gemini_raw, openmart_raw, nyne_raw):
        if not isinstance(batch, Exception):
            charities += _valid(CharityResult, batch)

    if all(isinstance(batch, Exception) for batch in (gemini_raw, openmart_raw, nyne_raw)):
        errors["charities"] = "Charity search unavailable"


    # Deduplicate charities by name
    seen: set[str] = set()
    unique_charities: list[CharityResult] = []
    for c in charities:
        if c.name.lower() not in seen:
            seen.add(c.name.lower())
            unique_charities.append(c)

    return EnrichRiskResponse(
        region_name=region_name,
        lat=req.lat,
        lon=req.lon,
        disaster_type=disaster_type,
        headlines=headlines,
        charities=unique_charities,
        errors=errors,
    )
