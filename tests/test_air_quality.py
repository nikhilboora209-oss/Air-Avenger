"""Tests for air quality calculations, inversion risk, and caching."""

import asyncio
from app.services.air_quality import (
    AirQualityService,
    assess_inversion_risk,
    build_synthetic_hourly,
    classify_aqi,
    pm25_to_us_aqi,
    summarize_safe_windows,
)
from app.services.cache import OptimizationCache


def test_pm25_to_us_aqi_boundaries():
    assert pm25_to_us_aqi(0.0) == 0
    assert pm25_to_us_aqi(9.0) == 50
    assert 51 <= pm25_to_us_aqi(25.0) <= 100
    assert 201 <= pm25_to_us_aqi(188.0) <= 300
    assert pm25_to_us_aqi(600.0) == 500


def test_classify_aqi_categories():
    assert classify_aqi(35)[0] == "Good"
    assert classify_aqi(85)[0] == "Moderate"
    assert classify_aqi(175)[0] == "Unhealthy"
    assert classify_aqi(350)[0] == "Hazardous"


def test_inversion_risk_severe_on_cold_calm_smoggy_day():
    risk, explanation = assess_inversion_risk(
        temperature_c=4.0, wind_kmh=3.0, humidity_pct=82.0, pm25=180.0
    )
    assert risk == "Severe"
    assert "thermal inversion" in explanation.lower()


def test_synthetic_hourly_marks_safe_windows():
    points = build_synthetic_hourly(base_pm25=160.0, base_no2=60.0, temp_c=8.0, wind_kmh=4.0)
    assert len(points) == 24
    assert any(p.is_safe_window for p in points)
    windows = summarize_safe_windows(points)
    assert len(windows) >= 1


def test_air_quality_service_fallback_and_cache(monkeypatch):
    cache = OptimizationCache(default_ttl_seconds=60)
    service = AirQualityService(cache=cache)

    async def fail_live(_city: str):
        return None

    monkeypatch.setattr(service, "_fetch_live", fail_live)

    report1 = asyncio.run(service.get_air_quality("New Delhi"))
    assert report1.city == "New Delhi"
    assert report1.source == "regional_preset"
    assert report1.aqi_us > 150

    report2 = asyncio.run(service.get_air_quality("new delhi"))
    assert report2.aqi_us == report1.aqi_us
    assert cache.snapshot()["cache_hits"] == 1
