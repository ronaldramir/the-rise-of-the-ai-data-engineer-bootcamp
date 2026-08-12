"""
Wikimedia adapter: destination descriptions + nearby-attraction discovery.

All HTTP calls and response parsing live here - zero FastMCP/MCP awareness,
same role as open_meteo_broker.py. Wikimedia's REST/Action APIs are free
and keyless, but require a descriptive User-Agent identifying the app and
a contact (otherwise requests get throttled) - see WIKIMEDIA_USER_AGENT.
"""

from __future__ import annotations

import requests

REST_SUMMARY_URL = "https://en.wikipedia.org/api/rest_v1/page/summary/{title}"
ACTION_API_URL = "https://en.wikipedia.org/w/api.php"

WIKIMEDIA_USER_AGENT = "CapstoneTripPlanner/1.0 (contact: ronaldramir@gmail.com)"
_HEADERS = {"User-Agent": WIKIMEDIA_USER_AGENT}


def get_page_summary(title: str) -> dict:
    """
    Fetch a short summary/description for a Wikipedia page.

    Args:
        title: Page title, e.g. "Austin, Texas" or "Kyoto".

    Returns:
        A dict with title, extract, url, thumbnail_url.

    Raises:
        ValueError: if the page doesn't exist (404) or the title is empty.
    """
    if not title or not title.strip():
        raise ValueError("A page title is required.")

    url = REST_SUMMARY_URL.format(title=title.strip().replace(" ", "_"))
    try:
        response = requests.get(url, headers=_HEADERS, timeout=10)
        if response.status_code == 404:
            raise ValueError(f"No Wikipedia page found for {title!r}.")
        response.raise_for_status()
    except requests.RequestException as e:
        raise RuntimeError(f"Wikimedia request failed: {e}") from e

    data = response.json()
    thumbnail = data.get("thumbnail") or {}
    return {
        "title": data.get("title"),
        "extract": data.get("extract"),
        "url": (data.get("content_urls") or {}).get("desktop", {}).get("page"),
        "thumbnail_url": thumbnail.get("source"),
    }


def geosearch_nearby(lat: float, lon: float, radius_m: int = 10000, limit: int = 20) -> list[dict]:
    """
    Find Wikipedia pages near a coordinate (attractions, landmarks, parks,
    museums, etc. that have a Wikipedia article with geo-coordinates).

    Args:
        lat: Latitude.
        lon: Longitude.
        radius_m: Search radius in meters, max 10000 (Wikimedia's cap).
        limit: Maximum number of results, max 500.

    Returns:
        A list of dicts: pageid, title, lat, lon, distance_m.
    """
    radius_m = max(10, min(radius_m, 10000))
    params = {
        "action": "query",
        "list": "geosearch",
        "gscoord": f"{lat}|{lon}",
        "gsradius": radius_m,
        "gslimit": limit,
        "format": "json",
    }
    try:
        response = requests.get(ACTION_API_URL, params=params, headers=_HEADERS, timeout=10)
        response.raise_for_status()
    except requests.RequestException as e:
        raise RuntimeError(f"Wikimedia geosearch request failed: {e}") from e

    results = (response.json().get("query") or {}).get("geosearch") or []
    return [
        {
            "pageid": r["pageid"],
            "title": r["title"],
            "lat": r["lat"],
            "lon": r["lon"],
            "distance_m": r.get("dist"),
        }
        for r in results
    ]


def get_extracts(pageids: list[int]) -> dict[int, str]:
    """
    Batch-fetch plain-text intro extracts for a list of page IDs, to avoid
    N individual get_page_summary() calls when classifying/embedding many
    nearby attractions at once (used by seed_data.py).

    Args:
        pageids: List of Wikipedia page IDs (from geosearch_nearby).

    Returns:
        A dict mapping pageid -> extract text (missing/empty pages omitted).
    """
    if not pageids:
        return {}

    params = {
        "action": "query",
        "prop": "extracts",
        "exintro": True,
        "explaintext": True,
        "pageids": "|".join(str(pid) for pid in pageids),
        "format": "json",
    }
    try:
        response = requests.get(ACTION_API_URL, params=params, headers=_HEADERS, timeout=15)
        response.raise_for_status()
    except requests.RequestException as e:
        raise RuntimeError(f"Wikimedia extracts request failed: {e}") from e

    pages = (response.json().get("query") or {}).get("pages") or {}
    extracts = {}
    for page in pages.values():
        extract = page.get("extract")
        pageid = page.get("pageid")
        if extract and pageid:
            extracts[pageid] = extract
    return extracts
