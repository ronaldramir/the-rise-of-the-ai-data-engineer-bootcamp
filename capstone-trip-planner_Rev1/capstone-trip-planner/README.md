# AI Trip and Outdoor Activity Planner

Capstone project: users save destinations and preferences, then ask an agent to build a weather-aware, day-by-day itinerary. Built on the same Agent Bricks + Lakebase + MCP pattern as `databricks-lakebase-app-day-3` (Alpaca paper trading) and this course's `weather-mcp-server` homework - reused here as a reference pattern, extended with pgvector-based semantic retrieval over destinations/activities.

**A note on requirements:** the instructor dropped the "data pipeline in Spark" requirement ("Yeah Spark is a dropped requirement... If you use psycopg2 you'll still pass the requirement"). There is no Spark/PySpark anywhere in this project - `mcp_server/seed_data.py` is the data pipeline that satisfies that requirement, written in plain Python + `psycopg2` against Lakebase. The other four capstone requirements (third-party API integration, unstructured-data processing, a Databricks App with a frontend, and an AI agent with read/write tools) are all still in scope and covered below.

## Architecture

```
 Databricks Agent Bricks agent
           │  (MCP tool calls: resolve_destination, search_activities, add_itinerary_item, ...)
           ▼
 mcp_server/trip_mcp_server.py   (FastMCP, streamable-HTTP, deployed as a Databricks App)
           │
           ├──► open_meteo_broker.py ──► Open-Meteo Geocoding + Forecast + Air Quality APIs (keyless)
           ├──► wikimedia_broker.py  ──► Wikimedia REST/Action APIs (descriptions + nearby attractions, keyless)
           ├──► embeddings.py        ──► sentence-transformers (local, keyless) → pgvector columns
           ├──► planner_broker.py    ──► deterministic rules (weather/AQI conflicts, packing list)
           └──► lakebase.py          ──► Lakebase Postgres: users, trips, destinations, activities,
                                           itinerary_items, weather_snapshots, packing_items

 mcp_server/seed_data.py   (psycopg2 only, NO Spark)  ──► the data pipeline: geocodes, describes
                                                            (Wikimedia), embeds, and upserts the
                                                            destinations/activities catalog

 dashboard/app.py   (Flask + Jinja2, deployed as a SEPARATE Databricks App)
           └──► dashboard/lakebase.py (own copy) ──► reads trips/itinerary/weather/packing by user email
```

- `mcp_server/trip_mcp_server.py` - the MCP server, exposes tools via `@mcp.tool`, streamable-HTTP transport. Thin - all logic lives in the broker modules below.
- `mcp_server/open_meteo_broker.py` - geocoding + multi-day forecast + air quality (extends the pattern from `weather-mcp-server/mcp_server/weather_broker.py`). No raw `requests` calls happen inside MCP tool functions.
- `mcp_server/wikimedia_broker.py` - destination descriptions (REST summary API) and nearby real attractions (geosearch + batch extracts).
- `mcp_server/embeddings.py` - lazy-loaded `sentence-transformers` model, used to embed destination/activity descriptions and trip notes/user interests for semantic retrieval (pgvector `<=>` cosine distance).
- `mcp_server/planner_broker.py` - pure, deterministic rules: weather/AQI conflict detection and packing-list suggestions. No HTTP, no database access, no LLM - fully unit-testable.
- `mcp_server/lakebase.py` - generic Lakebase (Databricks-managed Postgres) connection helper, same pattern as the Day 3 reference repo and `weather-mcp-server`.
- `mcp_server/seed_data.py` - the data pipeline (see note above); populates the global destinations/activities catalog.
- `dashboard/app.py` - read-mostly Flask dashboard (its own Databricks App), plus its own copy of `lakebase.py` (each Databricks App deploys independently from its own folder, so this is deliberately duplicated, not shared - same reasoning as the Day 3 reference repo).
- `local_agent/fallback_agent.py` - **optional/secondary** - a small script using Claude's MCP connector to talk directly to the deployed MCP server, only needed as a backup if Agent Bricks/MCP registration hits friction in the workspace.

**Note on dependency files:** `mcp_server/requirements.txt` and `dashboard/requirements.txt` are two separate files, each referenced by that folder's own `app.yaml` - they are deliberately duplicated, not shared, since each Databricks App deploys from its own folder. `local_agent/requirements-fallback.txt` is a third, separately-named file (just `anthropic`), not used by either deployed app.

## Tools

| Tool | Purpose |
|---|---|
| `upsert_user_profile(email, display_name?, interests?)` | Create/update a user; embeds free-text `interests` for retrieval. |
| `get_current_user()` | Debug helper: reports the identity Databricks attached to the request, if any. |
| `resolve_destination(name)` | Look up a destination in the catalog, or geocode + describe (Wikimedia) + embed + add it. |
| `search_destinations(query, limit?)` | Semantic search over the destination catalog by description similarity. |
| `get_destination_weather(destination_id, days?)` | Forecast + air quality for a destination; upserts `weather_snapshots`. |
| `search_nearby_attractions(destination_id, limit?)` | Real nearby attractions from Wikimedia (read-only). |
| `search_activities(query, destination_id?, is_outdoor?, limit?)` | Semantic search over the activities catalog - the core RAG retrieval tool for building an itinerary. |
| `list_activities(destination_id, category?, is_outdoor?, limit?)` | Plain (non-semantic) listing of catalog activities. |
| `create_trip(user_email, destination_name, start_date, end_date, title?, notes?)` | Start a new trip; resolves the destination and user. |
| `get_trip(trip_id)` | Full trip detail: destination, itinerary, packing list, latest weather. |
| `list_trips(user_email)` | A user's trips, most recent first. |
| `update_trip_notes(trip_id, notes)` | Update + re-embed a trip's free-text notes. |
| `add_itinerary_item(trip_id, day_date, title, ...)` | Add one scheduled activity - this is how the agent builds the itinerary, one call per item. |
| `move_itinerary_item(item_id, ..., reasoning)` | Reschedule an item; marks it `rescheduled` and persists why. |
| `remove_itinerary_item(item_id, reasoning?)` | Soft-delete (`cancelled`) an item, preserving its history. |
| `check_weather_conflicts(trip_id)` | Applies fixed thresholds to scheduled outdoor items vs. stored weather; does not reschedule anything itself. |
| `get_itinerary_changes(trip_id)` | Rescheduled/cancelled items with their reasoning, for "why did you move X?" questions. |
| `generate_packing_list(trip_id)` | Derives packing suggestions from stored weather and upserts `packing_items`. |
| `add_packing_item` / `remove_packing_item` / `mark_packing_item` | Manual packing-list CRUD. |

**Division of responsibility:** tools expose data (weather, semantic search results) and deterministic writes (add/move/remove an item, upsert a snapshot); the **agent** decides what to actually put in the itinerary - which activity goes on which day, and what to do about a weather conflict. There is no single `generate_itinerary` tool that writes the whole plan automatically; see the system prompt below for how the agent is expected to orchestrate the tools above into a day-by-day plan. This mirrors `weather-mcp-server`'s `get_travel_recommendation`, which applies threshold rules and explains them but leaves the final sentence to the calling LLM.

## Business rules (`planner_broker.py`)

| Rule | Condition | Effect |
|---|---|---|
| Weather conflict (rain) | precipitation probability ≥ 40% on an outdoor item's day | flagged by `check_weather_conflicts`, with the exact % in `reasoning` |
| Weather conflict (air quality) | US AQI > 100 on an outdoor item's day | flagged by `check_weather_conflicts`, with the exact AQI in `reasoning` |
| Packing: umbrella / rain jacket | any day's rain probability ≥ 40% | added to `generate_packing_list` output |
| Packing: warm layers | any day's low temp < 50°F | added |
| Packing: sunscreen / sunglasses | any day's high temp ≥ 85°F or UV index ≥ 6 | added |
| Packing: face mask | any day's US AQI > 100 | added |
| Packing: snow boots | any day's conditions mention snow | added |
| Packing: base list | always | phone charger, water bottle, walking shoes |

## Data + unstructured processing (capstone requirement #3)

Destination descriptions, activity descriptions, and trip notes/user interests are all embedded (`sentence-transformers/all-MiniLM-L6-v2`, 384 dims) and stored in `pgvector` columns (`vector(384)`) in Lakebase. `search_destinations` and `search_activities` retrieve by cosine similarity (`embedding <=> query_vector`), the same pattern as the `vector_search` tool in the Day 3 reference repo's `alpaca_mcp_server.py`.

`mcp_server/seed_data.py` is the pipeline that populates this: for each of 10 seed cities (Austin TX, Kyoto, Reykjavik, Banff, Barcelona, Queenstown, Cape Town, Lisbon, Denver, Chiang Mai), it geocodes, fetches a Wikipedia summary, embeds it, and upserts a `destinations` row; then for each destination it runs a Wikimedia geosearch for nearby real attractions, heuristically classifies each as outdoor/indoor by keyword, embeds its description, and upserts `activities` rows. Entirely `psycopg2` - **this script is what satisfies the "data pipeline" requirement now that Spark was dropped.**

The catalog is global (shared across users/trips); `resolve_destination` can expand it on-demand for a destination not in the seed list.

## Weather + attraction APIs, and auth

- **Open-Meteo** (https://open-meteo.com/) - geocoding, forecast, and air-quality endpoints, no signup, no API key, ~10,000 calls/day (non-commercial use).
- **Wikimedia** (REST summary API + Action API geosearch/extracts) - no signup, no API key, requires only a descriptive `User-Agent` header (set in `wikimedia_broker.py`).

Neither API needs a Databricks secret. If a future stretch tool needs a keyed API, follow the same pattern as `lakebase.py`: store the key as a Databricks secret and read it via `WorkspaceClient().secrets.get_secret(...)`, never hardcoded.

## Setup

### Phase A - already done locally (this repo)

All code in `mcp_server/`, `dashboard/`, `setup_secrets.py`, and `local_agent/` is written, and the network-touching brokers have passing local smoke tests against the real Open-Meteo/Wikimedia APIs (no Databricks credentials needed).

### Phase B - manual steps in your Databricks workspace (Free Edition)

Do these **in order**:

0. **Verify outbound connectivity** to `api.open-meteo.com`, `geocoding-api.open-meteo.com`, `air-quality-api.open-meteo.com`, and `en.wikipedia.org` from a notebook first (Free Edition workspaces may restrict outbound internet unless the workspace has LinkedIn identity verification). Don't invest further time until this works.

1. Create a Lakebase Postgres instance (Compute / OLTP Database → Create), and get its connection URL. If you already have one from `weather-mcp-server`, you can reuse it here instead of creating a new one - `weather_queries` and this project's 7 tables have distinct names and won't collide, and Free Edition typically caps how many Lakebase instances you can create.

2. Run `mcp_server/schema.sql` against that instance (Databricks SQL editor, `psql`, or a notebook cell). **This requires the `vector` (pgvector) extension to be available on your Lakebase instance** - confirm this works before going further, it's the one real technical risk in this plan.

3. Store the `lakebase-url-capstone` secret: `%sh python setup_secrets.py` from a notebook, or via CLI (`databricks secrets put-secret database lakebase-url-capstone --string-value "$(echo -n 'postgresql://...' | base64)"`). This is a **separate secret key** from weather-mcp-server's `database/lakebase-url` (same scope, different key), so running this won't overwrite that project's secret - even if you paste the same connection URL from step 1 to point both projects at the same instance.

4. Run `mcp_server/seed_data.py` to populate the destinations/activities catalog. Re-run anytime - it's idempotent.
   > **Recommended: run it locally**, not from the notebook. Free Edition serverless compute enforces OS-level FIPS mode, which aborts `psycopg2` with `FATAL FIPS SELFTEST FAILURE` (its bundled OpenSSL isn't FIPS-validated) - a problem that doesn't exist on a normal laptop. Locally: `cd mcp_server && pip install -r requirements.txt`, copy `.env.example` to `.env` in `mcp_server/` and fill in `LAKEBASE_URL` with the connection URL from step 1 (this now bypasses Databricks auth entirely - no CLI profile needed), then `python seed_data.py`.
   > If you'd rather run it from a notebook anyway (e.g. on classic/non-FIPS compute), `seed_data_notebook.py` still works, but expect the FIPS failure on Free Edition serverless.

5. Create a Git folder in the workspace pointing at this repo (or import the files another way).

6. Deploy the MCP server as a Databricks App: **Compute → Apps → Create app → Custom**, source = `Capstone_Project/mcp_server/`, name it e.g. `trip-mcp`. Copy the app URL.

7. Deploy the dashboard as a **second** Databricks App: source = `Capstone_Project/dashboard/`, name it e.g. `trip-dashboard`.
   > Free Edition allows up to 3 Databricks Apps, each auto-stopping 24h after its last start/update - this uses 2 of the 3.

8. Register the MCP server as an external MCP: **AI Gateway → MCPs → Add MCP**, paste the deployed `trip-mcp` app's streamable-HTTP URL, name it e.g. `trip-planner`, save.

9. **Build and validate the agent in the Databricks Playground**:
   - Open **Playground**, select an available chat model.
   - Under **Tools**, select the `trip-planner` MCP server to attach all tools.
   - Paste the system prompt below.
   - Chat-test with natural-language questions (paste transcripts into **Demo Q&A** below).
   - Once validated, **Get Code** → **Export to Databricks Apps** to deploy the agent itself.

10. Open the `trip-dashboard` app URL, type the email you used while chatting with the agent, and confirm the trip/itinerary/weather/packing list it built shows up.

11. Remember Free Edition apps auto-stop after 24h idle - restart `trip-mcp`, `trip-dashboard`, and the exported agent app before any grading/demo session.

## Agent system prompt

```
You are a trip-planning assistant. You help users build weather-aware, day-by-day itineraries using only the tools available to you - never answer from memory or guess weather, air-quality, or destination/activity data.

Today's date is Sunday August 09th of 2026. Use it as the anchor for resolving any relative date the user gives you ("next Friday", "in two weeks", etc.) - never guess or default to a training-data date; if a relative date is ambiguous (e.g. "next Monday" said on a Sunday), resolve it to the nearest matching date and state the exact date back to the user. get_destination_weather always forecasts starting from *today*, not from the trip's start_date, for at most 16 days ahead (Open-Meteo's limit) - always pass days = (trip's end_date − today's date) + 1 so the fetched/stored days cover every date in the trip, then read off the entries for the trip's actual date range; if that value exceeds 16, tell the user weather/packing/conflict data won't be available yet for the days beyond the window rather than silently returning nothing.

Getting started: once you know the user's email, call upsert_user_profile (and again whenever they reveal new interests). Use resolve_destination or search_destinations to find a destination, then create_trip to start a trip.

Building an itinerary: call get_destination_weather for the trip's destination, then search_activities - using the user's interests/notes plus current conditions as your query - to find relevant activities for each day. If search_activities and list_activities both return no results (e.g. a destination outside the seed catalog), call search_nearby_attractions before doing anything else, and build the itinerary only from what it returns; if that also returns nothing, tell the user you have no catalog data for that destination instead of naming activities from your own knowledge. Balance indoor/outdoor and avoid repeats. Persist your plan by calling add_itinerary_item once per activity you decide to schedule, with an accurate is_outdoor set per activity (never copied from the previous item); there is no tool that builds the whole itinerary for you. Every add_itinerary_item call MUST also include category and reasoning - never leave them null.

Handling weather: before reporting a trip's status, or whenever asked "what's my itinerary" or "will everything work", call check_weather_conflicts. If it finds conflicts, decide which day to move each affected item to (using suggested_alternative_days) and call move_itinerary_item, always citing the exact rain percentage or AQI value in the reasoning parameter. Use get_itinerary_changes to answer "why did you move/cancel X?" questions.

Packing: call generate_packing_list once weather data is available for the trip. Use add_packing_item for anything the user asks for specifically.

Guardrails: only answer for destinations you can resolve - if a tool returns {"status": "error", ...}, tell the user the specific problem rather than guessing or making up data. Never fabricate a temperature, forecast, AQI, activity, or itinerary detail that didn't come from a tool call.
```

## Local smoke tests

```bash
cd mcp_server
pip install requests
python test_open_meteo_broker.py
python test_wikimedia_broker.py
python test_planner_broker.py   # no network needed at all
```

The first two run entirely against the real Open-Meteo/Wikimedia APIs with no Databricks credentials needed; the third needs no network access at all.

## Demo Q&A

_Paste at least 3 natural-language questions and the agent's tool-calling + final answers here after testing in the Playground/Agent Bricks chat UI._

1. **Q:** _(e.g. "Plan a 3-day trip to Austin, TX for me, ronald@example.com, starting next Friday - I like hiking and tacos.")_
   **A:** _(paste transcript/screenshot)_

2. **Q:**
   **A:**

3. **Q:**
   **A:**

## Known limitations (found during Playground testing)

Testing with real Playground transcripts (New York, Seattle, Portland) surfaced two architectural gaps that are now fixed in the system prompt above, and one that remains an open model limitation:

- **Fixed - catalog gap on non-seeded destinations.** The first pass at a destination outside the 10 seeded cities (e.g. "New York, NY") returned `[]` from `search_activities`/`list_activities`, and the agent filled the itinerary with museum names from its own training data instead of calling `search_nearby_attractions` - a direct guardrail violation ("never fabricate ... activity ... that didn't come from a tool call"), even though the specific museums it named happened to be real. Added an explicit instruction to try `search_nearby_attractions` before anything else, and to tell the user there's no data rather than guess if that also comes back empty. Verified fixed on a later "Portland, OR" run: the agent went straight to `search_nearby_attractions` and built the itinerary from its real results.
- **Fixed - weather forecast window misaligned with trip dates.** `get_destination_weather(destination_id, days)` forecasts starting from *today*, not from the trip's `start_date`. The agent was passing `days` = trip length, so for any trip starting more than a day or two out, the stored `weather_snapshots` rows didn't cover the actual trip dates - `check_weather_conflicts` and `generate_packing_list` were silently working against irrelevant days. Added an explicit instruction to compute `days = (end_date − today) + 1`. Verified fixed on the "Portland, OR" run (trip 08-10 to 08-12, requested `days=4` from 08-09, all 3 trip dates covered).
- **Open - `category`/`reasoning` on `add_itinerary_item` are inconsistently populated.** Even after adding an isolated, explicit "MUST always include category and reasoning - never leave them null" sentence to the system prompt, the Playground model still called `add_itinerary_item` with both fields `null` on a repeat Portland run. This isn't a tool or schema issue - both parameters exist and were rendered by the dashboard - it's the model not reliably filling in optional parameters it isn't strictly required to populate. Not chased further; noted here as a known model limitation. The dashboard's itinerary "Why" column was removed accordingly - it would only ever show blanks.
- **Open - `start_time` breaks the model's tool call rather than just being skipped.** Asked explicitly ("add the time for each activity: 08:00 am or 01:00 pm") on a Miami, FL trip, the model: (1) added the first item with no `start_time` at all, ignoring the request; (2) on the second item, corrupted the `day_date` argument by concatenating SQL/dict-like syntax into it (`"day_date": "2026-08-10)','start_time':'01:00 pm"`), which Postgres safely rejected with an `invalid input syntax for type date` error - **confirmed not a SQL-injection risk**, since `lakebase.py` uses parameterized `%s` queries throughout, so the garbled string was only ever treated as a literal value, never as executable SQL; (3) the retry produced malformed JSON that Databricks' own function-calling layer rejected before it reached our server. Reran with 24-hour time format (`08:00`/`13:00`) to rule out a 12h/24h parsing issue - still failed: this time the model leaked the raw `<function=add_itinerary_item>{...}</function>` tag as plain chat text instead of actually invoking the tool. Conclusion: adding a `start_time` reliably breaks this model's structured tool-calling, regardless of time format - not a code or schema issue (the column, parameter, and read path all work correctly when a well-formed value is supplied, e.g. via `move_itinerary_item` in other runs). The dashboard's itinerary "Time" column was removed accordingly.

## Future stretch ideas (not implemented)

- Multi-city trips (`trip_destinations` join table instead of one `destination_id` per trip).
- An `ivfflat`/`hnsw` ANN index on the `vector` columns once the catalog grows beyond a few hundred rows (a plain sequential scan with `<=>` is fine at seed-data scale).
- Push/email alerts when a weather conflict is detected outside a live chat session.
- Real Databricks Apps identity (`X-Forwarded-Email`) as an alternative to the dashboard's manual email lookup.
- Severe-weather alerts via the National Weather Service API (US-only, no key) as a second weather source.
