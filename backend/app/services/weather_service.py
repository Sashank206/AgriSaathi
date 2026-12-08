import copy
import logging
import time
from datetime import datetime, timedelta
from typing import Any, Dict, List, Optional, Tuple

import httpx

from app.core.config import settings

logger = logging.getLogger(__name__)

# Standard WMO Weather Interpretation Codes (WW) used by Open-Meteo
WMO_WEATHER_CODES: Dict[int, Tuple[str, str]] = {
    0: ("Clear Sky", "01d"),
    1: ("Mainly Clear", "01d"),
    2: ("Partly Cloudy", "02d"),
    3: ("Overcast", "03d"),
    45: ("Fog", "50d"),
    48: ("Depositing Rime Fog", "50d"),
    51: ("Light Drizzle", "09d"),
    53: ("Moderate Drizzle", "09d"),
    55: ("Dense Drizzle", "09d"),
    56: ("Light Freezing Drizzle", "13d"),
    57: ("Dense Freezing Drizzle", "13d"),
    61: ("Slight Rain", "10d"),
    63: ("Moderate Rain", "10d"),
    65: ("Heavy Rain", "10d"),
    66: ("Light Freezing Rain", "13d"),
    67: ("Heavy Freezing Rain", "13d"),
    71: ("Slight Snowfall", "13d"),
    73: ("Moderate Snowfall", "13d"),
    75: ("Heavy Snowfall", "13d"),
    77: ("Snow Grains", "13d"),
    80: ("Slight Rain Showers", "09d"),
    81: ("Moderate Rain Showers", "09d"),
    82: ("Violent Rain Showers", "09d"),
    85: ("Slight Snow Showers", "13d"),
    86: ("Heavy Snow Showers", "13d"),
    95: ("Thunderstorm", "11d"),
    96: ("Thunderstorm with Slight Hail", "11d"),
    99: ("Thunderstorm with Heavy Hail", "11d"),
}


class WeatherService:
    def __init__(self):
        self.forecast_url = settings.OPEN_METEO_FORECAST_URL
        self.geocoding_url = settings.OPEN_METEO_GEOCODING_URL
        self.max_forecast_days = min(14, max(1, settings.WEATHER_FORECAST_DAYS))
        self.cache_ttl_seconds = max(1, settings.WEATHER_CACHE_TTL_MINUTES) * 60
        self._weather_cache: Dict[Tuple[Any, ...], Tuple[float, Dict[str, Any]]] = {}
        self._geocode_cache: Dict[str, Tuple[float, Tuple[float, float, str, str]]] = {}

    @staticmethod
    def interpret_wmo_code(code: Optional[int]) -> Tuple[str, str]:
        """Translate a WMO weather code into a human-readable condition and icon code."""
        if code is None:
            return ("Clear Sky", "01d")
        return WMO_WEATHER_CODES.get(int(code), (f"Weather Code {code}", "02d"))

    def evaluate_agricultural_alerts(
        self,
        temp_c: float,
        humidity: int,
        wind_kmh: float,
        rain_mm: float,
        location: str,
    ) -> List[Dict[str, Any]]:
        """
        Rule-based agricultural weather alert evaluation.
        Evaluates conditions for:
        - Heavy rainfall / waterlogging risk
        - Strong wind / lodging risk
        - Frost / cold injury risk
        - High temperature / heat stress
        - Soil moisture / irrigation advisories
        """
        alerts = []
        now_str = datetime.now().strftime("%Y-%m-%d %H:%M")

        # 1. Heavy Rainfall Alert
        if rain_mm >= 25.0:
            alerts.append({
                "id": f"rain-{int(datetime.now().timestamp())}",
                "alert_type": "Heavy Rainfall Warning",
                "severity": "Warning" if rain_mm < 50.0 else "Critical",
                "title": f"Excess Rainfall Alert ({rain_mm} mm expected)",
                "description": f"Intense precipitation expected in {location}. High likelihood of field waterlogging.",
                "agricultural_suggestion": (
                    "Clear field drainage channels immediately. Postpone all chemical sprayings and nitrogen top-dressing. "
                    "Ensure newly sown nurseries have protective ridge bunds."
                ),
                "timestamp": now_str,
            })

        # 2. Strong Wind / Lodging Alert
        if wind_kmh >= 30.0:
            alerts.append({
                "id": f"wind-{int(datetime.now().timestamp())}",
                "alert_type": "Strong Wind Advisory",
                "severity": "Warning",
                "title": f"High Gust Winds ({wind_kmh} km/h)",
                "description": "High wind velocities can induce lodging in tall cereal crops (sugarcane, maize, tall paddy).",
                "agricultural_suggestion": (
                    "Withhold heavy furrow irrigation to avoid loose soil root anchorage. "
                    "Tie / prop tall standing sugarcane and banana pseudo-stems. Suspend foliar spray operations."
                ),
                "timestamp": now_str,
            })

        # 3. Frost Advisory
        if temp_c <= 4.0:
            alerts.append({
                "id": f"frost-{int(datetime.now().timestamp())}",
                "alert_type": "Frost / Chilling Injury Risk",
                "severity": "Critical",
                "title": f"Sub-Freezing/Near-Frost Night Temperatures ({temp_c}°C)",
                "description": "Severe risk of cellular ice crystal damage to tender vegetable crops and mustard flowers.",
                "agricultural_suggestion": (
                    "Apply light evening sprinkler irrigation to stabilize soil boundary temperatures. "
                    "Burn dry stubble/smoke screens on windward field perimeters during early morning hours. Cover nursery beds with plastic mulch."
                ),
                "timestamp": now_str,
            })

        # 4. Extreme Heat / Thermal Stress
        if temp_c >= 38.0:
            alerts.append({
                "id": f"heat-{int(datetime.now().timestamp())}",
                "alert_type": "Heat Stress Warning",
                "severity": "Warning",
                "title": f"Extreme Afternoon Temperatures ({temp_c}°C)",
                "description": "Evapotranspiration rates peak; pollen sterility risk in flowering pulses and vegetables.",
                "agricultural_suggestion": (
                    "Provide frequent light irrigation during early morning or evening hours. "
                    "Apply straw/crop residue mulch over soil to prevent rapid moisture evaporation. Avoid spraying agrochemicals in mid-day sun."
                ),
                "timestamp": now_str,
            })

        # 5. High Humidity & Fungal Pathogen Advisory
        if humidity >= 85 and temp_c >= 22.0:
            alerts.append({
                "id": f"pathogen-{int(datetime.now().timestamp())}",
                "alert_type": "Fungal Spore Proliferation Alert",
                "severity": "Information",
                "title": f"High Atmospheric Humidity ({humidity}%)",
                "description": "Prolonged high leaf wetness duration heavily favors fungal sporulation (blast, downy mildew, leaf spot).",
                "agricultural_suggestion": (
                    "Scout lower leaf canopy closely for early lesions. Prepare preventive bio-fungicides or copper sprays "
                    "once rainfall subsides."
                ),
                "timestamp": now_str,
            })

        # Default standard advisory if no critical warnings
        if not alerts:
            alerts.append({
                "id": "norm-1",
                "alert_type": "Favorable Field Conditions",
                "severity": "Information",
                "title": "Optimal Weather Conditions for Farming Operations",
                "description": f"Mild temperatures ({temp_c}°C) and balanced humidity ({humidity}%).",
                "agricultural_suggestion": "Excellent window for scheduled weed management, intercultural operations, and balanced fertilizing.",
                "timestamp": now_str,
            })

        return alerts

    def get_fallback_weather(
        self,
        location: str = "Central Agricultural Zone",
        reason: str = "Open-Meteo service temporarily unreachable",
        days: Optional[int] = None,
    ) -> Dict[str, Any]:
        """Provides realistic meteorological fallback data with transparent provenance disclaimer."""
        forecast_days_count = min(self.max_forecast_days, max(1, days or self.max_forecast_days))
        now = datetime.now()
        temp = 27.5
        humidity = 58
        wind = 12.0
        rain = 0.0

        alerts = self.evaluate_agricultural_alerts(temp, humidity, wind, rain, location)

        forecast = []
        for i in range(1, forecast_days_count + 1):
            f_date = now + timedelta(days=i)
            wmo_code = 2 if i % 2 == 0 else 0
            condition, icon = self.interpret_wmo_code(wmo_code)
            forecast.append({
                "date": f_date.strftime("%Y-%m-%d"),
                "day_name": f_date.strftime("%A"),
                "temp_max": round(temp + (i % 3) - 1, 1),
                "temp_min": round(temp - 8 + (i % 2), 1),
                "humidity": min(85, humidity + (i * 2)),
                "pop_percent": 15 if i % 3 != 0 else 35,
                "precipitation_mm": 0.0 if i % 3 != 0 else 2.5,
                "weather_code": wmo_code,
                "condition": condition,
                "icon": icon,
                "wind_speed_kmh": round(wind + (i * 0.6), 1),
            })

        return {
            "current": {
                "temperature_celsius": temp,
                "feels_like_celsius": temp + 1.2,
                "humidity_percent": humidity,
                "rainfall_mm": rain,
                "wind_speed_kmh": wind,
                "wind_direction_deg": 180,
                "weather_code": 0,
                "weather_condition": "Clear Sky",
                "weather_icon": "01d",
                "location_name": location,
                "country": "IN",
                "is_live_data": False,
                "data_source_note": (
                    f"Demonstration reference weather data ({reason}). "
                    "Live feed uses Open-Meteo (no API key required)."
                ),
            },
            "forecast": forecast,
            "alerts": alerts,
            "farming_advisory": [
                "Schedule irrigation in accordance with local soil moisture depth.",
                "Monitor pest traps in morning hours.",
                "Weed eradication optimal during current dry spell.",
            ],
        }

    def _make_cache_key(
        self,
        lat: Optional[float],
        lon: Optional[float],
        city: Optional[str],
        days: int,
    ) -> Tuple[Any, ...]:
        if lat is not None and lon is not None:
            return ("coords", round(float(lat), 3), round(float(lon), 3), days)
        city_key = (city or settings.WEATHER_DEFAULT_CITY).strip().lower()
        return ("city", city_key, days)

    def _get_cached_weather(self, key: Tuple[Any, ...]) -> Optional[Dict[str, Any]]:
        entry = self._weather_cache.get(key)
        if not entry:
            return None
        expires_at, payload = entry
        if time.monotonic() < expires_at:
            return copy.deepcopy(payload)
        self._weather_cache.pop(key, None)
        return None

    def _set_cached_weather(self, key: Tuple[Any, ...], payload: Dict[str, Any]) -> None:
        self._weather_cache[key] = (
            time.monotonic() + self.cache_ttl_seconds,
            copy.deepcopy(payload),
        )

    async def _resolve_location(
        self,
        client: httpx.AsyncClient,
        lat: Optional[float],
        lon: Optional[float],
        city: Optional[str],
    ) -> Tuple[float, float, str, str]:
        """Resolve latitude, longitude, display name, and country code using Open-Meteo Geocoding."""
        if lat is not None and lon is not None:
            label = city.split(",")[0].strip() if city else f"Coordinates ({lat:.2f}, {lon:.2f})"
            return (float(lat), float(lon), label, "IN")

        raw_city = (city or "").strip()
        if not raw_city:
            return (
                settings.WEATHER_DEFAULT_LAT,
                settings.WEATHER_DEFAULT_LON,
                settings.WEATHER_DEFAULT_CITY,
                "IN",
            )

        parts = [p.strip() for p in raw_city.split(",") if p.strip()]
        city_query = parts[0]
        country_hint = parts[1].upper() if len(parts) > 1 else None
        geo_key = f"{city_query.lower()}|{country_hint or ''}"

        cached_geo = self._geocode_cache.get(geo_key)
        if cached_geo and time.monotonic() < cached_geo[0]:
            return cached_geo[1]

        resp = await client.get(
            self.geocoding_url,
            params={"name": city_query, "count": 5, "language": "en", "format": "json"},
        )
        if resp.status_code != 200:
            raise ValueError(f"Open-Meteo Geocoding returned status code {resp.status_code}")

        results = resp.json().get("results") or []
        if not results:
            raise ValueError(f"Location '{city_query}' not found")

        chosen = results[0]
        if country_hint:
            for item in results:
                if (item.get("country_code") or "").upper() == country_hint:
                    chosen = item
                    break
        else:
            # Prefer Indian locations when no country suffix is given
            for item in results:
                if (item.get("country_code") or "").upper() == "IN":
                    chosen = item
                    break

        resolved = (
            float(chosen["latitude"]),
            float(chosen["longitude"]),
            chosen.get("name") or city_query,
            (chosen.get("country_code") or "IN").upper(),
        )
        self._geocode_cache[geo_key] = (time.monotonic() + self.cache_ttl_seconds, resolved)
        return resolved

    async def get_weather(
        self,
        lat: Optional[float] = None,
        lon: Optional[float] = None,
        city: Optional[str] = None,
        days: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Fetch current weather and up to 14-day WMO-coded forecast from Open-Meteo
        with 30-minute in-memory caching and structured fallback on network errors.
        """
        effective_days = min(self.max_forecast_days, max(1, days or self.max_forecast_days))
        location_label = city or (f"Coordinates ({lat:.2f}, {lon:.2f})" if lat is not None and lon is not None else settings.WEATHER_DEFAULT_CITY)
        cache_key = self._make_cache_key(lat, lon, city, effective_days)

        cached = self._get_cached_weather(cache_key)
        if cached is not None:
            return cached

        try:
            async with httpx.AsyncClient(timeout=8.0) as client:
                resolved_lat, resolved_lon, resolved_name, country_code = await self._resolve_location(
                    client, lat, lon, city
                )

                params = {
                    "latitude": resolved_lat,
                    "longitude": resolved_lon,
                    "current": (
                        "temperature_2m,relative_humidity_2m,apparent_temperature,"
                        "precipitation,rain,weather_code,wind_speed_10m,wind_direction_10m"
                    ),
                    "daily": (
                        "weather_code,temperature_2m_max,temperature_2m_min,"
                        "precipitation_sum,precipitation_probability_max,"
                        "wind_speed_10m_max,relative_humidity_2m_mean"
                    ),
                    "forecast_days": effective_days,
                    "timezone": "auto",
                }
                resp = await client.get(self.forecast_url, params=params)
                if resp.status_code != 200:
                    return self.get_fallback_weather(
                        resolved_name,
                        f"Open-Meteo API returned status code {resp.status_code}",
                        days=effective_days,
                    )

                data = resp.json()
                current = data.get("current") or {}
                daily = data.get("daily") or {}

                temp_c = round(float(current.get("temperature_2m", 0.0)), 1)
                feels_like = round(float(current.get("apparent_temperature", temp_c)), 1)
                humidity = int(round(float(current.get("relative_humidity_2m", 0))))
                wind_kmh = round(float(current.get("wind_speed_10m", 0.0)), 1)
                wind_dir_raw = current.get("wind_direction_10m")
                wind_dir = int(round(float(wind_dir_raw))) if wind_dir_raw is not None else None
                rain_raw = current.get("precipitation")
                if rain_raw is None:
                    rain_raw = current.get("rain", 0.0)
                rain_mm = round(float(rain_raw or 0.0), 1)
                wmo_code_raw = current.get("weather_code")
                wmo_code = int(wmo_code_raw) if wmo_code_raw is not None else None
                weather_condition, weather_icon = self.interpret_wmo_code(wmo_code)

                times = daily.get("time") or []
                daily_codes = daily.get("weather_code") or []
                daily_max = daily.get("temperature_2m_max") or []
                daily_min = daily.get("temperature_2m_min") or []
                daily_precip = daily.get("precipitation_sum") or []
                daily_pop = daily.get("precipitation_probability_max") or []
                daily_wind = daily.get("wind_speed_10m_max") or []
                daily_humidity = daily.get("relative_humidity_2m_mean") or []

                forecast_days: List[Dict[str, Any]] = []
                for idx, date_str in enumerate(times[:effective_days]):
                    dt = datetime.strptime(date_str, "%Y-%m-%d")
                    d_code_raw = daily_codes[idx] if idx < len(daily_codes) else None
                    d_code = int(d_code_raw) if d_code_raw is not None else None
                    d_cond, d_icon = self.interpret_wmo_code(d_code)

                    d_max = daily_max[idx] if idx < len(daily_max) and daily_max[idx] is not None else temp_c
                    d_min = daily_min[idx] if idx < len(daily_min) and daily_min[idx] is not None else temp_c
                    d_hum = daily_humidity[idx] if idx < len(daily_humidity) and daily_humidity[idx] is not None else humidity
                    d_pop = daily_pop[idx] if idx < len(daily_pop) and daily_pop[idx] is not None else 0
                    d_prec = daily_precip[idx] if idx < len(daily_precip) and daily_precip[idx] is not None else 0.0
                    d_wnd = daily_wind[idx] if idx < len(daily_wind) and daily_wind[idx] is not None else wind_kmh

                    forecast_days.append({
                        "date": date_str,
                        "day_name": dt.strftime("%A"),
                        "temp_max": round(float(d_max), 1),
                        "temp_min": round(float(d_min), 1),
                        "humidity": int(round(float(d_hum))),
                        "pop_percent": int(round(float(d_pop))),
                        "precipitation_mm": round(float(d_prec), 1),
                        "weather_code": d_code,
                        "condition": d_cond,
                        "icon": d_icon,
                        "wind_speed_kmh": round(float(d_wnd), 1),
                    })

                alerts = self.evaluate_agricultural_alerts(temp_c, humidity, wind_kmh, rain_mm, resolved_name)

                result = {
                    "current": {
                        "temperature_celsius": temp_c,
                        "feels_like_celsius": feels_like,
                        "humidity_percent": humidity,
                        "rainfall_mm": rain_mm,
                        "wind_speed_kmh": wind_kmh,
                        "wind_direction_deg": wind_dir,
                        "weather_code": wmo_code,
                        "weather_condition": weather_condition,
                        "weather_icon": weather_icon,
                        "location_name": resolved_name,
                        "country": country_code,
                        "is_live_data": True,
                        "data_source_note": (
                            f"Live meteorological feed via Open-Meteo (WMO-coded, cached {settings.WEATHER_CACHE_TTL_MINUTES} min)."
                        ),
                    },
                    "forecast": forecast_days,
                    "alerts": alerts,
                    "farming_advisory": [
                        "Plan spraying operations around wind speed readings.",
                        "Irrigate based on current humidity levels to curb evaporation loss.",
                    ],
                }
                self._set_cached_weather(cache_key, result)
                return result
        except Exception as e:
            logger.warning(f"Failed to fetch Open-Meteo weather: {e}")
            return self.get_fallback_weather(
                location_label,
                f"Open-Meteo lookup unavailable: {str(e)}",
                days=effective_days,
            )


weather_service = WeatherService()
