"""
Local smoke test for weather_broker.py.

Plain assert/print script (no pytest dependency, mirrors the reference
repo's test_watchlist.py convention). Imports only weather_broker - never
lakebase or databricks.sdk - so it runs against the real Open-Meteo API
with zero Databricks credentials.

Run: python test_weather_broker.py
"""

import datetime as dt

import weather_broker as wb


def test_geocode_known_city():
    place = wb.geocode("Austin, TX")
    assert 29.0 <= place["latitude"] <= 31.0, place
    assert -99.0 <= place["longitude"] <= -96.0, place
    print(f"OK  geocode known city -> {place['resolved_location']}")


def test_geocode_unknown_location_raises():
    try:
        wb.geocode("Zzzznotarealplace")
    except ValueError:
        print("OK  geocode unknown location raises ValueError")
    else:
        raise AssertionError("expected ValueError for an unresolvable location")


def test_get_current_conditions_shape():
    result = wb.get_current_conditions("Chicago, IL")
    for key in ("temperature_f", "feels_like_f", "conditions", "humidity_percent", "wind_speed_mph"):
        assert key in result, f"missing {key} in {result}"
    assert -50 <= result["temperature_f"] <= 130, result
    print(f"OK  get_current_conditions shape -> {result['temperature_f']}F, {result['conditions']}")


def test_get_forecast_days_count():
    result = wb.get_forecast("Chicago, IL", days=3)
    assert len(result["days"]) == 3, result["days"]
    print(f"OK  get_forecast days count -> {len(result['days'])} days")


def test_get_recommendation_near_term():
    tomorrow = (dt.date.today() + dt.timedelta(days=1)).isoformat()
    result = wb.get_recommendation("Seattle, WA", tomorrow)
    assert isinstance(result["umbrella_recommended"], bool), result
    assert isinstance(result["jacket_recommended"], bool), result
    assert len(result["reasoning"]) >= 0
    print(f"OK  get_recommendation near-term -> {result['recommendation']}")


def test_get_recommendation_out_of_range_raises():
    too_far = (dt.date.today() + dt.timedelta(days=30)).isoformat()
    try:
        wb.get_recommendation("Seattle, WA", too_far)
    except ValueError:
        print("OK  get_recommendation out-of-range date raises ValueError")
    else:
        raise AssertionError("expected ValueError for a date beyond the forecast horizon")


if __name__ == "__main__":
    tests = [
        test_geocode_known_city,
        test_geocode_unknown_location_raises,
        test_get_current_conditions_shape,
        test_get_forecast_days_count,
        test_get_recommendation_near_term,
        test_get_recommendation_out_of_range_raises,
    ]
    for test in tests:
        test()
    print(f"\nAll {len(tests)} tests passed.")
