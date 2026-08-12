"""
Deterministic trip-planning rules: weather/AQI conflict detection and
packing-list suggestions.

Pure functions only - no HTTP calls, no Lakebase/database access, no LLM.
Callers (trip_mcp_server.py's check_weather_conflicts and
generate_packing_list tools) are responsible for fetching itinerary_items
and weather_snapshots rows from Lakebase and passing them in as plain
dicts/lists; this module only applies threshold rules to that data. This
split is what keeps test_planner_broker.py runnable with zero network
access and zero Databricks credentials - it never imports lakebase.

Same spirit as weather-mcp-server's weather_broker.get_recommendation:
apply explicit threshold rules and explain which ones fired, rather than
silently deciding something on the caller's behalf.
"""

from __future__ import annotations

RAIN_CONFLICT_THRESHOLD_PERCENT = 40
AQI_CONFLICT_THRESHOLD = 100  # US AQI > 100 = "Unhealthy for Sensitive Groups"

# (item_name, category, reasoning) - always suggested, regardless of weather.
BASE_PACKING_ITEMS = [
    ("Phone charger", "essentials", "Always useful regardless of weather."),
    ("Reusable water bottle", "essentials", "Always useful regardless of weather."),
    ("Comfortable walking shoes", "clothing", "Always useful for an activity-filled trip."),
]


def _date_has_conflict(weather: dict | None) -> bool:
    """True if a single day's weather snapshot trips either threshold."""
    if not weather:
        return False
    precip = weather.get("precipitation_probability_percent")
    aqi = weather.get("us_aqi")
    return (precip is not None and precip >= RAIN_CONFLICT_THRESHOLD_PERCENT) or (
        aqi is not None and aqi > AQI_CONFLICT_THRESHOLD
    )


def evaluate_weather_conflicts(itinerary_items: list[dict], weather_by_date: dict[str, dict]) -> list[dict]:
    """
    Find outdoor, still-scheduled itinerary items whose day's forecast
    trips the rain or AQI threshold.

    Args:
        itinerary_items: Rows with at least id, title, day_date (ISO str),
            is_outdoor (bool), status (str). Only is_outdoor=True and
            status='scheduled' items are considered.
        weather_by_date: Maps ISO date string -> weather_snapshots-shaped
            dict (precipitation_probability_percent, us_aqi, conditions,
            ...) for every date in the trip's range - used both to check
            the item's own day and to find conflict-free alternative days.

    Returns:
        A list of conflict dicts: item_id, title, day_date, reasoning
        (list[str], explains which threshold fired and with which exact
        number), suggested_alternative_days (other trip dates, in the
        weather_by_date map, that don't trip either threshold).
    """
    all_dates = sorted(weather_by_date)
    safe_dates = [d for d in all_dates if not _date_has_conflict(weather_by_date.get(d))]

    conflicts = []
    for item in itinerary_items:
        if not item.get("is_outdoor") or item.get("status") != "scheduled":
            continue

        date = item["day_date"]
        weather = weather_by_date.get(date)
        if not weather:
            continue

        reasoning = []
        precip = weather.get("precipitation_probability_percent")
        aqi = weather.get("us_aqi")

        if precip is not None and precip >= RAIN_CONFLICT_THRESHOLD_PERCENT:
            reasoning.append(
                f"Precipitation probability on {date} is {precip}%, at or above the "
                f"{RAIN_CONFLICT_THRESHOLD_PERCENT}% conflict threshold."
            )
        if aqi is not None and aqi > AQI_CONFLICT_THRESHOLD:
            reasoning.append(
                f"US AQI on {date} is {aqi}, above the {AQI_CONFLICT_THRESHOLD} "
                '"Unhealthy for Sensitive Groups" threshold.'
            )

        if reasoning:
            conflicts.append(
                {
                    "item_id": item["id"],
                    "title": item["title"],
                    "day_date": date,
                    "reasoning": reasoning,
                    "suggested_alternative_days": [d for d in safe_dates if d != date],
                }
            )

    return conflicts


def build_packing_suggestions(weather_days: list[dict]) -> list[dict]:
    """
    Derive packing-list suggestions from a trip's forecast, applying a
    fixed rule table plus a base list always included.

    Args:
        weather_days: List of weather_snapshots-shaped dicts (one per day
            of the trip's date range): precipitation_probability_percent,
            temp_high_f, temp_low_f, us_aqi, uv_index_max, conditions.

    Returns:
        A list of dicts: item_name, category, quantity, reasoning (str,
        explains which condition(s) triggered the suggestion).
    """
    suggestions: dict[str, dict] = {}

    def add(item_name: str, category: str, reasoning: str, quantity: int = 1) -> None:
        if item_name not in suggestions:
            suggestions[item_name] = {
                "item_name": item_name,
                "category": category,
                "quantity": quantity,
                "reasoning": reasoning,
            }

    def any_day(predicate) -> bool:
        return any(predicate(d) for d in weather_days)

    if any_day(lambda d: (d.get("precipitation_probability_percent") or 0) >= RAIN_CONFLICT_THRESHOLD_PERCENT):
        rain_reasoning = f"Rain is forecast (precipitation probability ≥{RAIN_CONFLICT_THRESHOLD_PERCENT}% on at least one day)."
        add("Umbrella", "weather", rain_reasoning)
        add("Rain jacket", "clothing", rain_reasoning)

    if any_day(lambda d: d.get("temp_low_f") is not None and d["temp_low_f"] < 50):
        add("Warm layers", "clothing", "Low temperature below 50°F is forecast on at least one day.")

    if any_day(lambda d: (d.get("temp_high_f") is not None and d["temp_high_f"] >= 85) or (d.get("uv_index_max") is not None and d["uv_index_max"] >= 6)):
        add("Sunscreen", "health", "High temperature (≥85°F) or high UV index (≥6) is forecast on at least one day.")
        add("Sunglasses", "health", "High temperature (≥85°F) or high UV index (≥6) is forecast on at least one day.")

    if any_day(lambda d: d.get("us_aqi") is not None and d["us_aqi"] > AQI_CONFLICT_THRESHOLD):
        add("Face mask", "health", f"Air quality index above {AQI_CONFLICT_THRESHOLD} is forecast on at least one day.")

    if any_day(lambda d: "snow" in (d.get("conditions") or "").lower()):
        add("Snow boots", "clothing", "Snow is in the forecast on at least one day.")

    for item_name, category, reasoning in BASE_PACKING_ITEMS:
        add(item_name, category, reasoning)

    return list(suggestions.values())
