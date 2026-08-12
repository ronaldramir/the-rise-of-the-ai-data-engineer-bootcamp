-- AI Trip and Outdoor Activity Planner - Lakebase schema.
-- Run this against your Lakebase Postgres database before deploying the
-- MCP server or the dashboard, and before running seed_data.py.
--
-- pgvector powers the semantic-retrieval requirement (embeddings over
-- destination descriptions, activity descriptions, and trip notes) - all
-- 384-dim vectors, matching sentence-transformers/all-MiniLM-L6-v2.

CREATE EXTENSION IF NOT EXISTS vector;

CREATE TABLE IF NOT EXISTS users (
    id SERIAL PRIMARY KEY,
    email VARCHAR(255) UNIQUE NOT NULL,
    display_name VARCHAR(255),
    interests TEXT,
    interests_embedding vector(384),
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- Global catalog, seeded once by seed_data.py and expanded on-demand by
-- resolve_destination() in trip_mcp_server.py if a user asks for a
-- destination that isn't in the catalog yet.
CREATE TABLE IF NOT EXISTS destinations (
    id SERIAL PRIMARY KEY,
    name VARCHAR(255) UNIQUE NOT NULL,
    country VARCHAR(255),
    latitude DOUBLE PRECISION NOT NULL,
    longitude DOUBLE PRECISION NOT NULL,
    description TEXT,
    description_embedding vector(384),
    source_url TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- Global catalog per destination, populated from Wikimedia geosearch by
-- seed_data.py (and by resolve_destination() for on-demand destinations).
CREATE TABLE IF NOT EXISTS activities (
    id SERIAL PRIMARY KEY,
    destination_id INTEGER NOT NULL REFERENCES destinations(id) ON DELETE CASCADE,
    name VARCHAR(255) NOT NULL,
    category VARCHAR(64),
    description TEXT,
    description_embedding vector(384),
    is_outdoor BOOLEAN NOT NULL DEFAULT TRUE,
    duration_minutes INTEGER,
    requires_dry_weather BOOLEAN NOT NULL DEFAULT FALSE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE (destination_id, name)
);

CREATE TABLE IF NOT EXISTS trips (
    id SERIAL PRIMARY KEY,
    user_id INTEGER REFERENCES users(id),
    destination_id INTEGER REFERENCES destinations(id),
    title VARCHAR(255),
    start_date DATE NOT NULL,
    end_date DATE NOT NULL,
    notes TEXT,
    notes_embedding vector(384),
    status VARCHAR(32) NOT NULL DEFAULT 'planning',
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS itinerary_items (
    id SERIAL PRIMARY KEY,
    trip_id INTEGER NOT NULL REFERENCES trips(id) ON DELETE CASCADE,
    activity_id INTEGER REFERENCES activities(id),   -- NULL for ad-hoc items
    day_date DATE NOT NULL,
    start_time TIME,
    title VARCHAR(255) NOT NULL,                       -- denormalized for display
    category VARCHAR(64),
    is_outdoor BOOLEAN NOT NULL DEFAULT FALSE,
    status VARCHAR(32) NOT NULL DEFAULT 'scheduled',   -- scheduled|rescheduled|cancelled|completed
    sort_order INTEGER NOT NULL DEFAULT 0,
    reasoning TEXT,                                      -- why the agent added/moved/removed this
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS weather_snapshots (
    id SERIAL PRIMARY KEY,
    destination_id INTEGER NOT NULL REFERENCES destinations(id) ON DELETE CASCADE,
    snapshot_date DATE NOT NULL,                        -- date the forecast describes
    captured_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),    -- when it was fetched
    temp_high_f DOUBLE PRECISION,
    temp_low_f DOUBLE PRECISION,
    precipitation_probability_percent INTEGER,
    conditions VARCHAR(128),
    wind_speed_mph DOUBLE PRECISION,
    us_aqi INTEGER,
    pm2_5 DOUBLE PRECISION,
    pm10 DOUBLE PRECISION,
    uv_index_max DOUBLE PRECISION,
    raw_json JSONB
);

CREATE TABLE IF NOT EXISTS packing_items (
    id SERIAL PRIMARY KEY,
    trip_id INTEGER NOT NULL REFERENCES trips(id) ON DELETE CASCADE,
    item_name VARCHAR(255) NOT NULL,
    category VARCHAR(64),
    quantity INTEGER NOT NULL DEFAULT 1,
    reasoning TEXT,
    is_packed BOOLEAN NOT NULL DEFAULT FALSE,
    source VARCHAR(32) NOT NULL DEFAULT 'agent',        -- agent|user
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE (trip_id, item_name)
);

-- Basic btree indexes. No ANN index (ivfflat) yet - the catalog is small
-- (tens/hundreds of rows), a sequential scan with pgvector's <=> operator
-- is fine. If the catalog grows a lot, add e.g.:
--   CREATE INDEX ON destinations USING ivfflat (description_embedding vector_cosine_ops) WITH (lists = 100);
CREATE INDEX IF NOT EXISTS idx_itinerary_items_trip_day ON itinerary_items(trip_id, day_date, sort_order);
CREATE INDEX IF NOT EXISTS idx_weather_snapshots_dest_date ON weather_snapshots(destination_id, snapshot_date, captured_at DESC);
CREATE INDEX IF NOT EXISTS idx_packing_items_trip ON packing_items(trip_id);
CREATE INDEX IF NOT EXISTS idx_activities_destination ON activities(destination_id);
CREATE INDEX IF NOT EXISTS idx_trips_user ON trips(user_id);
