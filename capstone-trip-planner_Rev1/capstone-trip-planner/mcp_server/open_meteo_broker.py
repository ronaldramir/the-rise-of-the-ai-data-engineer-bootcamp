"""
Open-Meteo weather + air-quality adapter.

All HTTP calls and response parsing for weather/AQI live here - this module
has zero FastMCP/MCP awareness, it's a thin wrapper around Open-Meteo's
free, keyless APIs (https://open-meteo.com/) that returns plain dicts ready
to hand back to an MCP tool caller or to write to Lakebase.

Adapted from weather-mcp-server/mcp_server/weather_broker.py - same
geocode()/_fetch_json()/WMO_CODE_MAP - extended with an air-quality
endpoint and a lat/lon-based forecast so trip_mcp_server.py doesn't have to
re-geocode a destination that's already in the catalog with coordinates.

Open-Meteo needs no API key, so nothing here touches Databricks secrets.
If a future stretch tool needs a key, follow the same pattern used in
weather-mcp-server/mcp_server/weather_broker.py's docstring / lakebase.py.
"""

from __future__ import annotations

from collections import defaultdict

import requests

GEOCODING_URL = "https://geocoding-api.open-meteo.com/v1/search"
FORECAST_URL = "https://api.open-meteo.com/v1/forecast"
AIR_QUALITY_URL = "https://air-quality-api.open-meteo.com/v1/air-quality"

MAX_FORECAST_DAYS = 16

# WMO weather-interpretation codes, per Open-Meteo's docs.
WMO_CODE_MAP = {
    0: "Clear sky",
    1: "Mainly clear",
    2: "Partly cloudy",
    3: "Overcast",
    45: "Fog",
    48: "Depositing rime fog",
    51: "Light drizzle",
    53: "Moderate drizzle",
    55: "Dense drizzle",
    56: "Light freezing drizzle",
    57: "Dense freezing drizzle",
    61: "Slight rain",
    63: "Moderate rain",
    65: "Heavy rain",
    66: "Light freezing rain",
    67: "Heavy freezing rain",
    71: "Slight snow fall",
    73: "Moderate snow fall",
    75: "Heavy snow fall",
    77: "Snow grains",
    80: "Slight rain showers",
    81: "Moderate rain showers",
    82: "Violent rain showers",
    85: "Slight snow showers",
    86: "Heavy snow showers",
    95: "Thunderstorm",
    96: "Thunderstorm with slight hail",
    99: "Thunderstorm with heavy hail",
}


def _describe_weather_code(code: int | None) -> str:
    if code is None:
        return "Unknown conditions"
    return WMO_CODE_MAP.get(code, "Unknown conditions")


def _fetch_json(url: str, params: dict) -> dict:
    """GET a URL and return its parsed JSON body, or raise RuntimeError."""
    try:
        response = requests.get(url, params=params, timeout=10)
        response.raise_for_status()
        return response.json()
    except requests.RequestException as e:
        raise RuntimeError(f"Open-Meteo request failed: {e}") from e


def geocode(location: str) -> dict:
    """
    Resolve a free-text location to coordinates via Open-Meteo's geocoding API.

    Args:
        location: City name, optionally with state/country, e.g. "Austin, TX".

    Returns:
        A dict with name, latitude, longitude, country, admin1, and
        resolved_location (a human-readable "City, Region, Country" string).

    Raises:
        ValueError: if the location can't be resolved to any place.
    """
    if not location or not location.strip():
        raise ValueError("A location is required.")

    data = _fetch_json(GEOCODING_URL, {"name": location.strip(), "count": 1, "language": "en", "format": "json"})
    results = data.get("results") or []
    if not results:
        raise ValueError(f"Could not resolve location: {location!r}")

    place = results[0]
    parts = [place.get("name"), place.get("admin1"), place.get("country")]
    resolved = ", ".join(p for p in parts if p)

    return {
        "name": place.get("name"),
        "latitude": place["latitude"],
        "longitude": place["longitude"],
        "country": place.get("country"),
        "admin1": place.get("admin1"),
        "resolved_location": resolved,
    }


def get_forecast(lat: float, lon: float, days: int = 7) -> list[dict]:
    """
    Fetch a multi-day weather forecast for known coordinates.

    Args:
        lat: Latitude.
        lon: Longitude.
        days: Number of days to forecast, clamped to [1, 16].

    Returns:
        A list of per-day dicts: date, temp_high_f, temp_low_f,
        precipitation_probability_percent, wind_speed_mph, conditions.
    """
    days = max(1, min(days, MAX_FORECAST_DAYS))

    data = _fetch_json(
        FORECAST_URL,
        {
            "latitude": lat,
            "longitude": lon,
            "daily": "temperature_2m_max,temperature_2m_min,precipitation_probability_max,wind_speed_10m_max,weather_code",
            "temperature_unit": "fahrenheit",
            "wind_speed_unit": "mph",
            "timezone": "auto",
            "forecast_days": days,
        },
    )

    daily = data.get("daily") or {}
    dates = daily.get("time") or []

    forecast_days = []
    for i, date in enumerate(dates):
        forecast_days.append(
            {
                "date": date,
                "temp_high_f": daily.get("temperature_2m_max", [None] * len(dates))[i],
                "temp_low_f": daily.get("temperature_2m_min", [None] * len(dates))[i],
                "precipitation_probability_percent": daily.get("precipitation_probability_max", [None] * len(dates))[i],
                "wind_speed_mph": daily.get("wind_speed_10m_max", [None] * len(dates))[i],
                "conditions": _describe_weather_code(daily.get("weather_code", [None] * len(dates))[i]),
            }
        )
    return forecast_days


def get_forecast_for_location(location: str, days: int = 7) -> dict:
    """
    Convenience wrapper: geocode a free-text location, then fetch its
    forecast. Used for ad-hoc lookups that aren't already in the
    destinations catalog.

    Returns:
        A dict with resolved_location, latitude, longitude, and a `days` list.
    """
    place = geocode(location)
    days_list = get_forecast(place["latitude"], place["longitude"], days)
    return {
        "resolved_location": place["resolved_location"],
        "latitude": place["latitude"],
        "longitude": place["longitude"],
        "days": days_list,
    }


def _daily_max_from_hourly(times: list[str], values: list[float | None]) -> dict[str, float]:
    """Group hourly (ISO datetime, value) pairs by date and take the daily max - the
    more conservative reading for an "is this a problem today" advisory."""
    by_date: dict[str, list[float]] = defaultdict(list)
    for t, v in zip(times, values):
        if v is None or not t:
            continue
        date = t[:10]  # "YYYY-MM-DDTHH:MM" -> "YYYY-MM-DD"
        by_date[date].append(v)
    return {date: max(vals) for date, vals in by_date.items()}


def get_air_quality(lat: float, lon: float, days: int = 7) -> list[dict]:
    """
    Fetch a multi-day air-quality forecast for known coordinates.

    Args:
        lat: Latitude.
        lon: Longitude.
        days: Number of days to forecast, clamped to [1, 16].

    Returns:
        A list of per-day dicts: date, us_aqi, pm2_5, pm10, uv_index_max
        (each the daily max of the hourly readings - the API only exposes
        hourly granularity, not a daily aggregate).
    """
    days = max(1, min(days, MAX_FORECAST_DAYS))

    data = _fetch_json(
        AIR_QUALITY_URL,
        {
            "latitude": lat,
            "longitude": lon,
            "hourly": "pm10,pm2_5,us_aqi,uv_index",
            "timezone": "auto",
            "forecast_days": days,
        },
    )

    hourly = data.get("hourly") or {}
    times = hourly.get("time") or []

    us_aqi_by_date = _daily_max_from_hourly(times, hourly.get("us_aqi", []))
    pm2_5_by_date = _daily_max_from_hourly(times, hourly.get("pm2_5", []))
    pm10_by_date = _daily_max_from_hourly(times, hourly.get("pm10", []))
    uv_by_date = _daily_max_from_hourly(times, hourly.get("uv_index", []))

    all_dates = sorted(set(us_aqi_by_date) | set(pm2_5_by_date) | set(pm10_by_date) | set(uv_by_date))

    return [
        {
            "date": date,
            "us_aqi": us_aqi_by_date.get(date),
            "pm2_5": pm2_5_by_date.get(date),
            "pm10": pm10_by_date.get(date),
            "uv_index_max": uv_by_date.get(date),
        }
        for date in all_dates
    ]


def get_forecast_and_air_quality(lat: float, lon: float, days: int = 7) -> list[dict]:
    """
    Fetch and merge forecast + air-quality data by date, for known
    coordinates. This is the function get_destination_weather (in
    trip_mcp_server.py) calls to build weather_snapshots rows.

    Returns:
        A list of per-day dicts combining both endpoints' fields.
    """
    forecast_days = {d["date"]: d for d in get_forecast(lat, lon, days)}
    aqi_days = {d["date"]: d for d in get_air_quality(lat, lon, days)}

    merged = []
    for date in sorted(forecast_days):
        f = forecast_days[date]
        a = aqi_days.get(date, {})
        merged.append(
            {
                "date": date,
                "temp_high_f": f["temp_high_f"],
                "temp_low_f": f["temp_low_f"],
                "precipitation_probability_percent": f["precipitation_probability_percent"],
                "wind_speed_mph": f["wind_speed_mph"],
                "conditions": f["conditions"],
                "us_aqi": a.get("us_aqi"),
                "pm2_5": a.get("pm2_5"),
                "pm10": a.get("pm10"),
                "uv_index_max": a.get("uv_index_max"),
            }
        )
    return merged
