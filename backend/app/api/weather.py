from fastapi import APIRouter, Query
from typing import Optional
from app.services.weather_service import weather_service
from app.schemas.weather import WeatherOverviewResponse

router = APIRouter(prefix="/weather", tags=["Weather Monitoring & Smart Alerts"])

@router.get("/current", response_model=WeatherOverviewResponse)
async def get_current_weather(
    lat: Optional[float] = Query(None, description="GPS latitude"),
    lon: Optional[float] = Query(None, description="GPS longitude"),
    city: Optional[str] = Query(None, description="City / District name in India"),
    days: int = Query(14, ge=1, le=14, description="Number of forecast days (1-14)")
):
    """
    Get current weather, up to 14-day WMO-coded agro-forecast via Open-Meteo (cached 30 min),
    and smart rule-based agricultural alerts. No API key required.
    """
    data = await weather_service.get_weather(lat=lat, lon=lon, city=city, days=days)
    return data

@router.get("/forecast")
async def get_weather_forecast(
    lat: Optional[float] = Query(None),
    lon: Optional[float] = Query(None),
    city: Optional[str] = Query(None),
    days: int = Query(14, ge=1, le=14, description="Number of forecast days (1-14)")
):
    """Get up to 14-day WMO-coded agricultural weather forecast via Open-Meteo."""
    data = await weather_service.get_weather(lat=lat, lon=lon, city=city, days=days)
    return {
        "location": data["current"]["location_name"],
        "is_live": data["current"]["is_live_data"],
        "forecast": data["forecast"],
        "farming_advisory": data["farming_advisory"]
    }

