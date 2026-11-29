"""Live air quality, weather, and winter thermal-inversion analysis service."""

from datetime import datetime, timezone
import math
from typing import Any
import httpx

from app.models import AirQualityReport, HourlyAirPoint
from app.services.cache import OptimizationCache


# EPA PM2.5 -> US AQI breakpoints: (c_low, c_high, i_low, i_high)
PM25_BREAKPOINTS = [
    (0.0, 9.0, 0, 50),
    (9.1, 35.4, 51, 100),
    (35.5, 55.4, 101, 150),
    (55.5, 125.4, 151, 200),
    (125.5, 225.4, 201, 300),
    (225.5, 325.4, 301, 400),
    (325.5, 500.4, 401, 500),
]

REGIONAL_PRESETS: dict[str, dict[str, Any]] = {
    "new delhi": {
        "city": "New Delhi",
        "country": "India",
        "latitude": 28.6139,
        "longitude": 77.2090,
        "pm25": 188.0,
        "pm10": 296.0,
        "no2": 68.0,
        "o3": 34.0,
        "temperature_c": 11.5,
        "humidity_pct": 78.0,
        "wind_kmh": 4.2,
    },
    "lahore": {
        "city": "Lahore",
        "country": "Pakistan",
        "latitude": 31.5204,
        "longitude": 74.3587,
        "pm25": 212.0,
        "pm10": 325.0,
        "no2": 72.0,
        "o3": 29.0,
        "temperature_c": 10.2,
        "humidity_pct": 82.0,
        "wind_kmh": 3.5,
    },
    "beijing": {
        "city": "Beijing",
        "country": "China",
        "latitude": 39.9042,
        "longitude": 116.4074,
        "pm25": 108.0,
        "pm10": 154.0,
        "no2": 58.0,
        "o3": 40.0,
        "temperature_c": -1.5,
        "humidity_pct": 64.0,
        "wind_kmh": 5.8,
    },
    "salt lake city": {
        "city": "Salt Lake City",
        "country": "United States",
        "latitude": 40.7608,
        "longitude": -111.8910,
        "pm25": 54.0,
        "pm10": 78.0,
        "no2": 49.0,
        "o3": 38.0,
        "temperature_c": -3.2,
        "humidity_pct": 72.0,
        "wind_kmh": 4.0,
    },
    "krakow": {
        "city": "Krakow",
        "country": "Poland",
        "latitude": 50.0647,
        "longitude": 19.9450,
        "pm25": 76.0,
        "pm10": 112.0,
        "no2": 52.0,
        "o3": 31.0,
        "temperature_c": 0.4,
        "humidity_pct": 84.0,
        "wind_kmh": 5.1,
    },
    "london": {
        "city": "London",
        "country": "United Kingdom",
        "latitude": 51.5072,
        "longitude": -0.1276,
        "pm25": 24.0,
        "pm10": 38.0,
        "no2": 44.0,
        "o3": 42.0,
        "temperature_c": 5.5,
        "humidity_pct": 81.0,
        "wind_kmh": 11.2,
    },
}


def pm25_to_us_aqi(pm25: float) -> int:
    """Convert PM2.5 concentration (ug/m3) to US EPA AQI."""
    c = max(0.0, min(500.4, round(pm25, 1)))
    for c_low, c_high, i_low, i_high in PM25_BREAKPOINTS:
        if c_low <= c <= c_high:
            return round(((i_high - i_low) / (c_high - c_low)) * (c - c_low) + i_low)
    return 500


def classify_aqi(aqi: int) -> tuple[str, str]:
    """Return human-readable EPA category and theme color token."""
    if aqi <= 50:
        return "Good", "#10b981"
    if aqi <= 100:
        return "Moderate", "#eab308"
    if aqi <= 150:
        return "Unhealthy for Sensitive Groups", "#f97316"
    if aqi <= 200:
        return "Unhealthy", "#ef4444"
    if aqi <= 300:
        return "Very Unhealthy", "#a855f7"
    return "Hazardous", "#be123c"


def assess_inversion_risk(
    temperature_c: float, wind_kmh: float, humidity_pct: float, pm25: float
) -> tuple[str, str]:
    """Estimate winter thermal inversion trapping risk from surface meteorology."""
    score = 0
    if temperature_c <= 14.0:
        score += 1
    if temperature_c <= 6.0:
        score += 1
    if wind_kmh <= 8.0:
        score += 2
    elif wind_kmh <= 14.0:
        score += 1
    if humidity_pct >= 70.0:
        score += 1
    if pm25 >= 100.0:
        score += 2
    elif pm25 >= 50.0:
        score += 1

    if score >= 6:
        return (
            "Severe",
            f"Cold air ({temperature_c:.1f} C), calm winds ({wind_kmh:.1f} km/h), and {humidity_pct:.0f}% humidity "
            "create a strong thermal inversion lid that traps vehicle exhaust, wood smoke, and cooking aerosols near ground level.",
        )
    if score >= 4:
        return (
            "High",
            f"Low wind dispersion ({wind_kmh:.1f} km/h) combined with cool temperatures ({temperature_c:.1f} C) "
            "slows vertical mixing, causing morning and evening pollution spikes.",
        )
    if score >= 2:
        return (
            "Moderate",
            f"Moderate atmospheric mixing ({wind_kmh:.1f} km/h wind). Brief midday warming helps disperse smog.",
        )
    return (
        "Low",
        f"Active breeze ({wind_kmh:.1f} km/h) is helping clear surface particulates faster than emissions accumulate.",
    )


def build_synthetic_hourly(base_pm25: float, base_no2: float, temp_c: float, wind_kmh: float) -> list[HourlyAirPoint]:
    """Generate a realistic 24-hour winter diurnal smog curve (morning/evening peaks, midday dip)."""
    now = datetime.now()
    points: list[HourlyAirPoint] = []
    # Diurnal factor peaks at 7-9 AM and 8-11 PM, dips around 1-4 PM
    for offset in range(24):
        hour = (now.hour + offset) % 24
        morning_peak = math.exp(-((hour - 8) ** 2) / 6.5)
        evening_peak = math.exp(-((hour - 21) ** 2) / 8.0)
        midday_dip = math.exp(-((hour - 14) ** 2) / 7.5)
        factor = 0.85 + 0.35 * morning_peak + 0.42 * evening_peak - 0.32 * midday_dip
        pm25 = max(6.0, round(base_pm25 * factor, 1))
        pm10 = round(pm25 * 1.48, 1)
        no2 = round(base_no2 * (0.9 + 0.3 * morning_peak + 0.25 * evening_peak), 1)
        aqi = pm25_to_us_aqi(pm25)
        points.append(
            HourlyAirPoint(
                time=f"{hour:02d}:00",
                hour_label=f"{hour:02d}:00",
                pm25=pm25,
                pm10=pm10,
                no2=no2,
                aqi_us=aqi,
                temperature_c=round(temp_c + (3.5 * midday_dip) - (2.0 * morning_peak), 1),
                wind_kmh=round(max(2.0, wind_kmh + 4.5 * midday_dip), 1),
                is_safe_window=False,
            )
        )
    return mark_safe_windows(points)


def mark_safe_windows(points: list[HourlyAirPoint]) -> list[HourlyAirPoint]:
    """Identify the cleanest 3-4 hours in the next 24h for ventilation or brief outdoor errands."""
    if not points:
        return points
    sorted_vals = sorted(p.pm25 for p in points)
    threshold = sorted_vals[min(len(sorted_vals) - 1, max(2, len(sorted_vals) // 4))]
    for pt in points:
        pt.is_safe_window = pt.pm25 <= threshold or pt.aqi_us <= 65
    return points


def summarize_safe_windows(points: list[HourlyAirPoint]) -> list[str]:
    """Group contiguous safe hours into readable window labels."""
    windows: list[str] = []
    start: str | None = None
    prev: str | None = None
    for pt in points:
        if pt.is_safe_window:
            if start is None:
                start = pt.hour_label
            prev = pt.hour_label
        else:
            if start is not None and prev is not None:
                windows.append(f"{start} - {prev}" if start != prev else start)
                start, prev = None, None
    if start is not None and prev is not None:
        windows.append(f"{start} - {prev}" if start != prev else start)
    return windows[:4] or ["13:00 - 15:00 (lowest daytime inversion risk)"]


class AirQualityService:
    """Fetches live Open-Meteo AQI & weather data with TTL caching and regional fallback."""

    GEOCODE_URL = "https://geocoding-api.open-meteo.com/v1/search"
    AIR_QUALITY_URL = "https://air-quality-api.open-meteo.com/v1/air-quality"
    WEATHER_URL = "https://api.open-meteo.com/v1/forecast"

    def __init__(self, cache: OptimizationCache, timeout_seconds: float = 8.0) -> None:
        self.cache = cache
        self.timeout_seconds = timeout_seconds

    async def get_air_quality(self, city: str) -> AirQualityReport:
        normalized = city.strip().lower() or "new delhi"
        cache_key = self.cache.make_key("aqi", {"city": normalized})
        cached = self.cache.get(cache_key, estimated_tokens=600)
        if cached is not None:
            return cached

        report = await self._fetch_live(city.strip())
        if report is None:
            report = self._build_fallback(city.strip())

        self.cache.set(cache_key, report)
        return report

    async def _fetch_live(self, city: str) -> AirQualityReport | None:
        try:
            async with httpx.AsyncClient(timeout=self.timeout_seconds) as client:
                geo_resp = await client.get(
                    self.GEOCODE_URL,
                    params={"name": city, "count": 1, "language": "en", "format": "json"},
                )
                geo_resp.raise_for_status()
                results = geo_resp.json().get("results") or []
                if not results:
                    return None
                loc = results[0]
                lat, lon = loc["latitude"], loc["longitude"]
                resolved_city = loc.get("name", city)
                country = loc.get("country", "")

                aq_resp = await client.get(
                    self.AIR_QUALITY_URL,
                    params={
                        "latitude": lat,
                        "longitude": lon,
                        "current": "pm10,pm2_5,nitrogen_dioxide,ozone,us_aqi",
                        "hourly": "pm10,pm2_5,nitrogen_dioxide,us_aqi",
                        "forecast_days": 2,
                        "timezone": "auto",
                    },
                )
                aq_resp.raise_for_status()
                aq_data = aq_resp.json()

                wx_resp = await client.get(
                    self.WEATHER_URL,
                    params={
                        "latitude": lat,
                        "longitude": lon,
                        "current": "temperature_2m,relative_humidity_2m,wind_speed_10m",
                        "hourly": "temperature_2m,wind_speed_10m",
                        "forecast_days": 2,
                        "timezone": "auto",
                    },
                )
                wx_resp.raise_for_status()
                wx_data = wx_resp.json()

            current_aq = aq_data.get("current", {})
            current_wx = wx_data.get("current", {})
            pm25 = float(current_aq.get("pm2_5") or 25.0)
            pm10 = float(current_aq.get("pm10") or pm25 * 1.45)
            no2 = float(current_aq.get("nitrogen_dioxide") or 20.0)
            o3 = float(current_aq.get("ozone") or 35.0)
            aqi_us = int(current_aq.get("us_aqi") or pm25_to_us_aqi(pm25))
            temp_c = float(current_wx.get("temperature_2m") or 10.0)
            humidity = float(current_wx.get("relative_humidity_2m") or 65.0)
            wind = float(current_wx.get("wind_speed_10m") or 6.0)

            hourly_aq = aq_data.get("hourly", {})
            hourly_wx = wx_data.get("hourly", {})
            times = hourly_aq.get("time", [])[:24]
            h_pm25 = hourly_aq.get("pm2_5", [])
            h_pm10 = hourly_aq.get("pm10", [])
            h_no2 = hourly_aq.get("nitrogen_dioxide", [])
            h_aqi = hourly_aq.get("us_aqi", [])
            h_temp = hourly_wx.get("temperature_2m", [])
            h_wind = hourly_wx.get("wind_speed_10m", [])

            points: list[HourlyAirPoint] = []
            for idx, t in enumerate(times):
                p25 = float(h_pm25[idx]) if idx < len(h_pm25) and h_pm25[idx] is not None else pm25
                p10 = float(h_pm10[idx]) if idx < len(h_pm10) and h_pm10[idx] is not None else p25 * 1.4
                pno2 = float(h_no2[idx]) if idx < len(h_no2) and h_no2[idx] is not None else no2
                paqi = int(h_aqi[idx]) if idx < len(h_aqi) and h_aqi[idx] is not None else pm25_to_us_aqi(p25)
                ptemp = float(h_temp[idx]) if idx < len(h_temp) and h_temp[idx] is not None else temp_c
                pwind = float(h_wind[idx]) if idx < len(h_wind) and h_wind[idx] is not None else wind
                hour_label = t.split("T")[1][:5] if "T" in t else t[-5:]
                points.append(
                    HourlyAirPoint(
                        time=t,
                        hour_label=hour_label,
                        pm25=round(p25, 1),
                        pm10=round(p10, 1),
                        no2=round(pno2, 1),
                        aqi_us=paqi,
                        temperature_c=round(ptemp, 1),
                        wind_kmh=round(pwind, 1),
                    )
                )

            if points:
                points = mark_safe_windows(points)
            else:
                points = build_synthetic_hourly(pm25, no2, temp_c, wind)

            cat, color = classify_aqi(aqi_us)
            inv_risk, inv_expl = assess_inversion_risk(temp_c, wind, humidity, pm25)

            return AirQualityReport(
                city=resolved_city,
                country=country,
                latitude=lat,
                longitude=lon,
                source="open_meteo_live",
                updated_at=datetime.now(timezone.utc).isoformat(),
                aqi_us=aqi_us,
                aqi_category=cat,
                severity_color=color,
                pm25=round(pm25, 1),
                pm10=round(pm10, 1),
                no2=round(no2, 1),
                o3=round(o3, 1),
                temperature_c=round(temp_c, 1),
                humidity_pct=round(humidity, 1),
                wind_kmh=round(wind, 1),
                inversion_risk=inv_risk,
                inversion_explanation=inv_expl,
                safe_windows=summarize_safe_windows(points),
                hourly_forecast=points,
            )
        except Exception:
            return None

    def _build_fallback(self, city: str) -> AirQualityReport:
        key = city.lower().strip()
        preset = REGIONAL_PRESETS.get(key)
        if preset is None:
            # Deterministic regional fallback based on city name hash for repeatable testing
            seed = sum(ord(ch) for ch in key) if key else 100
            pm25 = float(65 + (seed % 145))
            preset = {
                "city": city.title() or "Metro Area",
                "country": "Urban Winter Profile",
                "latitude": 35.0,
                "longitude": 75.0,
                "pm25": pm25,
                "pm10": round(pm25 * 1.48, 1),
                "no2": 52.0,
                "o3": 33.0,
                "temperature_c": 6.5,
                "humidity_pct": 76.0,
                "wind_kmh": 4.8,
            }

        pm25 = float(preset["pm25"])
        aqi_us = pm25_to_us_aqi(pm25)
        cat, color = classify_aqi(aqi_us)
        inv_risk, inv_expl = assess_inversion_risk(
            preset["temperature_c"], preset["wind_kmh"], preset["humidity_pct"], pm25
        )
        points = build_synthetic_hourly(
            pm25, preset["no2"], preset["temperature_c"], preset["wind_kmh"]
        )
        return AirQualityReport(
            city=preset["city"],
            country=preset["country"],
            latitude=preset["latitude"],
            longitude=preset["longitude"],
            source="regional_preset",
            updated_at=datetime.now(timezone.utc).isoformat(),
            aqi_us=aqi_us,
            aqi_category=cat,
            severity_color=color,
            pm25=pm25,
            pm10=float(preset["pm10"]),
            no2=float(preset["no2"]),
            o3=float(preset["o3"]),
            temperature_c=float(preset["temperature_c"]),
            humidity_pct=float(preset["humidity_pct"]),
            wind_kmh=float(preset["wind_kmh"]),
            inversion_risk=inv_risk,
            inversion_explanation=inv_expl,
            safe_windows=summarize_safe_windows(points),
            hourly_forecast=points,
        )
