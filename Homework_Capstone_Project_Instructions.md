# Instrucciones de Tareas y Capstone Project

## 1. Day 1 Homework: Build a Lakebase-Powered AI Support App

### Objective
Build and deploy a small Databricks App backed by Lakebase. Your app will become the foundation for the context-engineering and AI-agent projects later in the boot camp.

### Scenario
You are building an internal support system where users can create support tickets and add messages to those tickets.
Your application must store its operational data in Lakebase.

### Requirements

**1. Create the Lakebase schema**

Create at least these two related tables:

**tickets**
- `ticket_id`
- `title`
- `status`
- `created_by`
- `created_at`

**ticket_messages**
- `message_id`
- `ticket_id`
- `message_text`
- `author`
- `created_at`

The `ticket_messages.ticket_id` column must reference a ticket in the `tickets` table.
You may add additional columns or tables.

**2. Add sample data**

Your database must contain:
- At least three support tickets
- At least two messages for each ticket
- At least two different ticket statuses, such as `open`, `in_progress`, or `resolved`

**3. Build a Databricks App**

Create an app that allows a user to:
- View all support tickets
- Select a ticket and view its messages
- Create a new ticket
- Add a message to an existing ticket
- Update a ticket's status

The app must read from and write to Lakebase. Hard-coded application data does not count.

**4. Deploy and test the app**

Deploy the app using Databricks Apps and confirm that:
- Existing tickets load from Lakebase
- A new ticket can be created
- A message can be added
- A ticket's status can be updated
- Changes remain after refreshing the app

### What to Submit

Submit one document or form response containing:
1. Your Databricks App URL
2. Your source code zipped up
3. A screenshot of the deployed application
4. A screenshot showing the Lakebase tables and sample records
5. A short reflection of 3–5 sentences answering:
   - What was the most difficult part?
   - How is Lakebase different from storing this data in a traditional analytics table?
   - What feature would you add next?

### Bonus Challenges

Earn recognition for completing one or more of these:
- Add ticket priority or category
- Add filtering by ticket status
- Add input validation and helpful error messages
- Display ticket statistics
- Add delete functionality with a confirmation step
- Improve the visual design of the application

### Important
Do not submit passwords, database credentials, API keys, or secret values. Your application should access credentials through the Databricks environment or another secure configuration method.

---

## 2. Homework: Weather Intelligence — Unstructured Data → Lakebase Vector Search → REST API

**Project title:** Vector Weather Retrieval Service

**Submission:** allowed file types: `.zip`, `.png`, `.jpg`, `.jpeg`, `.gif`, `.webp`, `.pdf`
**Deadline:** None

### Overview
In the `databricks-lakebase-app-day-2` reference app, structured records and news articles from the Massive API were synced into Lakebase, the news text was chunked/embedded with sentence-transformers, and the vectors were stored in pgvector columns for retrieval-augmented generation.

For this homework, build the same pipeline end-to-end, but for a new unstructured data source: **weather**. You will:
1. Harvest unstructured weather text from a public API.
2. Vectorize that text and load it into Lakebase (Postgres + pgvector).
3. Add a retrieval endpoint to the Flask REST API that performs semantic search over the ingested weather documents.

By the end, a user should be able to `POST /weather/search {"query": "flash flood risk this weekend"}` and get back the most semantically relevant weather documents, ranked by vector similarity.

### Learning Objectives
- Harvest unstructured (free-text) data from a real-world API and normalize it into a document schema.
- Design a Postgres/pgvector schema for storing raw documents + embeddings (mirroring the `ticker_news_documents` / `ticker_news_embeddings` pattern).
- Chunk long text and embed it, matching the project's existing embedding dimensionality conventions.
- Write a Python batch job that writes vectors into Lakebase via `psycopg2`.
- Implement a cosine-similarity retrieval endpoint in Flask using pgvector's `<=>` operator.

### Recommended Data Source: National Weather Service API (api.weather.gov)
We recommend the NWS API because:
- It's free, requires no API key, and has generous rate limits.
- It returns rich unstructured narrative text — perfect for embedding:
  - `GET /alerts/active?area={state}` → active weather alerts, each with a free-text `description` and `instruction` field (e.g., "A Flash Flood Warning means...").
  - `GET /gridpoints/{office}/{x},{y}/forecast` → multi-day forecast with a narrative `detailedForecast` string per period (e.g., "Sunny, with a high near 78. Northwest wind around 6 mph.").
  - `GET /gridpoints/{office}/{x},{y}/forecast/hourly` → hourly narrative forecasts.
- No API key means you can focus on the harvesting/vectorization/retrieval logic instead of auth plumbing.

**Alternative sources** (if you want a different flavor of unstructured text): OpenWeatherMap's weather + alerts fields, or NOAA's Climate Prediction Center discussion text products (https://www.cpc.ncep.noaa.gov). Pick one and justify your choice in your README — don't mix sources unless you want extra credit for a multi-source pipeline.

### Part 1 — Harvest (Ingestion)
Build a client module (mirror `massive_client.py`), e.g. `weather_client.py`, that:
- Given a list of locations (city/state, or lat/lon pairs), resolves each to a NWS grid point via `GET /points/{lat},{lon}`.
- Fetches active alerts and forecast discussions for each location.
- Normalizes each item into a document record with at least:
  - `id` (stable dedup key — e.g. alert id field, or location + issued_at hash for forecasts)
  - `location` (city/state or lat/lon)
  - `source_type` ("alert" or "forecast")
  - `headline` / `event` (e.g. "Flash Flood Warning")
  - `narrative_text` (the free-text body to embed — description, instruction, or detailedForecast)
  - `issued_at` / `effective_at` timestamp
  - `payload` (raw JSON, for provenance)
  - `synced_at`
- Write these into a new Lakebase table, e.g. `weather_documents`, following the same connection pattern as `lakebase.py` (`get_connection()` context manager, `psycopg2` + `RealDictCursor`).
- Add a Flask endpoint to trigger this:

```
POST /weather/sync
Body: {"locations": ["Chicago, IL", "Austin, TX"], "limit": 50}
```

This should behave like `/news/sync` — fetch, normalize, and upsert into `weather_documents`, returning a count of documents synced.

### Part 2 — Vectorize (Embedding Pipeline)
Build a Python ingestion script (mirror `notebooks/ingest_ticker_news_embeddings.py`, but written as a plain Python script/notebook using `psycopg2` — **do not use** `spark.write.jdbc`, which does not work reliably against Lakebase in this environment) that:
- Reads unembedded rows from `weather_documents` via `psycopg2` (using the same `get_connection()` helper as `lakebase.py`).
- Chunks `narrative_text` for any documents longer than your chosen chunk size (reuse the sliding-window pattern: `CHUNK_SIZE=800`, `CHUNK_OVERLAP=100`, or justify your own values — most NWS text is short enough that chunking may only matter for combined alert+instruction text).
- Embeds each chunk using `sentence-transformers/all-MiniLM-L6-v2` (384-dim) — use the same model as the existing news pipeline so both stay compatible/queryable with the same distance operator conventions. (If you pick a different model, document the dimensionality and update the schema accordingly.)
- Writes embeddings into a new table, e.g. `weather_embeddings`:

```
id, document_id (FK to weather_documents.id), chunk_index, chunk_text, embedding vector(384), model_name, created_at
```

- Writes via `psycopg2` — use `execute_values` (from `psycopg2.extras`) or batched `INSERT ... ON CONFLICT` statements for reasonable throughput. Cast the embedding to `%s::vector` in your SQL (pass the embedding as a Python list/stringified array — psycopg2 + pgvector's adapter will handle the cast) rather than relying on Spark's JDBC `stringtype=unspecified` trick, since Spark JDBC writes are not supported against this Lakebase instance.
- If you need distributed/parallel processing for large batches, use plain Python (e.g. `concurrent.futures.ThreadPoolExecutor`) or simply batch your `psycopg2` inserts — do not reach for Spark for the write path.
- You must create the `weather_embeddings` table with a proper `vector(384)` column (requires the pgvector extension, already enabled in this Lakebase instance) and an appropriate index (e.g. `CREATE INDEX ... USING hnsw (embedding vector_cosine_ops)` or `ivfflat`) for retrieval performance.

### Part 3 — Retrieve (REST API)
Add a new endpoint to `app.py`:

```
POST /weather/search
Body: {"query": "risk of flooding near rivers", "top_k": 5}
```

This endpoint should:
- Embed the query string using the same model used for ingestion (load it once at module/app level, not per-request).
- Run a cosine-similarity search against `weather_embeddings` using pgvector's `<=>` operator, executed via `psycopg2`:

```sql
SELECT d.id, d.location, d.headline, d.narrative_text, e.chunk_text,
       1 - (e.embedding <=> %s::vector) AS similarity
FROM weather_embeddings e
JOIN weather_documents d ON d.id = e.document_id
ORDER BY e.embedding <=> %s::vector
LIMIT %s;
```

- Return the top `top_k` matches as JSON, each with `location`, `headline`, `chunk_text`, and `similarity` score.
- Edge cases to handle: empty `weather_embeddings` table (no data synced yet), malformed/missing query, `top_k` bounds (clamp to e.g. 1–20).

### Deliverables
- `weather_client.py` — NWS API client (or your chosen source).
- Updated `app.py` with `POST /weather/sync` and `POST /weather/search`.
- Updated `lakebase.py` (or a new module) with DDL/migration for `weather_documents` and `weather_embeddings`.
- A `psycopg2`-based embedding ingestion script (`notebooks/ingest_weather_embeddings.py` or equivalent scripts).
- A short `README_WEATHER.md` (or a section in the main README) explaining:
  - Which data source you chose and why.
  - Your schema decisions (columns, chunking parameters, embedding model/dimensions).
  - How to run the sync → embed → search pipeline end-to-end.
  - Any known limitations or things you'd improve given more time.

### Stretch Goals (optional, for extra credit)
- Add a `GET /weather/search?query=...` variant that also returns an LLM-generated natural-language summary of the top results (basic RAG).
- Deduplicate/upsert on `id` so re-running `/weather/sync` doesn't create duplicate rows.
- Add a scheduled Databricks Job (or simple cron) that re-syncs alerts every N minutes.
- Combine two data sources (e.g. alerts + forecast discussions) and let retrieval filter by `source_type`.
- Add a `CREATE INDEX ... USING hnsw` benchmark comparing query latency with vs. without the index.

---

## 3. Homework: Build Your Own Weather-Prediction MCP Server + Agent

**Project title:** Build your own weather MCP server

**Submission:** allowed file types: `.zip`
**Date:** 2026-08-08
**Based on:** Day 3 (`databricks-lakebase-app-day-3`) — Agent Bricks + Alpaca Markets paper-trading MCP server
**Deadline:** None

### TL;DR
Using this repo as a reference pattern (not a template to copy verbatim), build your own MCP server that exposes weather-forecast tools, and wire a Databricks Agent Bricks agent to use it to answer weather questions and make simple predictions/recommendations. You'll deploy both as Databricks Apps, same as Day 3's `mcp_server/` + `dashboard/` split.

### What you're building
- An MCP server (FastMCP, same as `mcp_server/alpaca_mcp_server.py`) exposing weather tools backed by a free weather API (no paid tier, no credit card required to start).
- A broker/adapter module (same role as `alpaca_broker.py`) that calls the weather API and returns clean dicts — keep your MCP tool functions thin, push the HTTP/parsing logic into this module.
- A Databricks Agent Bricks agent that uses your MCP server as an external tool to answer natural-language weather questions (e.g. "Will it rain in Chicago tomorrow?", "Should I bring a jacket to Austin this weekend?").
- (Optional stretch) A small dashboard app (like `dashboard/`) that shows recent agent queries/predictions — not required for a passing grade, but nice for extra credit.

### Suggested free weather APIs (pick one)
- **Open-Meteo** — no signup, no API key, ~10,000 calls/day (non-commercial)
- **National Weather Service API (weather.gov)** — no signup, no API key, US-only. Official NOAA data — great for alerts + forecasts, but only works for US locations.
- **WeatherAPI.com** — API key (free signup), 100,000 calls/month. Good if you want current + forecast + historical in one call, and don't mind a quick signup.

**Recommendation:** start with Open-Meteo — it needs zero credentials, so you can build and test the whole pipeline before worrying about secrets management at all. If you want alerts or US-specific severe weather data, layer in the NWS API as a second tool.

### Required MCP tools (minimum 3)
Design your own tool names/signatures, but your MCP server must expose at least these three capabilities (model them after `get_quote`/`get_positions`/`get_account_summary` in `mcp_server/alpaca_mcp_server.py`):

1. **Current conditions** — e.g. `get_current_weather(location)` — temperature, conditions, humidity, wind for a given location (city name, zip, or lat/lon — your choice).
2. **Forecast** — e.g. `get_forecast(location, days)` — a multi-day forecast (temp high/low, precipitation chance, conditions) for the next N days.
3. **Simple prediction/recommendation** — e.g. `predict_umbrella_needed(location, date)` or `get_travel_recommendation(location, date)` — some derived judgment call built from the raw forecast data (e.g. "bring an umbrella if precipitation chance > 40%"). This is where you show reasoning, not just a passthrough of the raw API response.

**Stretch tools (optional, for extra credit):** severe weather alerts, historical weather lookup, comparing weather across multiple cities.

### Requirements checklist
- MCP server built with FastMCP (or another MCP-compliant framework), exposing your tools via `@mcp.tool` decorators, following the streamable-HTTP pattern from `mcp_server/alpaca_mcp_server.py`.
- A separate adapter module (like `alpaca_broker.py`) containing all HTTP calls/parsing — no raw `requests` calls inside your `@mcp.tool` functions.
- If your chosen API requires a key: store it as a Databricks secret, never hardcode it or commit it to the repo. Follow the `_secret()` / `WorkspaceClient().secrets.get_secret()` pattern in `mcp_server/alpaca_broker.py`.
- `requirements.txt` and `app.yaml` for your MCP server app (see `mcp_server/` for the pattern), deployed as its own Databricks App.
- A Databricks Agent Bricks agent registered against your MCP server as an external tool (same steps as Day 3's README, section "Register the MCP server as an external MCP" and "Build the Agent Bricks agent").
- A clear system prompt for your agent describing what it should do, which tools to call in what order, and any guardrails (e.g. "only answer for locations you can resolve; if the API call fails, say so rather than guessing").
- A short `README.md` for your submission (architecture diagram optional but encouraged, list of tools, setup steps, and which weather API + auth method you used).
- Demonstrate the agent working: paste or screenshot at least 3 different natural-language questions and the agent's tool-calling + final answers.

### What "good" looks like
- Tool functions have clear docstrings (Args/Returns), matching the style in `mcp_server/alpaca_mcp_server.py`.
- Error handling: a bad location or API outage returns a clean error, not a stack trace, and the agent can react sensibly (e.g. ask the user to clarify).
- The "prediction" tool does more than echo the raw API — it applies some threshold/logic of your choosing and explains it in the tool's docstring.
- No secrets committed to git. No hardcoded API keys.
- The agent's system prompt is specific enough that the agent doesn't hallucinate weather data it didn't get from a tool call.

### Submission
Push your MCP server + agent config (system prompt, tool list) to your own repo/branch and share the link, along with your Databricks App URLs (or screenshots if you can't share workspace access). Include your README.

---

## 4. Databricks AI Capstone Ideas

A set of capstone project options that combine Databricks Apps, Lakebase, unstructured-data retrieval (vector search / RAG), and AI agents. All ideas share the same architectural skeleton — relational tables in Lakebase, embeddings over unstructured text for semantic retrieval, and an agent with tools that can both read and write to the database.

### Capstone Requirements
Every project on this list, regardless of which one you choose, must include:
- A data pipeline
- Integration with at least one third-party API (see each project's suggested APIs below)
- Processing of unstructured data of some kind (video, audio, images, text, etc.) — e.g. embedding plot summaries, articles, job descriptions, or news text for semantic retrieval
- A Databricks App with a frontend
- An AI agent that does stuff — i.e. an agent with tools that can search/retrieve and also take real actions (writes) against your data
