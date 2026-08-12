-- ============================================================================
-- Weather Documents Table Setup
-- ============================================================================
-- This table stores raw weather data (alerts and forecasts) from the National
-- Weather Service API before vectorization.
--
-- Run this script ONCE in your new Lakebase SQL editor before starting the
-- weather pipeline.
-- ============================================================================

-- Create the weather_documents table
CREATE TABLE IF NOT EXISTS weather_documents (
    id TEXT PRIMARY KEY,
    location TEXT NOT NULL,
    source_type TEXT NOT NULL CHECK (source_type IN ('alert', 'forecast')),
    headline TEXT NOT NULL,
    narrative_text TEXT NOT NULL,
    issued_at TIMESTAMPTZ NOT NULL,
    payload JSONB NOT NULL,
    synced_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- Create indexes for common query patterns
CREATE INDEX IF NOT EXISTS idx_weather_documents_location 
    ON weather_documents (location);

CREATE INDEX IF NOT EXISTS idx_weather_documents_source_type 
    ON weather_documents (source_type);

CREATE INDEX IF NOT EXISTS idx_weather_documents_issued_at 
    ON weather_documents (issued_at DESC);

CREATE INDEX IF NOT EXISTS idx_weather_documents_synced_at 
    ON weather_documents (synced_at DESC);

-- Composite index for filtered queries
CREATE INDEX IF NOT EXISTS idx_weather_documents_location_source_type 
    ON weather_documents (location, source_type, issued_at DESC);

COMMENT ON TABLE weather_documents IS 
    'Raw weather documents (alerts and forecasts) from National Weather Service API';

COMMENT ON COLUMN weather_documents.id IS 
    'Stable deduplication key: alert ID or hash(location + issued_at) for forecasts';

COMMENT ON COLUMN weather_documents.location IS 
    'City, State or lat/lon coordinates';

COMMENT ON COLUMN weather_documents.source_type IS 
    'Type of document: "alert" or "forecast"';

COMMENT ON COLUMN weather_documents.headline IS 
    'Alert event name (e.g., "Flash Flood Warning") or forecast period name';

COMMENT ON COLUMN weather_documents.narrative_text IS 
    'Free-text content to be embedded: alert description/instruction or detailed forecast';

COMMENT ON COLUMN weather_documents.issued_at IS 
    'When the alert/forecast was issued by NWS';

COMMENT ON COLUMN weather_documents.payload IS 
    'Raw JSON response from NWS API for traceability';

-- Verify the table was created successfully
SELECT 
    table_name,
    column_name,
    data_type,
    is_nullable,
    column_default
FROM information_schema.columns
WHERE table_name = 'weather_documents'
ORDER BY ordinal_position;