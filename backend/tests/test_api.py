import os
import io
import pytest
from fastapi.testclient import TestClient
from PIL import Image
from app.main import app

client = TestClient(app)

def test_health_check():
    """Verify health endpoint responds with system status."""
    response = client.get("/api/health")
    assert response.status_code == 200
    data = response.json()
    assert data["status"] == "healthy"
    assert "services" in data
    assert data["services"]["crop_recommendation"] == "Ready (Environmental & agro-climatic rules active)"

def test_auth_farmer_flow():
    """Verify farmer registration, login, and profile retrieval."""
    test_email = "testfarmer1@agrisaathi.org"
    register_payload = {
        "full_name": "Kisan Ram",
        "email": test_email,
        "password": "securepassword123",
        "phone_number": "9876543210",
        "role": "farmer",
        "village_district": "Ludhiana",
        "state": "Punjab"
    }

    # Register
    res = client.post("/api/auth/register", json=register_payload)
    if res.status_code == 400 and "already exists" in res.text:
        # Existing user, proceed to login
        pass
    else:
        assert res.status_code == 201
        assert "access_token" in res.json()

    # Login
    login_res = client.post("/api/auth/login", json={
        "email": test_email,
        "password": "securepassword123"
    })
    assert login_res.status_code == 200
    login_data = login_res.json()
    token = login_data["access_token"]
    assert token is not None

    # Get Me
    me_res = client.get("/api/auth/me", headers={"Authorization": f"Bearer {token}"})
    assert me_res.status_code == 200
    assert me_res.json()["email"] == test_email
    assert me_res.json()["role"] == "farmer"

def test_weather_endpoints():
    """Verify weather current observation, 14-day forecast, and agricultural alerts."""
    res = client.get("/api/weather/current?city=Ludhiana")
    assert res.status_code == 200
    data = res.json()
    assert "current" in data
    assert "alerts" in data
    assert "forecast" in data
    assert data["current"]["temperature_celsius"] is not None
    assert len(data["forecast"]) == 14
    assert data["forecast"][0]["weather_code"] is not None

def test_open_meteo_wmo_forecast_and_30min_cache(monkeypatch):
    """Verify Open-Meteo WMO-coded 14-day forecast and 30-minute response cache."""
    from datetime import datetime, timedelta
    import httpx
    from app.services.weather_service import weather_service

    weather_service._weather_cache.clear()
    weather_service._geocode_cache.clear()
    assert weather_service.cache_ttl_seconds == 30 * 60

    calls = []
    start_date = datetime(2026, 12, 8)
    dates = [(start_date + timedelta(days=i)).strftime("%Y-%m-%d") for i in range(14)]

    class DummyResponse:
        def __init__(self, status_code, payload):
            self.status_code = status_code
            self._payload = payload

        def json(self):
            return self._payload

    async def fake_get(self, url, params=None, **kwargs):
        calls.append((url, params or {}))
        if "geocoding" in url:
            return DummyResponse(200, {
                "results": [{
                    "name": "Pune",
                    "latitude": 18.5204,
                    "longitude": 73.8567,
                    "country_code": "IN",
                }]
            })
        assert "appid" not in (params or {})
        assert (params or {}).get("forecast_days") == 14
        return DummyResponse(200, {
            "current": {
                "temperature_2m": 26.4,
                "apparent_temperature": 27.1,
                "relative_humidity_2m": 62,
                "precipitation": 0.0,
                "weather_code": 2,
                "wind_speed_10m": 14.5,
                "wind_direction_10m": 225,
            },
            "daily": {
                "time": dates,
                "weather_code": [0 if i % 2 == 0 else 61 for i in range(14)],
                "temperature_2m_max": [30.0 + (i % 3) for i in range(14)],
                "temperature_2m_min": [18.0 + (i % 2) for i in range(14)],
                "precipitation_sum": [0.0 if i % 2 == 0 else 6.4 for i in range(14)],
                "precipitation_probability_max": [10 if i % 2 == 0 else 70 for i in range(14)],
                "wind_speed_10m_max": [16.0 for _ in range(14)],
                "relative_humidity_2m_mean": [60 for _ in range(14)],
            },
        })

    monkeypatch.setattr(httpx.AsyncClient, "get", fake_get)

    res1 = client.get("/api/weather/current?city=Pune")
    assert res1.status_code == 200
    d1 = res1.json()
    assert d1["current"]["is_live_data"] is True
    assert d1["current"]["location_name"] == "Pune"
    assert d1["current"]["weather_code"] == 2
    assert d1["current"]["weather_condition"] == "Partly Cloudy"
    assert d1["current"]["temperature_celsius"] == 26.4
    assert d1["current"]["humidity_percent"] == 62
    assert d1["current"]["wind_speed_kmh"] == 14.5
    assert len(d1["forecast"]) == 14
    assert d1["forecast"][0]["weather_code"] == 0
    assert d1["forecast"][1]["weather_code"] == 61
    assert d1["forecast"][1]["condition"] == "Slight Rain"
    assert len(calls) == 2  # 1 geocoding + 1 forecast

    # Second call within 30 minutes should hit cache without any HTTP calls
    res2 = client.get("/api/weather/current?city=Pune")
    assert res2.status_code == 200
    assert res2.json()["current"]["temperature_celsius"] == 26.4
    assert len(calls) == 2

    # Simulate 30+ minutes elapsed -> cache expires and fetches fresh data
    cache_key = ("city", "pune", 14)
    expires_at, payload = weather_service._weather_cache[cache_key]
    weather_service._weather_cache[cache_key] = (expires_at - (31 * 60), payload)
    res3 = client.get("/api/weather/current?city=Pune")
    assert res3.status_code == 200
    assert len(calls) == 3  # geocode still cached, forecast re-fetched

    # Clean up cache so subsequent tests are unaffected
    weather_service._weather_cache.clear()
    weather_service._geocode_cache.clear()

def test_fertilizer_catalog_and_formula():
    """Verify fertilizer catalog retrieval and multi-factor ranking formula."""
    # List products
    res = client.get("/api/fertilizers")
    assert res.status_code == 200
    products = res.json()
    assert len(products) >= 2

    # Compare first two products
    p1 = products[0]["id"]
    p2 = products[1]["id"]
    compare_res = client.post("/api/fertilizers/compare", json={
        "product_ids": [p1, p2],
        "alpha": 0.6
    })
    assert compare_res.status_code == 200
    compare_data = compare_res.json()
    assert "ranked_products" in compare_data
    assert len(compare_data["ranked_products"]) == 2
    assert compare_data["ranked_products"][0]["rank"] == 1
    assert compare_data["alpha_used"] == 0.6

def test_crop_recommendation_no_npk():
    """
    Test crop recommendation based purely on location, soil, water source, and weather.
    Confirms NO manual NPK values are required.
    """
    # Login as farmer first to get token
    login_res = client.post("/api/auth/login", json={
        "email": "testfarmer1@agrisaathi.org",
        "password": "securepassword123"
    })
    token = login_res.json()["access_token"]

    req_payload = {
        "state": "Punjab",
        "district": "Ludhiana",
        "village": "Sahnewal",
        "latitude": 30.9010,
        "longitude": 75.8573,
        "soil_type": "Alluvial Soil",
        "water_source": "Borewell",
        "season": "Rabi (Winter)"
    }

    res = client.post("/api/crop/recommend", json=req_payload, headers={"Authorization": f"Bearer {token}"})
    assert res.status_code == 200
    data = res.json()
    assert data["success"] is True
    assert len(data["recommendations"]) > 0
    top_crop = data["recommendations"][0]
    assert "crop_name" in top_crop
    assert "suitability_score" in top_crop
    assert "water_requirement" in top_crop

def test_disease_detection_image_validation_and_status():
    """Verify leaf image upload, format validation, and active CNN model prediction."""
    login_res = client.post("/api/auth/login", json={
        "email": "testfarmer1@agrisaathi.org",
        "password": "securepassword123"
    })
    token = login_res.json()["access_token"]

    # Generate a realistic test in-memory image
    img = Image.new("RGB", (128, 128), color=(34, 139, 34))
    buf = io.BytesIO()
    img.save(buf, format="JPEG")
    buf.seek(0)

    files = {"file": ("test_leaf.jpg", buf, "image/jpeg")}
    data = {"crop_type": "Tomato"}

    res = client.post(
        "/api/disease/predict",
        files=files,
        data=data,
        headers={"Authorization": f"Bearer {token}"}
    )
    assert res.status_code == 200
    res_data = res.json()
    assert res_data["success"] is True
    assert res_data["case_id"] is not None
    # Verifies live model status handling (trained CNN model active)
    assert res_data["model_configured"] is True
    assert res_data["predicted_disease"] is not None
    assert res_data["confidence_score"] is not None
    assert len(res_data["top_predictions"]) > 0

def test_role_based_access_control():
    """Verify that a farmer cannot access administrative operations."""
    # Farmer token
    login_res = client.post("/api/auth/login", json={
        "email": "testfarmer1@agrisaathi.org",
        "password": "securepassword123"
    })
    farmer_token = login_res.json()["access_token"]

    # Try accessing admin stats with farmer token -> must be 403 Forbidden
    admin_res = client.get("/api/admin/stats", headers={"Authorization": f"Bearer {farmer_token}"})
    assert admin_res.status_code == 403
    assert "Access forbidden" in admin_res.text

