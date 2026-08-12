"""
Local smoke test for planner_broker.py.

No network access needed - imports only planner_broker (never lakebase),
using hand-built fixtures for itinerary items / weather snapshots to check
that the rain/AQI thresholds and packing rules fire as expected.

Run: python test_planner_broker.py
"""

import planner_broker as pb


def test_no_conflicts_when_weather_is_fine():
    items = [{"id": 1, "title": "Hike", "day_date": "2026-06-01", "is_outdoor": True, "status": "scheduled"}]
    weather = {"2026-06-01": {"precipitation_probability_percent": 10, "us_aqi": 30}}
    conflicts = pb.evaluate_weather_conflicts(items, weather)
    assert conflicts == [], conflicts
    print("OK  no conflicts when weather is fine")


def test_rain_conflict_detected():
    items = [{"id": 1, "title": "Hike", "day_date": "2026-06-01", "is_outdoor": True, "status": "scheduled"}]
    weather = {
        "2026-06-01": {"precipitation_probability_percent": 80, "us_aqi": 20},
        "2026-06-02": {"precipitation_probability_percent": 5, "us_aqi": 20},
    }
    conflicts = pb.evaluate_weather_conflicts(items, weather)
    assert len(conflicts) == 1, conflicts
    assert conflicts[0]["item_id"] == 1
    assert "80%" in conflicts[0]["reasoning"][0]
    assert "2026-06-02" in conflicts[0]["suggested_alternative_days"]
    print(f"OK  rain conflict detected -> {conflicts[0]['reasoning']}")


def test_aqi_conflict_detected():
    items = [{"id": 2, "title": "Park picnic", "day_date": "2026-06-01", "is_outdoor": True, "status": "scheduled"}]
    weather = {"2026-06-01": {"precipitation_probability_percent": 0, "us_aqi": 150}}
    conflicts = pb.evaluate_weather_conflicts(items, weather)
    assert len(conflicts) == 1, conflicts
    assert "150" in conflicts[0]["reasoning"][0]
    print(f"OK  AQI conflict detected -> {conflicts[0]['reasoning']}")


def test_indoor_items_never_conflict():
    items = [{"id": 3, "title": "Museum", "day_date": "2026-06-01", "is_outdoor": False, "status": "scheduled"}]
    weather = {"2026-06-01": {"precipitation_probability_percent": 100, "us_aqi": 300}}
    conflicts = pb.evaluate_weather_conflicts(items, weather)
    assert conflicts == [], conflicts
    print("OK  indoor items never conflict")


def test_cancelled_items_ignored():
    items = [{"id": 4, "title": "Hike", "day_date": "2026-06-01", "is_outdoor": True, "status": "cancelled"}]
    weather = {"2026-06-01": {"precipitation_probability_percent": 100, "us_aqi": 300}}
    conflicts = pb.evaluate_weather_conflicts(items, weather)
    assert conflicts == [], conflicts
    print("OK  cancelled items ignored")


def test_packing_suggestions_rain_and_cold():
    weather_days = [
        {"precipitation_probability_percent": 60, "temp_high_f": 55, "temp_low_f": 40, "us_aqi": 30, "uv_index_max": 2, "conditions": "Moderate rain"},
    ]
    suggestions = pb.build_packing_suggestions(weather_days)
    names = {s["item_name"] for s in suggestions}
    assert "Umbrella" in names, suggestions
    assert "Rain jacket" in names, suggestions
    assert "Warm layers" in names, suggestions
    assert "Sunscreen" not in names, suggestions
    for base_item, _, _ in pb.BASE_PACKING_ITEMS:
        assert base_item in names, f"missing base item {base_item}"
    print(f"OK  packing suggestions rain+cold -> {sorted(names)}")


def test_packing_suggestions_hot_and_smoky():
    weather_days = [
        {"precipitation_probability_percent": 0, "temp_high_f": 95, "temp_low_f": 70, "us_aqi": 160, "uv_index_max": 9, "conditions": "Clear sky"},
    ]
    suggestions = pb.build_packing_suggestions(weather_days)
    names = {s["item_name"] for s in suggestions}
    assert "Sunscreen" in names, suggestions
    assert "Face mask" in names, suggestions
    assert "Umbrella" not in names, suggestions
    assert "Warm layers" not in names, suggestions
    print(f"OK  packing suggestions hot+smoky -> {sorted(names)}")


if __name__ == "__main__":
    tests = [
        test_no_conflicts_when_weather_is_fine,
        test_rain_conflict_detected,
        test_aqi_conflict_detected,
        test_indoor_items_never_conflict,
        test_cancelled_items_ignored,
        test_packing_suggestions_rain_and_cold,
        test_packing_suggestions_hot_and_smoky,
    ]
    for test in tests:
        test()
    print(f"\nAll {len(tests)} tests passed.")
