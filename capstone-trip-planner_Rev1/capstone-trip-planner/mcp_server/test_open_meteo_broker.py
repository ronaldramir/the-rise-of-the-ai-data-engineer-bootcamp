"""
Local smoke test for open_meteo_broker.py.

Plain assert/print script (no pytest dependency), mirrors
weather-mcp-server/mcp_server/test_weather_broker.py's convention. Imports
only open_meteo_broker - never lakebase or databricks.sdk - so it runs
against the real Open-Meteo APIs with zero Databricks credentials.

Run: python test_open_meteo_broker.py
"""

import open_meteo_broker as ob


def test_geocode_known_city():
    place = ob.geocode("Austin, TX")
    assert 29.0 <= place["latitude"] <= 31.0, place
    assert -99.0 <= place["longitude"] <= -96.0, place
    print(f"OK  geocode known city -> {place['resolved_location']}")


def test_geocode_unknown_location_raises():
    try:
        ob.geocode("Zzzznotarealplace")
    except ValueError:
        print("OK  geocode unknown location raises ValueError")
    else:
        raise AssertionError("expected ValueError for an unresolvable location")


def test_get_forecast_days_count():
    place = ob.geocode("Chicago, IL")
    days = ob.get_forecast(place["latitude"], place["longitude"], days=3)
    assert len(days) == 3, days
    for key in ("date", "temp_high_f", "temp_low_f", "precipitation_probability_percent", "wind_speed_mph", "conditions"):
        assert key in days[0], f"missing {key} in {days[0]}"
    print(f"OK  get_forecast days count -> {len(days)} days")


def test_get_air_quality_shape():
    place = ob.geocode("Los Angeles, CA")
    days = ob.get_air_quality(place["latitude"], place["longitude"], days=2)
    assert len(days) >= 1, days
    first = days[0]
    for key in ("date", "us_aqi", "pm2_5", "pm10", "uv_index_max"):
        assert key in first, f"missing {key} in {first}"
    if first["us_aqi"] is not None:
        assert 0 <= first["us_aqi"] <= 500, first
    print(f"OK  get_air_quality shape -> us_aqi={first['us_aqi']}")


def test_get_forecast_and_air_quality_merged():
    place = ob.geocode("Denver, CO")
    days = ob.get_forecast_and_air_quality(place["latitude"], place["longitude"], days=3)
    assert len(days) == 3, days
    for key in ("date", "temp_high_f", "us_aqi", "conditions"):
        assert key in days[0], f"missing {key} in {days[0]}"
    print(f"OK  get_forecast_and_air_quality merged -> {len(days)} days")


if __name__ == "__main__":
    tests = [
        test_geocode_known_city,
        test_geocode_unknown_location_raises,
        test_get_forecast_days_count,
        test_get_air_quality_shape,
        test_get_forecast_and_air_quality_merged,
    ]
    for test in tests:
        test()
    print(f"\nAll {len(tests)} tests passed.")
