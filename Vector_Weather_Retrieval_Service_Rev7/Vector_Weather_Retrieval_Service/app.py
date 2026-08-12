"""Weather Pipeline Flask API.

Provides REST endpoints for:
  - POST /weather/sync: Fetch weather data from NWS API and store in weather_documents
  - POST /weather/search: Vector similarity search across weather embeddings
  - GET /healthz: Health check

Requires:
  - Lakebase Postgres instance with weather_documents and weather_embeddings tables
  - Secret: weather-database/lakebase-url
  - Embedding model: sentence-transformers/all-MiniLM-L6-v2 (384 dimensions)
"""

import hashlib
import json
import logging
import os
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from flask import Flask, jsonify, request, render_template
from sentence_transformers import SentenceTransformer
import psycopg2.extras
from databricks.sdk import WorkspaceClient
from databricks.sdk.service.serving import ChatMessage, ChatMessageRole

import lakebase
from weather_client import (
    WeatherClient,
    extract_narrative_from_alert,
    extract_narrative_from_forecast
)

# Configure logging
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger(__name__)

# Initialize Flask app
app = Flask(__name__)

# Initialize Weather Client
weather_client = WeatherClient()
logger.info("Weather client initialized")

# Initialize Databricks Workspace Client for LLM endpoint
try:
    workspace_client = WorkspaceClient()
    # Use available Foundation Model endpoint (70B parameters, latest version)
    LLM_ENDPOINT = "databricks-meta-llama-3-3-70b-instruct"
    logger.info(f"Workspace client initialized for LLM endpoint: {LLM_ENDPOINT}")
except Exception as e:
    logger.warning(f"Could not initialize workspace client for LLM: {e}. LLM summaries will be disabled.")
    workspace_client = None
    LLM_ENDPOINT = None

# Load embedding model once at startup (expensive operation)
logger.info("Loading embedding model: sentence-transformers/all-MiniLM-L6-v2")
EMBEDDING_MODEL = SentenceTransformer("sentence-transformers/all-MiniLM-L6-v2")
EMBEDDING_DIM = 384
logger.info(f"Embedding model loaded (dimension: {EMBEDDING_DIM})")

# Chunking parameters (same as ingest_weather_embeddings.py)
CHUNK_SIZE = 800
CHUNK_OVERLAP = 100

# DDL for weather_documents table
WEATHER_DOCUMENTS_DDL = """
CREATE TABLE IF NOT EXISTS weather_documents (
    id TEXT PRIMARY KEY,
    location TEXT NOT NULL,
    source_type TEXT NOT NULL CHECK (source_type IN ('alert', 'forecast')),
    headline TEXT,
    narrative_text TEXT NOT NULL,
    issued_at TIMESTAMPTZ NOT NULL,
    payload JSONB,
    synced_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_weather_documents_location ON weather_documents(location);
CREATE INDEX IF NOT EXISTS idx_weather_documents_source_type ON weather_documents(source_type);
CREATE INDEX IF NOT EXISTS idx_weather_documents_issued_at ON weather_documents(issued_at DESC);

COMMENT ON TABLE weather_documents IS 'Raw weather data from NWS API (alerts and forecasts)';
COMMENT ON COLUMN weather_documents.id IS 'Unique document identifier for deduplication';
COMMENT ON COLUMN weather_documents.source_type IS 'Data source: alert or forecast';
COMMENT ON COLUMN weather_documents.narrative_text IS 'Full text to be embedded';
COMMENT ON COLUMN weather_documents.payload IS 'Original JSON payload from NWS API';
"""

# DDL for weather_embeddings table
WEATHER_EMBEDDINGS_DDL = """
CREATE EXTENSION IF NOT EXISTS vector;

CREATE TABLE IF NOT EXISTS weather_embeddings (
    id SERIAL PRIMARY KEY,
    document_id TEXT NOT NULL REFERENCES weather_documents(id) ON DELETE CASCADE,
    chunk_index INTEGER NOT NULL,
    chunk_text TEXT NOT NULL,
    embedding vector(384) NOT NULL,
    model_name TEXT NOT NULL DEFAULT 'sentence-transformers/all-MiniLM-L6-v2',
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE(document_id, chunk_index)
);

CREATE INDEX IF NOT EXISTS idx_weather_embeddings_document_id ON weather_embeddings(document_id);
CREATE INDEX IF NOT EXISTS idx_weather_embeddings_vector 
    ON weather_embeddings USING hnsw (embedding vector_cosine_ops);

COMMENT ON TABLE weather_embeddings IS 'Vector embeddings of weather document chunks';
COMMENT ON COLUMN weather_embeddings.chunk_index IS 'Sequential chunk number within document';
COMMENT ON COLUMN weather_embeddings.embedding IS '384-dimensional vector from all-MiniLM-L6-v2';
"""


def ensure_tables():
    """Ensure weather_documents and weather_embeddings tables exist."""
    try:
        with lakebase.get_connection() as conn:
            logger.info("Ensuring weather_documents table exists")
            lakebase.ensure_table(conn, "weather_documents", WEATHER_DOCUMENTS_DDL)
            
            logger.info("Ensuring weather_embeddings table exists")
            lakebase.ensure_table(conn, "weather_embeddings", WEATHER_EMBEDDINGS_DDL)
            
        logger.info("All tables verified")
    except Exception as e:
        logger.error(f"Failed to ensure tables: {e}")
        raise


def generate_document_id(location: str, source_type: str, issued_at: str, headline: str = "") -> str:
    """Generate stable document ID for deduplication.
    
    Strategy:
    - Alerts: Use NWS 'sent' or 'effective' timestamp from API (stable, official)
    - Forecasts: Use NWS 'updateTime' from API (stable, prevents duplicates on re-sync)
    
    This ensures:
    - Re-syncing the same alert/forecast with unchanged timestamps = upsert (no duplicate)
    - NWS updates the content = new timestamp = new document (intentional)
    
    Args:
        location: Location string
        source_type: 'alert' or 'forecast'
        issued_at: ISO timestamp from NWS API (not client-generated)
        headline: Optional headline for additional uniqueness
    
    Returns:
        Hash-based document ID (SHA-256 truncated to 32 chars)
    """
    # Combine fields to create unique identifier
    key = f"{location}|{source_type}|{issued_at}|{headline}"
    return hashlib.sha256(key.encode()).hexdigest()[:32]


def chunk_text(text: str, chunk_size: int = CHUNK_SIZE, overlap: int = CHUNK_OVERLAP) -> List[str]:
    """Split text into overlapping chunks.
    
    Args:
        text: Text to chunk.
        chunk_size: Maximum characters per chunk.
        overlap: Number of overlapping characters between chunks.
    
    Returns:
        List of text chunks.
    """
    if len(text) <= chunk_size:
        return [text]
    
    chunks = []
    start = 0
    
    while start < len(text):
        end = start + chunk_size
        chunk = text[start:end]
        chunks.append(chunk)
        
        # Move forward by chunk_size - overlap
        start += chunk_size - overlap
        
        # Avoid tiny final chunks
        if start < len(text) and len(text) - start < overlap:
            break
    
    return chunks


def generate_embeddings_for_document(doc_id: str, narrative_text: str) -> List[tuple]:
    """Generate embeddings for a single document.
    
    Args:
        doc_id: Document ID
        narrative_text: Text to embed
    
    Returns:
        List of tuples ready for INSERT:
            (document_id, chunk_index, chunk_text, embedding_list, model_name, created_at)
    """
    if not narrative_text or not narrative_text.strip():
        logger.warning(f"Skipping document {doc_id}: empty narrative_text")
        return []
    
    # Chunk the narrative
    chunks = chunk_text(narrative_text, CHUNK_SIZE, CHUNK_OVERLAP)
    logger.debug(f"Document {doc_id}: split into {len(chunks)} chunks")
    
    # Generate embeddings for all chunks
    embeddings = EMBEDDING_MODEL.encode(chunks, show_progress_bar=False)
    
    # Prepare rows for batch insert
    created_at = datetime.now(timezone.utc)
    rows = []
    for idx, (chunk, embedding) in enumerate(zip(chunks, embeddings)):
        rows.append((
            doc_id,
            idx,
            chunk,
            embedding.tolist(),  # Convert numpy array to list
            "sentence-transformers/all-MiniLM-L6-v2",
            created_at,
        ))
    
    return rows


def write_embeddings_batch(conn, rows: List[tuple]) -> int:
    """Write embeddings to weather_embeddings table using batch insert.
    
    Args:
        conn: Active psycopg2 connection.
        rows: List of tuples from generate_embeddings_for_document().
    
    Returns:
        Number of rows inserted.
    """
    if not rows:
        return 0
    
    insert_sql = """
        INSERT INTO weather_embeddings 
            (document_id, chunk_index, chunk_text, embedding, model_name, created_at)
        VALUES %s
        ON CONFLICT (document_id, chunk_index) DO UPDATE SET
            chunk_text = EXCLUDED.chunk_text,
            embedding = EXCLUDED.embedding,
            created_at = EXCLUDED.created_at
    """
    
    # Use execute_values for fast batch insert
    with conn.cursor() as cursor:
        psycopg2.extras.execute_values(
            cursor,
            insert_sql,
            rows,
            template="(%s, %s, %s, %s::vector, %s, %s)",  # Cast to vector type
        )
        conn.commit()
        rowcount = cursor.rowcount
    
    logger.info(f"Inserted {rowcount} embedding rows")
    return rowcount


def generate_llm_summary(query: str, results: List[Dict]) -> Optional[str]:
    """Generate natural language summary of search results using LLM.
    
    Args:
        query: User's search query
        results: List of search result dictionaries
    
    Returns:
        Natural language summary (max 5 lines) or None if LLM unavailable
    """
    if not workspace_client or not results:
        return None
    
    try:
        # Build context from top 3 results
        context_parts = []
        for idx, result in enumerate(results[:3], 1):
            location = result.get("location", "Unknown")
            headline = result.get("headline", "")
            chunk = result.get("chunk_text", "")[:300]  # Limit chunk size
            context_parts.append(
                f"{idx}. {headline} ({location})\n{chunk}"
            )
        
        context = "\n\n".join(context_parts)
        
        # Craft prompt for concise summary
        prompt = f"""Based on these weather alerts and forecasts, provide a brief summary (maximum 5 lines) answering the user's query.

User Query: {query}

Weather Data:
{context}

Provide a concise, factual summary in 5 lines or less. Focus on the most relevant information for the user's query."""
        
        # Call Foundation Model
        logger.info(f"Generating LLM summary for query: {query}")
        response = workspace_client.serving_endpoints.query(
            name=LLM_ENDPOINT,
            messages=[ChatMessage(role=ChatMessageRole.USER, content=prompt)],
            max_tokens=200,  # Limit tokens for concise response
            temperature=0.3,  # Lower temperature for more factual responses
        )
        
        summary = response.choices[0].message.content.strip()
        logger.info(f"LLM summary generated ({len(summary)} chars)")
        return summary
        
    except Exception as e:
        logger.error(f"Failed to generate LLM summary: {e}")
        return None


@app.route("/", methods=["GET"])
def root():
    """Root endpoint - Serve web interface."""
    return render_template("index.html")


@app.route("/stats", methods=["GET"])
def stats():
    """Get database statistics."""
    try:
        with lakebase.get_connection() as conn:
            doc_count = lakebase.run_query(
                conn,
                "SELECT COUNT(*) as count FROM weather_documents",
                fetch_one=True
            )
            embed_count = lakebase.run_query(
                conn,
                "SELECT COUNT(*) as count FROM weather_embeddings",
                fetch_one=True
            )
            
            return jsonify({
                "documents": doc_count["count"] if doc_count else 0,
                "embeddings": embed_count["count"] if embed_count else 0
            }), 200
    
    except Exception as e:
        logger.error(f"Stats failed: {e}")
        return jsonify({"error": str(e)}), 500


@app.route("/ping", methods=["GET"])
def ping():
    """Simple ping endpoint to test Flask is responding."""
    return jsonify({"status": "pong"}), 200


@app.route("/healthz", methods=["GET"])
def healthz():
    """Health check endpoint."""
    try:
        # Test database connection
        with lakebase.get_connection() as conn:
            result = lakebase.run_query(conn, "SELECT 1 as health", fetch_one=True)
            db_healthy = result and result.get("health") == 1
        
        if db_healthy:
            return jsonify({"status": "healthy", "database": "connected"}), 200
        else:
            return jsonify({"status": "unhealthy", "database": "error"}), 503
    
    except Exception as e:
        logger.error(f"Health check failed: {e}")
        return jsonify({"status": "unhealthy", "error": str(e)}), 503


@app.route("/weather/sync", methods=["POST"])
def sync_weather():
    """Fetch weather data from NWS API and store in weather_documents.
    
    Request body:
        {
            "locations": [
                {"city": "Seattle", "state": "WA", "lat": 47.6062, "lon": -122.3321},
                {"lat": 41.8781, "lon": -87.6298}  # Chicago (lat/lon only)
            ],
            "include_alerts": true,    # Optional, default true
            "include_forecasts": true, # Optional, default true
            "limit": 50                # Optional, max items per location
        }
    
    Returns:
        {
            "synced": 15,
            "documents": [{"id": "...", "location": "...", "source_type": "..."}]
        }
    """
    try:
        data = request.get_json()
        
        if not data or "locations" not in data:
            return jsonify({"error": "Missing 'locations' in request body"}), 400
        
        locations = data["locations"]
        include_alerts = data.get("include_alerts", True)
        include_forecasts = data.get("include_forecasts", True)
        limit = data.get("limit", 50)
        
        if not isinstance(locations, list) or len(locations) == 0:
            return jsonify({"error": "'locations' must be a non-empty list"}), 400
        
        # Ensure tables exist
        ensure_tables()
        
        synced_documents = []
        
        with lakebase.get_connection() as conn:
            for location in locations:
                lat = location.get("lat")
                lon = location.get("lon")
                city = location.get("city")
                state = location.get("state")
                
                # If no coordinates provided, try to geocode from city/state
                if (not lat or not lon) and city and state:
                    try:
                        logger.info(f"Geocoding {city}, {state}")
                        lat, lon = weather_client.geocode_city_state(city, state)
                    except Exception as e:
                        logger.error(f"Geocoding failed for {city}, {state}: {e}")
                        continue
                
                # Validate we have coordinates now
                if not lat or not lon:
                    logger.warning(f"Skipping location - need either (lat, lon) or (city, state): {location}")
                    continue
                
                # Resolve location name from NWS grid point
                try:
                    grid = weather_client.resolve_grid_point(lat, lon)
                    location_str = f"{grid['city']}, {grid['state']}"
                    logger.info(f"Using location: {location_str} ({lat:.4f}, {lon:.4f})")
                except Exception as e:
                    logger.error(f"Failed to resolve grid point for ({lat}, {lon}): {e}")
                    location_str = city if city else f"{lat}, {lon}"
                    continue
                
                # Fetch alerts
                if include_alerts:
                    try:
                        state = grid.get("state", "")[:2]  # Two-letter state code
                        alerts = weather_client.fetch_alerts(area=state)
                        
                        for alert in alerts[:limit]:
                            props = alert.get("properties", {})
                            
                            # Extract fields
                            alert_id = props.get("id", "")
                            headline = props.get("headline", "")
                            narrative = extract_narrative_from_alert(alert)
                            issued_at = props.get("sent", props.get("effective", ""))
                            
                            if not alert_id or not narrative or not issued_at:
                                continue
                            
                            # Generate stable document ID
                            doc_id = generate_document_id(location_str, "alert", issued_at, headline)
                            
                            # Upsert document
                            upsert_sql = """
                                INSERT INTO weather_documents 
                                    (id, location, source_type, headline, narrative_text, issued_at, payload, synced_at)
                                VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
                                ON CONFLICT (id) DO UPDATE SET
                                    narrative_text = EXCLUDED.narrative_text,
                                    payload = EXCLUDED.payload,
                                    synced_at = EXCLUDED.synced_at
                            """
                            
                            lakebase.run_write(
                                conn,
                                upsert_sql,
                                [(
                                    doc_id,
                                    location_str,
                                    "alert",
                                    headline,
                                    narrative,
                                    issued_at,
                                    json.dumps(alert),
                                    datetime.now(timezone.utc).isoformat(),
                                )],
                            )
                            
                            synced_documents.append({
                                "id": doc_id,
                                "location": location_str,
                                "source_type": "alert",
                                "headline": headline,
                            })
                        
                        logger.info(f"Synced {len(alerts[:limit])} alerts for {location_str}")
                    
                    except Exception as e:
                        logger.error(f"Failed to fetch alerts for {location_str}: {e}")
                
                # Fetch forecasts
                if include_forecasts:
                    try:
                        forecast = weather_client.fetch_forecast(lat, lon)
                        narrative = extract_narrative_from_forecast(forecast)
                        
                        if narrative:
                            # Use NWS updateTime as issued_at for stable IDs
                            # This prevents duplicates on re-sync unless the forecast actually updated
                            forecast_props = forecast.get("properties", {})
                            issued_at = forecast_props.get("updateTime", forecast_props.get("generatedAt", ""))
                            
                            if not issued_at:
                                # Fallback to current time only if NWS data is missing timestamps
                                logger.warning(f"Forecast for {location_str} missing updateTime, using current time")
                                issued_at = datetime.now(timezone.utc).isoformat()
                            
                            headline = f"Forecast for {location_str}"
                            
                            # Generate stable document ID
                            doc_id = generate_document_id(location_str, "forecast", issued_at, headline)
                            
                            # Upsert document
                            upsert_sql = """
                                INSERT INTO weather_documents 
                                    (id, location, source_type, headline, narrative_text, issued_at, payload, synced_at)
                                VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
                                ON CONFLICT (id) DO UPDATE SET
                                    narrative_text = EXCLUDED.narrative_text,
                                    payload = EXCLUDED.payload,
                                    synced_at = EXCLUDED.synced_at
                            """
                            
                            lakebase.run_write(
                                conn,
                                upsert_sql,
                                [(
                                    doc_id,
                                    location_str,
                                    "forecast",
                                    headline,
                                    narrative,
                                    issued_at,
                                    json.dumps(forecast),
                                    datetime.now(timezone.utc).isoformat(),
                                )],
                            )
                            
                            synced_documents.append({
                                "id": doc_id,
                                "location": location_str,
                                "source_type": "forecast",
                                "headline": headline,
                            })
                            
                            logger.info(f"Synced forecast for {location_str}")
                    
                    except Exception as e:
                        logger.error(f"Failed to fetch forecast for {location_str}: {e}")
            
            # Generate embeddings automatically for all synced documents
            logger.info(f"Generating embeddings for {len(synced_documents)} documents")
            total_embeddings = 0
            
            for doc in synced_documents:
                doc_id = doc["id"]
                
                # Fetch the narrative text from the document we just inserted
                fetch_sql = "SELECT narrative_text FROM weather_documents WHERE id = %s"
                result = lakebase.run_query(conn, fetch_sql, (doc_id,), fetch_one=True)
                
                if result and result.get("narrative_text"):
                    narrative_text = result["narrative_text"]
                    
                    # Generate embeddings for this document
                    embedding_rows = generate_embeddings_for_document(doc_id, narrative_text)
                    
                    # Write embeddings to database
                    if embedding_rows:
                        count = write_embeddings_batch(conn, embedding_rows)
                        total_embeddings += count
                        logger.debug(f"Generated {count} embeddings for document {doc_id}")
            
            logger.info(f"Successfully generated {total_embeddings} embeddings")
        
        return jsonify({
            "synced": len(synced_documents),
            "embeddings_generated": total_embeddings,
            "documents": synced_documents,
        }), 200
    
    except Exception as e:
        logger.error(f"Sync failed: {e}")
        return jsonify({"error": str(e)}), 500


@app.route("/weather/search", methods=["POST"])
def search_weather():
    """Vector similarity search across weather embeddings with optional LLM summary.
    
    Request body:
        {
            "query": "risk of flooding near rivers",
            "top_k": 5,              # Optional, default 5, max 20
            "min_similarity": 0.5,   # Optional, minimum similarity score
            "summarize": true        # Optional, generate LLM summary (default: false)
        }
    
    Returns:
        {
            "query": "risk of flooding near rivers",
            "results": [
                {
                    "document_id": "...",
                    "location": "Seattle, WA",
                    "source_type": "alert",
                    "headline": "Flood Warning",
                    "chunk_text": "...",
                    "similarity": 0.87
                }
            ],
            "summary": "Brief LLM-generated summary (if summarize=true)..."
        }
    """
    try:
        data = request.get_json()
        
        if not data or "query" not in data:
            return jsonify({"error": "Missing 'query' in request body"}), 400
        
        query = data["query"].strip()
        top_k = min(data.get("top_k", data.get("limit", 5)), 20)  # Cap at 20, support both 'top_k' and 'limit'
        min_similarity = data.get("min_similarity", 0.0)
        location_filter = data.get("location", "").strip()  # Optional location filter
        summarize = data.get("summarize", False)  # Optional LLM summary generation
        
        if not query:
            return jsonify({"error": "'query' cannot be empty"}), 400
        
        if top_k < 1:
            return jsonify({"error": "'top_k' must be at least 1"}), 400
        
        # Generate query embedding
        logger.info(f"Generating embedding for query: {query}")
        query_embedding = EMBEDDING_MODEL.encode(query).tolist()
        
        # Build dynamic SQL with optional location filter
        location_condition = ""
        sql_params = [query_embedding, query_embedding, min_similarity]
        
        if location_filter:
            # Use ILIKE for case-insensitive partial matching
            location_condition = "AND d.location ILIKE %s"
            sql_params.append(f"%{location_filter}%")
            logger.info(f"Applying location filter: {location_filter}")
        
        # Add final params (query_embedding for ORDER BY, top_k for LIMIT)
        sql_params.extend([query_embedding, top_k])
        
        # Vector similarity search with optional location filter
        search_sql = f"""
            SELECT 
                d.id as document_id,
                d.location,
                d.source_type,
                d.headline,
                d.issued_at,
                e.chunk_text,
                1 - (e.embedding <=> %s::vector) AS similarity
            FROM weather_embeddings e
            JOIN weather_documents d ON d.id = e.document_id
            WHERE 1 - (e.embedding <=> %s::vector) >= %s
            {location_condition}
            ORDER BY e.embedding <=> %s::vector
            LIMIT %s
        """
        
        with lakebase.get_connection() as conn:
            results = lakebase.run_query(
                conn,
                search_sql,
                tuple(sql_params),
            )
        
        # Format results
        formatted_results = []
        for row in results:
            formatted_results.append({
                "document_id": row["document_id"],
                "location": row["location"],
                "source_type": row["source_type"],
                "headline": row["headline"],
                "issued_at": row["issued_at"],
                "chunk_text": row["chunk_text"],
                "similarity": round(float(row["similarity"]), 4),
            })
        
        logger.info(f"Found {len(formatted_results)} results for query: {query}")
        
        # Generate LLM summary if requested
        summary = None
        if summarize and formatted_results:
            summary = generate_llm_summary(query, formatted_results)
        
        response = {
            "query": query,
            "results": formatted_results,
        }
        
        # Include summary in response if generated
        if summary:
            response["summary"] = summary
        
        return jsonify(response), 200
    
    except Exception as e:
        logger.error(f"Search failed: {e}")
        return jsonify({"error": str(e)}), 500


if __name__ == "__main__":
    # Ensure tables exist on startup
    try:
        ensure_tables()
    except Exception as e:
        logger.error(f"Failed to initialize tables: {e}")
        # Don't fail startup, tables might already exist
    
    # Run Flask app (port 8000 is required by Databricks Apps)
    host = os.getenv('FLASK_RUN_HOST', '0.0.0.0')
    port = int(os.getenv('FLASK_RUN_PORT', 8000))
    app.run(host=host, port=port, debug=False)
