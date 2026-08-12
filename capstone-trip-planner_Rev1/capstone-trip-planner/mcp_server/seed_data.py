"""
Data pipeline: seeds the destinations/activities catalog in Lakebase.

This is the piece that satisfies the capstone's "data pipeline" requirement
now that Spark was dropped by the instructor ("If you use psycopg2 you'll
still pass the requirement") - everything here is plain Python + psycopg2
(via lakebase.py), there is no PySpark anywhere in this project.

Steps, for each of SEED_DESTINATIONS:
  1. Geocode it (open_meteo_broker.geocode).
  2. Fetch a description (wikimedia_broker.get_page_summary).
  3. Embed the description (embeddings.embed_text).
  4. Upsert into `destinations`.
  5. Find nearby real attractions (wikimedia_broker.geosearch_nearby +
     get_extracts), heuristically classify each as outdoor/indoor and a
     category by keyword (see trip_mcp_server._classify_attraction),
     embed its description, upsert into `activities`.

Idempotent - safe to re-run; `ON CONFLICT ... DO UPDATE` upserts rather
than duplicating rows.

Recommended: run locally, with LAKEBASE_URL set (see .env.example) -
lakebase.py picks it up directly and skips Databricks auth entirely:
    cd mcp_server && python seed_data.py

Free Edition serverless notebooks enforce OS-level FIPS mode, which aborts
psycopg2 (bundled OpenSSL isn't FIPS-validated) - that's not an issue
locally. If you don't set LAKEBASE_URL, lakebase.py falls back to fetching
the secret via a Databricks auth context (a workspace notebook, or a local
Databricks CLI profile/env vars), same as setup_secrets.py.
"""

from __future__ import annotations

import sys

import embeddings
import lakebase
import open_meteo_broker
import wikimedia_broker
from trip_mcp_server import _classify_attraction, _vec

SEED_DESTINATIONS = [
    "Austin, TX",
    "Kyoto, Japan",
    "Reykjavik, Iceland",
    "Banff, Canada",
    "Barcelona, Spain",
    "Queenstown, New Zealand",
    "Cape Town, South Africa",
    "Lisbon, Portugal",
    "Denver, CO",
    "Chiang Mai, Thailand",
]

ATTRACTIONS_PER_DESTINATION = 12


def _find_wikipedia_summary(place: dict) -> dict | None:
    """
    Try a few title candidates against Wikipedia, most specific first.

    Open-Meteo's `resolved_location` (e.g. "Austin, Texas, United States")
    is rarely a real Wikipedia article title - actual titles look like
    "Austin, Texas" or just "Kyoto". Falls back through "City, Region" ->
    bare city name -> the full resolved_location, returning the first hit.
    """
    candidates = []
    if place.get("admin1"):
        candidates.append(f"{place['name']}, {place['admin1']}")
    candidates.append(place["name"])
    if place.get("resolved_location"):
        candidates.append(place["resolved_location"])

    for title in candidates:
        try:
            return wikimedia_broker.get_page_summary(title)
        except ValueError:
            continue
    return None


def seed_destination(name: str) -> int:
    """Geocode, describe, embed, and upsert one destination. Returns its id."""
    place = open_meteo_broker.geocode(name)

    summary = _find_wikipedia_summary(place)
    if summary:
        description = summary["extract"]
        source_url = summary["url"]
    else:
        print(f"  no Wikipedia summary for {name!r}, continuing without a description")
        description = None
        source_url = None

    embedding = embeddings.embed_text(description) if description else None

    rows = lakebase.run_write_returning(
        """
        INSERT INTO destinations (name, country, latitude, longitude, description, description_embedding, source_url)
        VALUES (%s, %s, %s, %s, %s, %s::vector, %s)
        ON CONFLICT (name) DO UPDATE SET
            country = EXCLUDED.country,
            latitude = EXCLUDED.latitude,
            longitude = EXCLUDED.longitude,
            description = EXCLUDED.description,
            description_embedding = EXCLUDED.description_embedding,
            source_url = EXCLUDED.source_url
        RETURNING id
        """,
        (name, place.get("country"), place["latitude"], place["longitude"], description, _vec(embedding), source_url),
    )
    return rows[0]["id"]


def seed_activities(destination_id: int, lat: float, lon: float) -> int:
    """Find, classify, embed, and upsert nearby activities for one destination. Returns count seeded."""
    nearby = wikimedia_broker.geosearch_nearby(lat, lon, limit=ATTRACTIONS_PER_DESTINATION)
    extracts = wikimedia_broker.get_extracts([n["pageid"] for n in nearby])

    count = 0
    for attraction in nearby:
        extract = extracts.get(attraction["pageid"], "")
        if not extract:
            continue

        category, is_outdoor = _classify_attraction(attraction["title"], extract)
        embedding = embeddings.embed_text(extract)

        lakebase.run_write(
            """
            INSERT INTO activities (destination_id, name, category, description, description_embedding, is_outdoor)
            VALUES (%s, %s, %s, %s, %s::vector, %s)
            ON CONFLICT (destination_id, name) DO UPDATE SET
                category = EXCLUDED.category,
                description = EXCLUDED.description,
                description_embedding = EXCLUDED.description_embedding,
                is_outdoor = EXCLUDED.is_outdoor
            """,
            (destination_id, attraction["title"], category, extract, _vec(embedding), is_outdoor),
        )
        count += 1
    return count


def main() -> None:
    for name in SEED_DESTINATIONS:
        print(f"Seeding {name}...")
        try:
            place = open_meteo_broker.geocode(name)
            destination_id = seed_destination(name)
            print(f"  destination_id={destination_id}")

            activity_count = seed_activities(destination_id, place["latitude"], place["longitude"])
            print(f"  seeded {activity_count} activities")
        except Exception as e:
            print(f"  FAILED to seed {name!r}: {e}", file=sys.stderr)

    print("\nSeeding complete.")


if __name__ == "__main__":
    main()
