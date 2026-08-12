"""
Local smoke test for wikimedia_broker.py.

Plain assert/print script (no pytest dependency). Imports only
wikimedia_broker - never lakebase or databricks.sdk - so it runs against
the real Wikimedia APIs with zero Databricks credentials.

Run: python test_wikimedia_broker.py
"""

import wikimedia_broker as wm


def test_get_page_summary_known_page():
    summary = wm.get_page_summary("Austin, Texas")
    assert summary["extract"], summary
    assert summary["url"], summary
    print(f"OK  get_page_summary known page -> {summary['title']!r} ({len(summary['extract'])} chars)")


def test_get_page_summary_unknown_page_raises():
    try:
        wm.get_page_summary("Zzzznotarealwikipediapage12345")
    except ValueError:
        print("OK  get_page_summary unknown page raises ValueError")
    else:
        raise AssertionError("expected ValueError for a nonexistent page")


def test_geosearch_nearby_returns_results():
    # Austin, TX coordinates
    results = wm.geosearch_nearby(30.2672, -97.7431, radius_m=10000, limit=10)
    assert len(results) >= 1, results
    for key in ("pageid", "title", "lat", "lon"):
        assert key in results[0], f"missing {key} in {results[0]}"
    print(f"OK  geosearch_nearby -> {len(results)} results near Austin")


def test_get_extracts_batch():
    results = wm.geosearch_nearby(30.2672, -97.7431, radius_m=10000, limit=5)
    pageids = [r["pageid"] for r in results]
    extracts = wm.get_extracts(pageids)
    assert isinstance(extracts, dict)
    assert len(extracts) >= 1, extracts
    print(f"OK  get_extracts batch -> {len(extracts)}/{len(pageids)} pages had extracts")


if __name__ == "__main__":
    tests = [
        test_get_page_summary_known_page,
        test_get_page_summary_unknown_page_raises,
        test_geosearch_nearby_returns_results,
        test_get_extracts_batch,
    ]
    for test in tests:
        test()
    print(f"\nAll {len(tests)} tests passed.")
