"""
AI Trip and Outdoor Activity Planner - MCP server.

Exposes trip-planning tools over MCP (Model Context Protocol) so a
Databricks Agent Bricks agent (or any MCP client) can call them to look up
destinations/weather/activities and read/write a user's trips. Same
3-layer pattern as weather-mcp-server/mcp_server/weather_mcp_server.py:
this file is a thin MCP layer, all external HTTP calls live in
open_meteo_broker.py/wikimedia_broker.py, all deterministic
conflict/packing rules live in planner_broker.py, and all Postgres access
goes through lakebase.py.

The agent itself decides *what* itinerary to build (which activity goes on
which day, what to do about a weather conflict) - these tools only expose
data (weather, nearby activities via semantic search) and deterministic
writes (add/move/remove an itinerary item, upsert a weather snapshot).
There is no single "generate the whole itinerary" tool - see the system
prompt in README.md for how the agent is expected to orchestrate these
tools into a day-by-day plan.

Deploy this as its own Databricks App (app.yaml + this FastMCP entrypoint),
separate from dashboard/app.py, so an Agent Bricks agent (or any MCP
client) can register its URL as an external MCP server.

Run locally:
    python trip_mcp_server.py
"""

from __future__ import annotations

import json
import logging
import os
from contextvars import ContextVar

from fastmcp import FastMCP
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request

import embeddings
import lakebase
import open_meteo_broker
import planner_broker
import wikimedia_broker

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("trip-mcp-server")

mcp = FastMCP("trip-planner")

# Populated by RequestContextMiddleware on each incoming request, so
# get_current_user() can report the actual end user (not the service
# principal running the Databricks App). Same pattern as
# weather-mcp-server/mcp_server/query_log.py.
_request_context: ContextVar[dict] = ContextVar("request_context", default={})


class RequestContextMiddleware(BaseHTTPMiddleware):
    """Middleware to capture HTTP headers containing end-user identity, for logging only."""

    async def dispatch(self, request: Request, call_next):
        _request_context.set(
            {
                "x-forwarded-user": request.headers.get("x-forwarded-user"),
                "x-forwarded-email": request.headers.get("x-forwarded-email"),
            }
        )
        return await call_next(request)


def _vec(embedding: list[float] | None) -> str | None:
    """Format an embedding for interpolation as a `%s::vector` SQL param."""
    return str(embedding) if embedding is not None else None


def _classify_attraction(title: str, extract: str) -> tuple[str, bool]:
    """
    Heuristic category/indoor-outdoor classification for a Wikipedia
    attraction, from keywords in its title/extract. Used by
    resolve_destination() (on-demand) and seed_data.py (batch seeding).
    """
    text = f"{title} {extract}".lower()
    outdoor_keywords = ("park", "trail", "garden", "beach", "hike", "hiking", "mountain", "lake", "forest", "falls", "trailhead", "peak", "river", "canyon")
    indoor_keywords = ("museum", "gallery", "cathedral", "market", "temple", "shrine", "church", "theater", "theatre", "aquarium", "library")

    is_outdoor = any(k in text for k in outdoor_keywords) and not any(k in text for k in indoor_keywords)

    if any(k in text for k in ("museum", "gallery")):
        category = "museum"
    elif any(k in text for k in ("park", "garden")):
        category = "park"
    elif any(k in text for k in ("trail", "hike", "hiking", "mountain", "peak")):
        category = "hike"
    elif any(k in text for k in ("temple", "shrine", "cathedral", "church")):
        category = "landmark"
    elif "market" in text:
        category = "food"
    else:
        category = "attraction"

    return category, is_outdoor


# ---------------------------------------------------------------------------
# Users
# ---------------------------------------------------------------------------


@mcp.tool
def upsert_user_profile(email: str, display_name: str | None = None, interests: str | None = None) -> dict:
    """
    Create or update a user's profile. Call this at the start of a
    conversation once you know the user's email, and again whenever they
    reveal new travel interests/preferences (e.g. "I love hiking and
    street food") - free-text interests get embedded for semantic
    retrieval in search_activities.

    Args:
        email: The user's email, used as their stable identifier.
        display_name: Optional display name.
        interests: Optional free-text description of travel interests/preferences.

    Returns:
        {"status": "success", "user_id": int, "email": str, ...} or
        {"status": "error", "message": ...}.
    """
    try:
        if not email or not email.strip():
            raise ValueError("email is required.")
        email = email.strip().lower()

        embedding = embeddings.embed_text(interests) if interests else None

        rows = lakebase.run_write_returning(
            """
            INSERT INTO users (email, display_name, interests, interests_embedding)
            VALUES (%s, %s, %s, %s::vector)
            ON CONFLICT (email) DO UPDATE SET
                display_name = COALESCE(EXCLUDED.display_name, users.display_name),
                interests = COALESCE(EXCLUDED.interests, users.interests),
                interests_embedding = COALESCE(EXCLUDED.interests_embedding, users.interests_embedding)
            RETURNING id, email, display_name, interests, created_at
            """,
            (email, display_name, interests, _vec(embedding)),
        )
        result = dict(rows[0])
        result["user_id"] = result.pop("id")
        result["status"] = "success"
        return result
    except Exception as e:
        logger.exception(f"upsert_user_profile failed for {email!r}")
        return {"status": "error", "message": str(e)}


@mcp.tool
def get_current_user() -> dict:
    """
    Return the identity Databricks attached to the current MCP request (if
    any), for debugging/logging - not the same as a registered app user
    (use upsert_user_profile/list_trips with an explicit email for that).

    Returns:
        {"status": "success", "forwarded_user": str|None, "forwarded_email": str|None}.
    """
    try:
        headers = _request_context.get()
        return {
            "status": "success",
            "forwarded_user": headers.get("x-forwarded-user"),
            "forwarded_email": headers.get("x-forwarded-email"),
        }
    except Exception as e:
        return {"status": "error", "message": str(e)}


# ---------------------------------------------------------------------------
# Destinations
# ---------------------------------------------------------------------------


@mcp.tool
def resolve_destination(name: str) -> dict:
    """
    Look up a destination by name in the catalog; if it's not there yet,
    geocode it (Open-Meteo), fetch a description (Wikimedia), embed the
    description, and add it to the catalog.

    Args:
        name: Destination name, e.g. "Austin, TX" or "Kyoto, Japan".

    Returns:
        {"status": "success", "destination_id": int, "name": str,
        "country": str, "latitude": float, "longitude": float,
        "description": str} or {"status": "error", "message": ...}.
    """
    try:
        if not name or not name.strip():
            raise ValueError("name is required.")
        name = name.strip()

        existing = lakebase.run_query(
            "SELECT id, name, country, latitude, longitude, description FROM destinations WHERE name = %s",
            (name,),
        )
        if existing:
            result = dict(existing[0])
            result["destination_id"] = result.pop("id")
            result["status"] = "success"
            return result

        place = open_meteo_broker.geocode(name)
        try:
            summary = wikimedia_broker.get_page_summary(place["resolved_location"] or place["name"])
            description = summary["extract"]
            source_url = summary["url"]
        except ValueError:
            description = None
            source_url = None

        embedding = embeddings.embed_text(description) if description else None

        rows = lakebase.run_write_returning(
            """
            INSERT INTO destinations (name, country, latitude, longitude, description, description_embedding, source_url)
            VALUES (%s, %s, %s, %s, %s, %s::vector, %s)
            ON CONFLICT (name) DO UPDATE SET name = EXCLUDED.name
            RETURNING id, name, country, latitude, longitude, description
            """,
            (name, place.get("country"), place["latitude"], place["longitude"], description, _vec(embedding), source_url),
        )
        result = dict(rows[0])
        result["destination_id"] = result.pop("id")
        result["status"] = "success"
        return result
    except Exception as e:
        logger.exception(f"resolve_destination failed for {name!r}")
        return {"status": "error", "message": f"Could not resolve destination {name}: {e}"}


@mcp.tool
def search_destinations(query: str, limit: int = 5) -> dict:
    """
    Semantic search over the destination catalog by description
    similarity - use this when the user describes what they want (e.g.
    "somewhere with mountains and hiking") rather than naming a specific
    place.

    Args:
        query: Natural-language description of what the user wants.
        limit: Maximum number of results (default 5).

    Returns:
        {"status": "success", "results": [{destination_id, name, country,
        description, similarity}, ...]} or {"status": "error", ...}.
    """
    try:
        if not query or not query.strip():
            raise ValueError("query is required.")
        embedding = embeddings.embed_text(query)
        vec = _vec(embedding)

        rows = lakebase.run_query(
            """
            SELECT id, name, country, description,
                   1 - (description_embedding <=> %s::vector) AS similarity
            FROM destinations
            WHERE description_embedding IS NOT NULL
            ORDER BY description_embedding <=> %s::vector
            LIMIT %s
            """,
            (vec, vec, limit),
        )
        results = []
        for r in rows:
            r = dict(r)
            r["destination_id"] = r.pop("id")
            results.append(r)
        return {"status": "success", "results": results}
    except Exception as e:
        logger.exception(f"search_destinations failed for {query!r}")
        return {"status": "error", "message": str(e)}


@mcp.tool
def get_destination_weather(destination_id: int, days: int = 7) -> dict:
    """
    Fetch a combined weather + air-quality forecast for a destination and
    store it in weather_snapshots (so check_weather_conflicts and
    generate_packing_list can use it later without re-fetching).

    Args:
        destination_id: The destination's catalog ID.
        days: Number of days to forecast, 1-16 (default 7).

    Returns:
        {"status": "success", "destination_id": int, "days": [...]} or
        {"status": "error", "message": ...}.
    """
    try:
        dest_rows = lakebase.run_query(
            "SELECT id, name, latitude, longitude FROM destinations WHERE id = %s", (destination_id,)
        )
        if not dest_rows:
            raise ValueError(f"No destination with id {destination_id}.")
        dest = dest_rows[0]

        forecast_days = open_meteo_broker.get_forecast_and_air_quality(dest["latitude"], dest["longitude"], days)

        for day in forecast_days:
            lakebase.run_write(
                """
                INSERT INTO weather_snapshots
                    (destination_id, snapshot_date, temp_high_f, temp_low_f,
                     precipitation_probability_percent, conditions, wind_speed_mph,
                     us_aqi, pm2_5, pm10, uv_index_max, raw_json)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                """,
                (
                    destination_id,
                    day["date"],
                    day["temp_high_f"],
                    day["temp_low_f"],
                    day["precipitation_probability_percent"],
                    day["conditions"],
                    day["wind_speed_mph"],
                    day["us_aqi"],
                    day["pm2_5"],
                    day["pm10"],
                    day["uv_index_max"],
                    json.dumps(day),
                ),
            )

        return {"status": "success", "destination_id": destination_id, "resolved_location": dest["name"], "days": forecast_days}
    except Exception as e:
        logger.exception(f"get_destination_weather failed for destination_id={destination_id!r}")
        return {"status": "error", "message": str(e)}


@mcp.tool
def search_nearby_attractions(destination_id: int, limit: int = 10) -> dict:
    """
    Find real nearby attractions (from Wikimedia) for a destination -
    read-only, does not write to the activities catalog. Use
    search_activities instead for semantic search over the activities
    already in the catalog.

    Args:
        destination_id: The destination's catalog ID.
        limit: Maximum number of attractions (default 10).

    Returns:
        {"status": "success", "attractions": [{title, distance_m, extract}, ...]}
        or {"status": "error", ...}.
    """
    try:
        dest_rows = lakebase.run_query("SELECT latitude, longitude FROM destinations WHERE id = %s", (destination_id,))
        if not dest_rows:
            raise ValueError(f"No destination with id {destination_id}.")
        dest = dest_rows[0]

        nearby = wikimedia_broker.geosearch_nearby(dest["latitude"], dest["longitude"], limit=limit)
        extracts = wikimedia_broker.get_extracts([n["pageid"] for n in nearby])

        attractions = [
            {"title": n["title"], "distance_m": n["distance_m"], "extract": extracts.get(n["pageid"], "")}
            for n in nearby
        ]
        return {"status": "success", "attractions": attractions}
    except Exception as e:
        logger.exception(f"search_nearby_attractions failed for destination_id={destination_id!r}")
        return {"status": "error", "message": str(e)}


# ---------------------------------------------------------------------------
# Activities
# ---------------------------------------------------------------------------


@mcp.tool
def search_activities(query: str, destination_id: int | None = None, is_outdoor: bool | None = None, limit: int = 10) -> dict:
    """
    Semantic search over the activities catalog - the core retrieval tool
    for building an itinerary. Formulate `query` from the user's stated
    interests/notes plus current conditions (e.g. "quiet indoor activity"
    if it's raining that day).

    Args:
        query: Natural-language description of the kind of activity wanted.
        destination_id: Optional, restrict results to one destination.
        is_outdoor: Optional, filter to outdoor (True) or indoor (False) activities.
        limit: Maximum number of results (default 10).

    Returns:
        {"status": "success", "results": [{activity_id, name, category,
        description, is_outdoor, duration_minutes, similarity}, ...]} or
        {"status": "error", ...}.
    """
    try:
        if not query or not query.strip():
            raise ValueError("query is required.")
        embedding = embeddings.embed_text(query)
        vec = _vec(embedding)

        filters = ["description_embedding IS NOT NULL"]
        params: list = [vec]
        if destination_id is not None:
            filters.append("destination_id = %s")
            params.append(destination_id)
        if is_outdoor is not None:
            filters.append("is_outdoor = %s")
            params.append(is_outdoor)

        where_clause = " AND ".join(filters)
        params += [vec, limit]

        rows = lakebase.run_query(
            f"""
            SELECT id, name, category, description, is_outdoor, duration_minutes,
                   1 - (description_embedding <=> %s::vector) AS similarity
            FROM activities
            WHERE {where_clause}
            ORDER BY description_embedding <=> %s::vector
            LIMIT %s
            """,
            tuple(params),
        )
        results = []
        for r in rows:
            r = dict(r)
            r["activity_id"] = r.pop("id")
            results.append(r)
        return {"status": "success", "results": results}
    except Exception as e:
        logger.exception(f"search_activities failed for {query!r}")
        return {"status": "error", "message": str(e)}


@mcp.tool
def list_activities(destination_id: int, category: str | None = None, is_outdoor: bool | None = None, limit: int = 50) -> dict:
    """
    Plain (non-semantic) listing of catalog activities for a destination,
    optionally filtered - use this to browse everything available, rather
    than searching by similarity.

    Args:
        destination_id: The destination's catalog ID.
        category: Optional exact category filter (e.g. "hike", "museum").
        is_outdoor: Optional outdoor/indoor filter.
        limit: Maximum number of results (default 50).

    Returns:
        {"status": "success", "results": [...]} or {"status": "error", ...}.
    """
    try:
        filters = ["destination_id = %s"]
        params: list = [destination_id]
        if category:
            filters.append("category = %s")
            params.append(category)
        if is_outdoor is not None:
            filters.append("is_outdoor = %s")
            params.append(is_outdoor)
        params.append(limit)

        rows = lakebase.run_query(
            f"""
            SELECT id, name, category, description, is_outdoor, duration_minutes
            FROM activities
            WHERE {' AND '.join(filters)}
            ORDER BY name
            LIMIT %s
            """,
            tuple(params),
        )
        results = []
        for r in rows:
            r = dict(r)
            r["activity_id"] = r.pop("id")
            results.append(r)
        return {"status": "success", "results": results}
    except Exception as e:
        logger.exception(f"list_activities failed for destination_id={destination_id!r}")
        return {"status": "error", "message": str(e)}


# ---------------------------------------------------------------------------
# Trips
# ---------------------------------------------------------------------------


@mcp.tool
def create_trip(user_email: str, destination_name: str, start_date: str, end_date: str, title: str | None = None, notes: str | None = None) -> dict:
    """
    Create a new trip for a user. Resolves the destination (adding it to
    the catalog if needed) and ensures the user exists.

    Args:
        user_email: The user's email (their stable identifier).
        destination_name: Destination name, e.g. "Kyoto, Japan".
        start_date: ISO date "YYYY-MM-DD".
        end_date: ISO date "YYYY-MM-DD", must be >= start_date.
        title: Optional trip title.
        notes: Optional free-text notes/preferences for this trip, embedded for retrieval.

    Returns:
        {"status": "success", "trip_id": int, ...} or {"status": "error", ...}.
    """
    try:
        if end_date < start_date:
            raise ValueError(f"end_date {end_date} is before start_date {start_date}.")

        user = upsert_user_profile(user_email)
        if user["status"] != "success":
            raise RuntimeError(f"Could not resolve user {user_email}: {user['message']}")

        dest = resolve_destination(destination_name)
        if dest["status"] != "success":
            raise RuntimeError(f"Could not resolve destination {destination_name}: {dest['message']}")

        embedding = embeddings.embed_text(notes) if notes else None

        rows = lakebase.run_write_returning(
            """
            INSERT INTO trips (user_id, destination_id, title, start_date, end_date, notes, notes_embedding)
            VALUES (%s, %s, %s, %s, %s, %s, %s::vector)
            RETURNING id, title, start_date, end_date, notes, status
            """,
            (user["user_id"], dest["destination_id"], title, start_date, end_date, notes, _vec(embedding)),
        )
        result = dict(rows[0])
        result["trip_id"] = result.pop("id")
        result["destination_id"] = dest["destination_id"]
        result["destination_name"] = dest["name"]
        result["status"] = "success"
        return result
    except Exception as e:
        logger.exception(f"create_trip failed for {user_email!r}/{destination_name!r}")
        return {"status": "error", "message": str(e)}


@mcp.tool
def get_trip(trip_id: int) -> dict:
    """
    Fetch full trip details: destination, itinerary grouped by day,
    packing list, and the most recent weather snapshot per date in the
    trip's range.

    Args:
        trip_id: The trip's ID.

    Returns:
        {"status": "success", "trip": {...}, "destination": {...},
        "itinerary": [...], "packing_list": [...], "weather": [...]} or
        {"status": "error", ...}.
    """
    try:
        trip_rows = lakebase.run_query(
            """
            SELECT t.id, t.title, t.start_date, t.end_date, t.notes, t.status,
                   d.id AS destination_id, d.name AS destination_name, d.country
            FROM trips t JOIN destinations d ON d.id = t.destination_id
            WHERE t.id = %s
            """,
            (trip_id,),
        )
        if not trip_rows:
            raise ValueError(f"No trip with id {trip_id}.")
        trip = dict(trip_rows[0])

        itinerary = lakebase.run_query(
            """
            SELECT id AS item_id, day_date, start_time, title, category, is_outdoor, status, sort_order, reasoning
            FROM itinerary_items
            WHERE trip_id = %s
            ORDER BY day_date, sort_order
            """,
            (trip_id,),
        )

        packing_list = lakebase.run_query(
            """
            SELECT id AS item_id, item_name, category, quantity, reasoning, is_packed, source
            FROM packing_items
            WHERE trip_id = %s
            ORDER BY category, item_name
            """,
            (trip_id,),
        )

        weather = lakebase.run_query(
            """
            SELECT DISTINCT ON (snapshot_date)
                   snapshot_date, temp_high_f, temp_low_f, precipitation_probability_percent,
                   conditions, wind_speed_mph, us_aqi, pm2_5, pm10, uv_index_max
            FROM weather_snapshots
            WHERE destination_id = %s AND snapshot_date BETWEEN %s AND %s
            ORDER BY snapshot_date, captured_at DESC
            """,
            (trip["destination_id"], trip["start_date"], trip["end_date"]),
        )

        return {
            "status": "success",
            "trip": {"trip_id": trip["id"], "title": trip["title"], "start_date": str(trip["start_date"]),
                      "end_date": str(trip["end_date"]), "notes": trip["notes"], "status": trip["status"]},
            "destination": {"destination_id": trip["destination_id"], "name": trip["destination_name"], "country": trip["country"]},
            "itinerary": [dict(i) for i in itinerary],
            "packing_list": [dict(p) for p in packing_list],
            "weather": [dict(w) for w in weather],
        }
    except Exception as e:
        logger.exception(f"get_trip failed for trip_id={trip_id!r}")
        return {"status": "error", "message": str(e)}


@mcp.tool
def list_trips(user_email: str) -> dict:
    """
    List a user's trips, most recently created first.

    Args:
        user_email: The user's email.

    Returns:
        {"status": "success", "trips": [{trip_id, title, destination_name,
        start_date, end_date, status}, ...]} or {"status": "error", ...}.
    """
    try:
        rows = lakebase.run_query(
            """
            SELECT t.id AS trip_id, t.title, t.start_date, t.end_date, t.status, d.name AS destination_name
            FROM trips t
            JOIN users u ON u.id = t.user_id
            JOIN destinations d ON d.id = t.destination_id
            WHERE u.email = %s
            ORDER BY t.created_at DESC
            """,
            (user_email.strip().lower(),),
        )
        return {"status": "success", "trips": [dict(r) for r in rows]}
    except Exception as e:
        logger.exception(f"list_trips failed for {user_email!r}")
        return {"status": "error", "message": str(e)}


@mcp.tool
def update_trip_notes(trip_id: int, notes: str) -> dict:
    """
    Update a trip's free-text notes and recompute its embedding - call
    this when the user reveals a new preference partway through planning.

    Args:
        trip_id: The trip's ID.
        notes: The new notes text (replaces the previous notes).

    Returns:
        {"status": "success", "trip_id": int, "notes": str} or {"status": "error", ...}.
    """
    try:
        embedding = embeddings.embed_text(notes) if notes else None
        rows = lakebase.run_write_returning(
            """
            UPDATE trips SET notes = %s, notes_embedding = %s::vector, updated_at = NOW()
            WHERE id = %s
            RETURNING id, notes
            """,
            (notes, _vec(embedding), trip_id),
        )
        if not rows:
            raise ValueError(f"No trip with id {trip_id}.")
        return {"status": "success", "trip_id": trip_id, "notes": rows[0]["notes"]}
    except Exception as e:
        logger.exception(f"update_trip_notes failed for trip_id={trip_id!r}")
        return {"status": "error", "message": str(e)}


# ---------------------------------------------------------------------------
# Itinerary
# ---------------------------------------------------------------------------


@mcp.tool
def add_itinerary_item(
    trip_id: int,
    day_date: str,
    title: str,
    category: str | None = None,
    is_outdoor: bool = False,
    start_time: str | None = None,
    activity_id: int | None = None,
    reasoning: str | None = None,
) -> dict:
    """
    Add one item to a trip's itinerary. This is how the agent builds a
    day-by-day itinerary - call it once per activity you decide to
    schedule, after gathering context with get_destination_weather and
    search_activities.

    Args:
        trip_id: The trip's ID.
        day_date: ISO date "YYYY-MM-DD", must fall within the trip's range.
        title: Human-readable activity title.
        category: Optional category (e.g. "hike", "museum", "food").
        is_outdoor: Whether this is an outdoor activity (affects weather-conflict checks).
        start_time: Optional "HH:MM" time.
        activity_id: Optional catalog activity ID this item is based on.
        reasoning: Optional short note on why this was scheduled here.

    Returns:
        {"status": "success", "item_id": int, ...} or {"status": "error", ...}.
    """
    try:
        next_sort = lakebase.run_query(
            "SELECT COALESCE(MAX(sort_order), -1) + 1 AS next_sort FROM itinerary_items WHERE trip_id = %s AND day_date = %s",
            (trip_id, day_date),
        )[0]["next_sort"]

        rows = lakebase.run_write_returning(
            """
            INSERT INTO itinerary_items
                (trip_id, activity_id, day_date, start_time, title, category, is_outdoor, sort_order, reasoning)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
            RETURNING id, day_date, start_time, title, category, is_outdoor, status, sort_order, reasoning
            """,
            (trip_id, activity_id, day_date, start_time, title, category, is_outdoor, next_sort, reasoning),
        )
        result = dict(rows[0])
        result["item_id"] = result.pop("id")
        result["status"] = "success"
        return result
    except Exception as e:
        logger.exception(f"add_itinerary_item failed for trip_id={trip_id!r}")
        return {"status": "error", "message": str(e)}


@mcp.tool
def move_itinerary_item(
    item_id: int,
    new_day_date: str | None = None,
    new_start_time: str | None = None,
    new_sort_order: int | None = None,
    reasoning: str = "",
) -> dict:
    """
    Reschedule an existing itinerary item to a new day/time. Marks it
    status='rescheduled' and persists `reasoning` so the trip's history
    explains why - always call this (rather than remove + add) when
    responding to a weather conflict from check_weather_conflicts, citing
    the concrete number (rain % or AQI) in `reasoning`.

    Args:
        item_id: The itinerary item's ID.
        new_day_date: New ISO date, if changing the day.
        new_start_time: New "HH:MM" time, if changing the time.
        new_sort_order: New position within the day, if reordering.
        reasoning: Required explanation of why this was moved.

    Returns:
        {"status": "success", "item_id": int, ...} or {"status": "error", ...}.
    """
    try:
        if not reasoning or not reasoning.strip():
            raise ValueError("reasoning is required when moving an itinerary item.")

        current = lakebase.run_query(
            "SELECT day_date, start_time, sort_order FROM itinerary_items WHERE id = %s", (item_id,)
        )
        if not current:
            raise ValueError(f"No itinerary item with id {item_id}.")
        current = current[0]

        rows = lakebase.run_write_returning(
            """
            UPDATE itinerary_items
            SET day_date = %s, start_time = %s, sort_order = %s, status = 'rescheduled',
                reasoning = %s, updated_at = NOW()
            WHERE id = %s
            RETURNING id, day_date, start_time, title, status, sort_order, reasoning
            """,
            (
                new_day_date or current["day_date"],
                new_start_time if new_start_time is not None else current["start_time"],
                new_sort_order if new_sort_order is not None else current["sort_order"],
                reasoning,
                item_id,
            ),
        )
        result = dict(rows[0])
        result["item_id"] = result.pop("id")
        result["status"] = "success"
        return result
    except Exception as e:
        logger.exception(f"move_itinerary_item failed for item_id={item_id!r}")
        return {"status": "error", "message": str(e)}


@mcp.tool
def remove_itinerary_item(item_id: int, reasoning: str | None = None) -> dict:
    """
    Remove an itinerary item. This is a soft delete (status='cancelled')
    so the reasoning is preserved and get_itinerary_changes can still
    explain why it was removed.

    Args:
        item_id: The itinerary item's ID.
        reasoning: Optional explanation of why this was removed.

    Returns:
        {"status": "success", "item_id": int} or {"status": "error", ...}.
    """
    try:
        rows = lakebase.run_write_returning(
            """
            UPDATE itinerary_items SET status = 'cancelled', reasoning = %s, updated_at = NOW()
            WHERE id = %s
            RETURNING id
            """,
            (reasoning, item_id),
        )
        if not rows:
            raise ValueError(f"No itinerary item with id {item_id}.")
        return {"status": "success", "item_id": item_id}
    except Exception as e:
        logger.exception(f"remove_itinerary_item failed for item_id={item_id!r}")
        return {"status": "error", "message": str(e)}


@mcp.tool
def check_weather_conflicts(trip_id: int) -> dict:
    """
    Check the trip's scheduled outdoor itinerary items against stored
    weather snapshots for conflicts (rain >= 40% or US AQI > 100). Call
    this before reporting a trip's status, or whenever weather might have
    changed. Applies fixed thresholds and explains which one fired - it
    does NOT reschedule anything itself; decide what to do with the
    results and call move_itinerary_item yourself.

    Args:
        trip_id: The trip's ID.

    Returns:
        {"status": "success", "conflicts": [{item_id, title, day_date,
        reasoning, suggested_alternative_days}, ...]} or {"status": "error", ...}.
    """
    try:
        trip_rows = lakebase.run_query("SELECT destination_id, start_date, end_date FROM trips WHERE id = %s", (trip_id,))
        if not trip_rows:
            raise ValueError(f"No trip with id {trip_id}.")
        trip = trip_rows[0]

        items = lakebase.run_query(
            "SELECT id, title, day_date, is_outdoor, status FROM itinerary_items WHERE trip_id = %s",
            (trip_id,),
        )
        items = [dict(i) for i in items]
        for i in items:
            i["day_date"] = str(i["day_date"])

        weather_rows = lakebase.run_query(
            """
            SELECT DISTINCT ON (snapshot_date) snapshot_date, precipitation_probability_percent, us_aqi
            FROM weather_snapshots
            WHERE destination_id = %s AND snapshot_date BETWEEN %s AND %s
            ORDER BY snapshot_date, captured_at DESC
            """,
            (trip["destination_id"], trip["start_date"], trip["end_date"]),
        )
        weather_by_date = {str(w["snapshot_date"]): dict(w) for w in weather_rows}

        conflicts = planner_broker.evaluate_weather_conflicts(items, weather_by_date)
        return {"status": "success", "conflicts": conflicts}
    except Exception as e:
        logger.exception(f"check_weather_conflicts failed for trip_id={trip_id!r}")
        return {"status": "error", "message": str(e)}


@mcp.tool
def get_itinerary_changes(trip_id: int) -> dict:
    """
    List all rescheduled/cancelled itinerary items for a trip with their
    reasoning, most recently changed first - use this to answer "why did
    you move/remove X?" questions.

    Args:
        trip_id: The trip's ID.

    Returns:
        {"status": "success", "changes": [...]} or {"status": "error", ...}.
    """
    try:
        rows = lakebase.run_query(
            """
            SELECT id AS item_id, title, day_date, status, reasoning, updated_at
            FROM itinerary_items
            WHERE trip_id = %s AND status IN ('rescheduled', 'cancelled')
            ORDER BY updated_at DESC
            """,
            (trip_id,),
        )
        return {"status": "success", "changes": [dict(r) for r in rows]}
    except Exception as e:
        logger.exception(f"get_itinerary_changes failed for trip_id={trip_id!r}")
        return {"status": "error", "message": str(e)}


# ---------------------------------------------------------------------------
# Packing list
# ---------------------------------------------------------------------------


@mcp.tool
def generate_packing_list(trip_id: int) -> dict:
    """
    Generate packing-list suggestions from the trip's stored weather
    snapshots (rain -> umbrella/rain jacket, cold -> warm layers, heat/UV
    -> sunscreen, poor AQI -> mask, snow -> boots, plus a base list) and
    upsert them into packing_items. Call get_destination_weather first if
    the trip has no weather snapshots yet.

    Args:
        trip_id: The trip's ID.

    Returns:
        {"status": "success", "packing_list": [...]} or {"status": "error", ...}.
    """
    try:
        trip_rows = lakebase.run_query("SELECT destination_id, start_date, end_date FROM trips WHERE id = %s", (trip_id,))
        if not trip_rows:
            raise ValueError(f"No trip with id {trip_id}.")
        trip = trip_rows[0]

        weather_rows = lakebase.run_query(
            """
            SELECT DISTINCT ON (snapshot_date)
                   temp_high_f, temp_low_f, precipitation_probability_percent, us_aqi, uv_index_max, conditions
            FROM weather_snapshots
            WHERE destination_id = %s AND snapshot_date BETWEEN %s AND %s
            ORDER BY snapshot_date, captured_at DESC
            """,
            (trip["destination_id"], trip["start_date"], trip["end_date"]),
        )
        if not weather_rows:
            raise ValueError("No weather data for this trip yet - call get_destination_weather first.")

        suggestions = planner_broker.build_packing_suggestions([dict(w) for w in weather_rows])

        for item in suggestions:
            lakebase.run_write(
                """
                INSERT INTO packing_items (trip_id, item_name, category, quantity, reasoning, source)
                VALUES (%s, %s, %s, %s, %s, 'agent')
                ON CONFLICT (trip_id, item_name) DO UPDATE SET
                    reasoning = EXCLUDED.reasoning, category = EXCLUDED.category
                """,
                (trip_id, item["item_name"], item["category"], item["quantity"], item["reasoning"]),
            )

        packing_list = lakebase.run_query(
            "SELECT id AS item_id, item_name, category, quantity, reasoning, is_packed, source FROM packing_items WHERE trip_id = %s ORDER BY category, item_name",
            (trip_id,),
        )
        return {"status": "success", "packing_list": [dict(p) for p in packing_list]}
    except Exception as e:
        logger.exception(f"generate_packing_list failed for trip_id={trip_id!r}")
        return {"status": "error", "message": str(e)}


@mcp.tool
def add_packing_item(trip_id: int, item_name: str, category: str | None = None, quantity: int = 1, reasoning: str | None = None) -> dict:
    """
    Manually add an item to a trip's packing list (e.g. the user asks for
    something specific).

    Args:
        trip_id: The trip's ID.
        item_name: Name of the item.
        category: Optional category.
        quantity: Quantity (default 1).
        reasoning: Optional note on why it was added.

    Returns:
        {"status": "success", "item_id": int} or {"status": "error", ...}.
    """
    try:
        rows = lakebase.run_write_returning(
            """
            INSERT INTO packing_items (trip_id, item_name, category, quantity, reasoning, source)
            VALUES (%s, %s, %s, %s, %s, 'user')
            ON CONFLICT (trip_id, item_name) DO UPDATE SET quantity = EXCLUDED.quantity, reasoning = EXCLUDED.reasoning
            RETURNING id
            """,
            (trip_id, item_name, category, quantity, reasoning),
        )
        return {"status": "success", "item_id": rows[0]["id"]}
    except Exception as e:
        logger.exception(f"add_packing_item failed for trip_id={trip_id!r}")
        return {"status": "error", "message": str(e)}


@mcp.tool
def remove_packing_item(item_id: int) -> dict:
    """
    Permanently remove a packing-list item (hard delete - packing items
    don't need a change history the way itinerary items do).

    Args:
        item_id: The packing item's ID.

    Returns:
        {"status": "success", "item_id": int} or {"status": "error", ...}.
    """
    try:
        affected = lakebase.run_write("DELETE FROM packing_items WHERE id = %s", (item_id,))
        if not affected:
            raise ValueError(f"No packing item with id {item_id}.")
        return {"status": "success", "item_id": item_id}
    except Exception as e:
        logger.exception(f"remove_packing_item failed for item_id={item_id!r}")
        return {"status": "error", "message": str(e)}


@mcp.tool
def mark_packing_item(item_id: int, is_packed: bool) -> dict:
    """
    Mark a packing-list item as packed or not packed.

    Args:
        item_id: The packing item's ID.
        is_packed: True to mark packed, False to mark not packed.

    Returns:
        {"status": "success", "item_id": int, "is_packed": bool} or {"status": "error", ...}.
    """
    try:
        affected = lakebase.run_write("UPDATE packing_items SET is_packed = %s WHERE id = %s", (is_packed, item_id))
        if not affected:
            raise ValueError(f"No packing item with id {item_id}.")
        return {"status": "success", "item_id": item_id, "is_packed": is_packed}
    except Exception as e:
        logger.exception(f"mark_packing_item failed for item_id={item_id!r}")
        return {"status": "error", "message": str(e)}


if __name__ == "__main__":
    # Add middleware to capture request headers for end-user identity.
    # This must be done before mcp.run() is called.
    if hasattr(mcp, "app") and mcp.app is not None:
        mcp.app.add_middleware(RequestContextMiddleware)

    # Databricks Apps route external HTTP traffic to this port via app.yaml;
    # streamable-http is the transport Databricks' MCP client/gateway expects.
    port = int(os.getenv("DATABRICKS_APP_PORT", os.getenv("PORT", 8000)))
    mcp.run(transport="http", host="0.0.0.0", port=port)
