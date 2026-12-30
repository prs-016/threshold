from __future__ import annotations

import httpx

async def get_weather(lat: float, lon: float) -> dict:
    url = f"https://api.open-meteo.com/v1/forecast?latitude={lat}&longitude={lon}&current=temperature_2m,wind_gusts_10m&hourly=precipitation,soil_moisture_0_to_1cm&past_days=2"
    
    async with httpx.AsyncClient(timeout=10.0) as client:
        try:
            resp = await client.get(url)
            resp.raise_for_status()
            data = resp.json()
        except Exception:
            # No reading: report unknown values instead of zeros that look real.
            return {
                "rainfall_mm_last_48h": None,
                "soil_moisture_pct": None,
                "wind_speed_gust_ms": None,
                "temperature_c": None,
            }

    current = data.get("current", {})
    hourly = data.get("hourly", {})
    
    # Rainfall over last 48h
    precip_array = hourly.get("precipitation", [])
    # past_days=2 gives 48 hours of historical data before zero hour
    precip_vals = [v for v in precip_array[:48] if v is not None]
    rainfall_mm = round(sum(precip_vals), 2) if precip_vals else None
    
    # Soil moisture (latest/current)
    soil_moisture_array = hourly.get("soil_moisture_0_to_1cm", [])
    soil_pct = soil_moisture_array[48] if len(soil_moisture_array) > 48 else (soil_moisture_array[-1] if soil_moisture_array else None)

    wind_kmh = current.get("wind_gusts_10m")
    temp_c = current.get("temperature_2m")

    return {
        "rainfall_mm_last_48h": rainfall_mm,
        "soil_moisture_pct": round(max(0.0, min(1.0, soil_pct)), 3) if soil_pct is not None else None,
        "wind_speed_gust_ms": round(wind_kmh * (1000 / 3600), 2) if wind_kmh is not None else None,  # km/h to m/s
        "temperature_c": round(temp_c, 1) if temp_c is not None else None,
    }
