"""Open-Meteo Marine API sea surface temperature (fallback SST, raw °C).

Request (documented at https://open-meteo.com/en/docs/marine-weather-api;
needs a live check): ``/v1/marine?latitude=..&longitude=..&hourly=
sea_surface_temperature&past_days=92&forecast_days=1&timezone=GMT``.
Response JSON: ``{"hourly": {"time": ["2026-11-01T00:00", ...],
"sea_surface_temperature": [27.1, ...]}}``. A ``daily`` block with a key
starting with ``sea_surface_temperature`` is also accepted.

Hourly values are averaged per UTC day (days with no values are dropped).
Only past days are kept: forecast values are not observations. There is no
climatology here, so no anomaly is computed: this fills region_features.sst_c
only and contributes nothing to the score.
"""
from __future__ import annotations

from datetime import date, datetime, timezone
from typing import Any

import httpx

from .common import SourceError, to_float
from .config import OPEN_METEO_URL

SOURCE = "open_meteo_marine"
PAST_DAYS = 92


def request_params(lat: float, lon: float) -> dict[str, Any]:
    return {
        "latitude": lat,
        "longitude": lon,
        "hourly": "sea_surface_temperature",
        "past_days": PAST_DAYS,
        "forecast_days": 1,
        "timezone": "GMT",
    }


def fetch(client: httpx.Client, lat: float, lon: float) -> dict:
    response = client.get(OPEN_METEO_URL, params=request_params(lat, lon))
    response.raise_for_status()
    return response.json()


def parse(payload: dict, region_id: str, today: date | None = None) -> list[dict]:
    today = today or datetime.now(timezone.utc).date()
    if not isinstance(payload, dict):
        raise SourceError("Open-Meteo: response is not a JSON object")
    if payload.get("error"):
        raise SourceError(f"Open-Meteo: {payload.get('reason') or 'error'}")
    block, key = None, None
    for name in ("daily", "hourly"):
        candidate = payload.get(name) or {}
        k = next((k for k in candidate if k.startswith("sea_surface_temperature")), None)
        if k and candidate.get("time"):
            block, key = candidate, k
            break
    if block is None:
        raise SourceError("Open-Meteo: no sea_surface_temperature series in response")

    by_day: dict[str, list[float]] = {}
    for stamp, value in zip(block["time"], block[key]):
        day = str(stamp)[:10]
        try:
            if date.fromisoformat(day) >= today:
                continue  # today is partial and later days are forecasts
        except ValueError:
            continue
        num = to_float(value, -5.0, 40.0)
        if num is not None:
            by_day.setdefault(day, []).append(num)
    return [
        {"region_id": region_id, "date": day, "sst_c": round(sum(v) / len(v), 3)}
        for day, v in sorted(by_day.items())
    ]
