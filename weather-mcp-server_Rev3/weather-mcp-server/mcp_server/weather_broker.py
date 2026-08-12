"""
Open-Meteo weather adapter.

All HTTP calls and response parsing for the weather MCP tools live here -
this module has zero FastMCP/MCP awareness, it's a thin wrapper around the
free, keyless Open-Meteo API (https://open-meteo.com/) that returns plain
dicts ready to hand back to an MCP tool caller.

Open-Meteo needs no API key, so unlike the Alpaca/Lakebase modules in the
reference repo, nothing here touches Databricks secrets. If a future
stretch tool (e.g. WeatherAPI.com) needs a key, follow the same pattern
used in alpaca_broker.py:

    _w = WorkspaceClient()
    _SECRET_SCOPE = os.environ.get("WEATHER_SECRET_SCOPE", "database")

    def _secret(key: str) -> str:
        secret = _w.secrets.get_secret(scope=_SECRET_SCOPE, key=key)
        return base64.b64decode(secret.value).decode("utf-8")
"""

from __future__ import annotations

import datetime as _dt

import requests

GEOCODING_URL = "https://geocoding-api.open-meteo.com/v1/search"
FORECAST_URL = "https://api.open-meteo.com/v1/forecast"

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

_RAIN_CODES = frozenset({51, 53, 55, 56, 57, 61, 63, 65, 66, 67, 80, 81, 82, 95, 96, 99})
_SNOW_CODES = frozenset({71, 73, 75, 77, 85, 86})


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
        raise RuntimeError(f"Weather API request failed: {e}") from e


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


def get_current_conditions(location: str) -> dict:
    """
    Fetch current weather conditions for a location.

    Args:
        location: City name, optionally with state/country.

    Returns:
        A dict with location, resolved_location, latitude, longitude,
        temperature_f, feels_like_f, conditions, humidity_percent,
        wind_speed_mph, and as_of (ISO timestamp).
    """
    place = geocode(location)

    data = _fetch_json(
        FORECAST_URL,
        {
            "latitude": place["latitude"],
            "longitude": place["longitude"],
            "current": "temperature_2m,relative_humidity_2m,apparent_temperature,wind_speed_10m,weather_code",
            "temperature_unit": "fahrenheit",
            "wind_speed_unit": "mph",
            "timezone": "auto",
            "forecast_days": 1,
        },
    )

    current = data.get("current") or {}

    return {
        "location": location,
        "resolved_location": place["resolved_location"],
        "latitude": place["latitude"],
        "longitude": place["longitude"],
        "temperature_f": current.get("temperature_2m"),
        "feels_like_f": current.get("apparent_temperature"),
        "conditions": _describe_weather_code(current.get("weather_code")),
        "humidity_percent": current.get("relative_humidity_2m"),
        "wind_speed_mph": current.get("wind_speed_10m"),
        "as_of": current.get("time"),
    }


def get_forecast(location: str, days: int = 5) -> dict:
    """
    Fetch a multi-day weather forecast for a location.

    Args:
        location: City name, optionally with state/country.
        days: Number of days to forecast, clamped to [1, 16] (Open-Meteo's
            maximum daily-forecast horizon).

    Returns:
        A dict with location, resolved_location, latitude, longitude, and
        a `days` list, each entry holding date, temp_high_f, temp_low_f,
        precipitation_probability_percent, wind_speed_mph, and conditions.
    """
    days = max(1, min(days, MAX_FORECAST_DAYS))
    place = geocode(location)

    data = _fetch_json(
        FORECAST_URL,
        {
            "latitude": place["latitude"],
            "longitude": place["longitude"],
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

    return {
        "location": location,
        "resolved_location": place["resolved_location"],
        "latitude": place["latitude"],
        "longitude": place["longitude"],
        "days": forecast_days,
    }


def get_recommendation(location: str, date: str) -> dict:
    """
    Derive an umbrella/jacket recommendation for a location on a specific
    date from the forecast - applies threshold rules and explains which
    ones fired, rather than just echoing the raw forecast.

    Args:
        location: City name, optionally with state/country.
        date: ISO date "YYYY-MM-DD", must be today or within the next
            MAX_FORECAST_DAYS days.

    Returns:
        A dict with umbrella_recommended, jacket_recommended, advisories
        (list[str]), recommendation (human-readable sentence), reasoning
        (list[str]), and forecast_summary (the matched day's raw data).

    Raises:
        ValueError: if `date` isn't a valid ISO date, is in the past, or
            is beyond the forecast horizon.
    """
    try:
        target_date = _dt.date.fromisoformat(date)
    except ValueError as e:
        raise ValueError(f"Invalid date {date!r}, expected YYYY-MM-DD.") from e

    today = _dt.date.today()
    horizon = today + _dt.timedelta(days=MAX_FORECAST_DAYS - 1)
    if target_date < today:
        raise ValueError(f"Date {date} is in the past.")
    if target_date > horizon:
        raise ValueError(
            f"Date {date} is beyond the {MAX_FORECAST_DAYS}-day forecast horizon "
            f"(latest available: {horizon.isoformat()})."
        )

    forecast = get_forecast(location, days=MAX_FORECAST_DAYS)
    day = next((d for d in forecast["days"] if d["date"] == date), None)
    if day is None:
        raise ValueError(f"No forecast data available for {date} in {location}.")

    precip = day["precipitation_probability_percent"]
    temp_low = day["temp_low_f"]
    temp_high = day["temp_high_f"]
    wind = day["wind_speed_mph"]
    conditions = day["conditions"]

    umbrella = False
    jacket = False
    advisories = []
    reasoning = []

    if precip is not None and precip >= 40:
        umbrella = True
        reasoning.append(f"Precipitation probability is {precip}%, at or above the 40% umbrella threshold.")
    elif precip is None:
        code_hint = any(c in conditions.lower() for c in ("rain", "drizzle", "thunderstorm", "showers"))
        if code_hint:
            umbrella = True
            reasoning.append(
                f"Forecast conditions ({conditions}) indicate rain is possible even though "
                "a precipitation percentage wasn't available."
            )

    if temp_low is not None and temp_low < 50:
        jacket = True
        reasoning.append(f"Low temperature is {temp_low}°F, below the 50°F jacket threshold.")
    elif temp_high is not None and temp_high < 60 and wind is not None and wind > 15:
        jacket = True
        reasoning.append(
            f"High temperature is only {temp_high}°F with {wind} mph wind, "
            "cool enough with wind chill to warrant a jacket."
        )

    if temp_high is not None and temp_high >= 90:
        advisories.append("extreme_heat")
        reasoning.append(f"High temperature is {temp_high}°F, an extreme-heat advisory threshold.")

    if wind is not None and wind >= 25:
        advisories.append("high_wind")
        reasoning.append(f"Wind speed is {wind} mph, at or above the 25 mph high-wind threshold.")

    if "snow" in conditions.lower():
        advisories.append("snow")
        reasoning.append("Snow is in the forecast - consider winter travel precautions.")

    sentence_parts = []
    if umbrella:
        precip_note = f" - {precip}% chance of rain" if precip is not None else ""
        sentence_parts.append(f"Bring an umbrella{precip_note}.")
    if jacket:
        sentence_parts.append(f"A jacket is a good idea too, since the low will be {temp_low}°F." if temp_low is not None else "A jacket is a good idea too.")
    if not sentence_parts:
        sentence_parts.append("No umbrella or jacket needed based on the forecast.")
    if advisories:
        sentence_parts.append(f"Advisories: {', '.join(advisories)}.")

    return {
        "location": location,
        "resolved_location": forecast["resolved_location"],
        "date": date,
        "umbrella_recommended": umbrella,
        "jacket_recommended": jacket,
        "advisories": advisories,
        "recommendation": " ".join(sentence_parts),
        "reasoning": reasoning,
        "forecast_summary": day,
    }
