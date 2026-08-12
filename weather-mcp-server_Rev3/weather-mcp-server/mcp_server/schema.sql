-- Weather query/prediction log - supports a future dashboard, not required by it.
-- Run this against your Lakebase Postgres database before deploying the MCP server.

CREATE TABLE IF NOT EXISTS weather_queries (
    id SERIAL PRIMARY KEY,
    created_at TIMESTAMP NOT NULL DEFAULT NOW(),
    tool_name VARCHAR(64) NOT NULL,
    location VARCHAR(255),
    request_params JSONB,
    status VARCHAR(16) NOT NULL,        -- 'success' | 'error'
    result_summary JSONB,
    user_identity VARCHAR(255),
    error_message TEXT
);

CREATE INDEX IF NOT EXISTS idx_weather_queries_created_at ON weather_queries(created_at DESC);
CREATE INDEX IF NOT EXISTS idx_weather_queries_tool_name  ON weather_queries(tool_name);
CREATE INDEX IF NOT EXISTS idx_weather_queries_location   ON weather_queries(location);
