# Databricks notebook source
# /// script
# [tool.databricks.environment]
# environment_version = "5"
# ///
# DBTITLE 1,Weather Sync Scheduled Job
# MAGIC %md
# MAGIC # Scheduled Weather Sync Job
# MAGIC
# MAGIC This notebook automatically syncs weather data from the National Weather Service API.
# MAGIC
# MAGIC **Schedule:** Daily at current time
# MAGIC
# MAGIC **What it does:**
# MAGIC 1. Fetches active alerts and forecasts for configured locations
# MAGIC 2. Stores data in `weather_documents` table (with deduplication)
# MAGIC 3. Generates embeddings automatically via the app
# MAGIC
# MAGIC **Monitored Locations:**
# MAGIC - Seattle, WA
# MAGIC - Chicago, IL
# MAGIC - Austin, TX
# MAGIC - Miami, FL
# MAGIC - Denver, CO

# COMMAND ----------

# DBTITLE 1,Install Dependencies
# Note: Using psycopg (v3) instead of psycopg2 to avoid C library conflicts on Serverless
%pip install -q 'databricks-sdk>=0.118.0' sentence-transformers requests psycopg

# COMMAND ----------

# DBTITLE 1,Restart Python
dbutils.library.restartPython()

# COMMAND ----------

# MAGIC %md
# MAGIC ## Configuration Widgets
# MAGIC
# MAGIC These widgets allow you to override default settings when running this notebook as a scheduled job.

# COMMAND ----------

# DBTITLE 1,Setup Configuration
import json

# Configuration widgets
dbutils.widgets.text("locations_json", 
                     json.dumps([
                         {"city": "Seattle", "state": "WA"},
                         {"city": "Chicago", "state": "IL"},
                         {"city": "Austin", "state": "TX"},
                         {"city": "Miami", "state": "FL"},
                         {"city": "Denver", "state": "CO"}
                     ]),
                     "Locations (JSON array)")
dbutils.widgets.text("batch_size", "50", "Batch size for embedding generation")
dbutils.widgets.dropdown("include_alerts", "true", ["true", "false"], "Include alerts")
dbutils.widgets.dropdown("include_forecasts", "true", ["true", "false"], "Include forecasts")
dbutils.widgets.text("embedding_model", "sentence-transformers/all-MiniLM-L6-v2", "Embedding model")

# Parse configuration
LOCATIONS = json.loads(dbutils.widgets.get("locations_json"))
BATCH_SIZE = int(dbutils.widgets.get("batch_size"))
INCLUDE_ALERTS = dbutils.widgets.get("include_alerts") == "true"
INCLUDE_FORECASTS = dbutils.widgets.get("include_forecasts") == "true"
EMBEDDING_MODEL = dbutils.widgets.get("embedding_model")

print(f"Configuration:")
print(f"  Locations: {len(LOCATIONS)} cities")
print(f"  Batch size: {BATCH_SIZE}")
print(f"  Include alerts: {INCLUDE_ALERTS}")
print(f"  Include forecasts: {INCLUDE_FORECASTS}")
print(f"  Embedding model: {EMBEDDING_MODEL}")

# COMMAND ----------

# MAGIC %md
# MAGIC ## Setup Lakebase Connection
# MAGIC
# MAGIC Retrieve connection details from Databricks Secrets and establish connection to the Lakebase Postgres instance.

# COMMAND ----------

# DBTITLE 1,Resolve Lakebase Connection
import base64
import sys
import os
from databricks.sdk import WorkspaceClient

# Add project directory to path to import local modules
project_dir = "/Workspace/Users/ronaldramir@gmail.com/Vector_Weather_Retrieval_Service"
if project_dir not in sys.path:
    sys.path.insert(0, project_dir)

# Get Lakebase connection URL from secrets
w = WorkspaceClient()

def get_lakebase_url() -> str:
    """Retrieve and decode the Lakebase connection URL from Databricks Secrets."""
    secret = w.secrets.get_secret(scope="weather-database", key="lakebase-url")
    
    # First decode (SDK stores in base64)
    first_decode = base64.b64decode(secret.value).decode("utf-8")
    
    # Check if double-encoded
    if not first_decode.startswith("postgresql://"):
        # Double-encoded, decode again
        decoded = base64.b64decode(first_decode).decode("utf-8")
    else:
        decoded = first_decode
    
    if not decoded.startswith("postgresql://"):
        raise ValueError("Invalid connection URL format")
    
    return decoded

lakebase_url = get_lakebase_url()
print("✅ Successfully retrieved Lakebase connection URL")
print(f"   Connection string: postgresql://***@{lakebase_url.split('@')[1].split('/')[0]}/***")

# COMMAND ----------

# DBTITLE 1,Test Connection
import psycopg

print("Testing Lakebase connection...")

try:
    conn = psycopg.connect(lakebase_url)
    cursor = conn.cursor()
    
    # Test query - count existing documents
    cursor.execute("SELECT COUNT(*) FROM weather_documents")
    doc_count = cursor.fetchone()[0]
    
    cursor.execute("SELECT COUNT(*) FROM weather_embeddings")
    emb_count = cursor.fetchone()[0]
    
    cursor.close()
    conn.close()
    
    print(f"✅ Connection successful!")
    print(f"   Current documents: {doc_count}")
    print(f"   Current embeddings: {emb_count}")
    
except Exception as e:
    print(f"❌ Connection failed: {e}")
    raise

# COMMAND ----------

# MAGIC %md
# MAGIC ## Import Project Modules
# MAGIC
# MAGIC Import the weather client and helper modules from the project.

# COMMAND ----------

# DBTITLE 1,Import Weather Client and Helpers
import logging
import hashlib
from datetime import datetime, timezone
from typing import List, Dict, Any, Tuple

import psycopg.types.json
from sentence_transformers import SentenceTransformer

# Import project modules
from weather_client import WeatherClient

# Configure logging
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger(__name__)

print("✅ Imported project modules successfully")

# COMMAND ----------

# MAGIC %md
# MAGIC ## Helper Functions
# MAGIC
# MAGIC Define helper functions for document ID generation, chunking, and database operations.

# COMMAND ----------

# DBTITLE 1,Define Helper Functions
# Constants from project spec
CHUNK_SIZE = 800
CHUNK_OVERLAP = 100

def generate_document_id(location: str, source_type: str, issued_at: str, headline: str) -> str:
    """Generate a stable SHA-256 hash ID for deduplication."""
    key = f"{location}|{source_type}|{issued_at}|{headline}"
    return hashlib.sha256(key.encode()).hexdigest()[:32]

def chunk_text(text: str, chunk_size: int = CHUNK_SIZE, overlap: int = CHUNK_OVERLAP) -> List[str]:
    """Split text into overlapping chunks."""
    if len(text) <= chunk_size:
        return [text]
    
    chunks = []
    start = 0
    
    while start < len(text):
        end = start + chunk_size
        chunk = text[start:end]
        chunks.append(chunk)
        start += chunk_size - overlap
        
        if start < len(text) and len(text) - start < overlap:
            break
    
    return chunks

def upsert_documents(conn, documents: List[Dict[str, Any]]) -> int:
    """Upsert weather documents into weather_documents table."""
    if not documents:
        return 0
    
    insert_sql = """
        INSERT INTO weather_documents 
            (id, location, source_type, headline, narrative_text, issued_at, payload, synced_at)
        VALUES %s
        ON CONFLICT (id) DO UPDATE SET
            narrative_text = EXCLUDED.narrative_text,
            payload = EXCLUDED.payload,
            synced_at = EXCLUDED.synced_at
    """
    
    rows = [
        (
            doc["id"],
            doc["location"],
            doc["source_type"],
            doc["headline"],
            doc["narrative_text"],
            doc["issued_at"],
            psycopg.types.json.Json(doc["payload"]),
            datetime.now(timezone.utc)
        )
        for doc in documents
    ]
    
    with conn.cursor() as cursor:
        # psycopg3: iterate and execute individual inserts
        for row in rows:
            cursor.execute(
                insert_sql.replace("VALUES %s", "VALUES (%s, %s, %s, %s, %s, %s, %s, %s)"),
                row
            )
        conn.commit()
        rowcount = len(rows)
    
    return rowcount

def generate_embeddings_batch(model: SentenceTransformer, documents: List[Dict[str, Any]]) -> List[Tuple]:
    """Generate embeddings for a batch of documents."""
    rows = []
    
    for doc in documents:
        doc_id = doc["id"]
        narrative = doc["narrative_text"]
        
        if not narrative or not narrative.strip():
            logger.warning(f"Skipping document {doc_id}: empty narrative_text")
            continue
        
        chunks = chunk_text(narrative, CHUNK_SIZE, CHUNK_OVERLAP)
        embeddings = model.encode(chunks, show_progress_bar=False)
        
        created_at = datetime.now(timezone.utc)
        for idx, (chunk, embedding) in enumerate(zip(chunks, embeddings)):
            rows.append((
                doc_id,
                idx,
                chunk,
                embedding.tolist(),
                EMBEDDING_MODEL,
                created_at,
            ))
    
    return rows

def write_embeddings_batch(conn, rows: List[Tuple]) -> int:
    """Write embeddings to weather_embeddings table."""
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
    
    with conn.cursor() as cursor:
        # psycopg3 doesn't have execute_values, use executemany instead
        for row in rows:
            cursor.execute(insert_sql.replace("VALUES %s", "VALUES (%s, %s, %s, %s::vector, %s, %s)"), row)
        conn.commit()
        rowcount = cursor.rowcount
    
    return rowcount

print("✅ Helper functions defined")

# COMMAND ----------

# MAGIC %md
# MAGIC ## Main Sync Pipeline
# MAGIC
# MAGIC 1. Fetch weather data from NWS API for configured locations
# MAGIC 2. Upsert documents to `weather_documents` table
# MAGIC 3. Generate embeddings for new documents
# MAGIC 4. Write embeddings to `weather_embeddings` table

# COMMAND ----------

# DBTITLE 1,Execute Weather Sync Pipeline
import time

start_time = datetime.now()
logger.info("="*70)
logger.info("Starting Weather Sync Job")
logger.info(f"Timestamp: {start_time.isoformat()}")
logger.info("="*70)

# Initialize weather client
client = WeatherClient()

# Collect all documents
all_documents = []

logger.info(f"\nFetching weather data for {len(LOCATIONS)} locations...")

for location in LOCATIONS:
    city = location["city"]
    state = location["state"]
    location_str = f"{city}, {state}"
    
    logger.info(f"\n📍 Processing: {location_str}")
    
    try:
        # Geocode if needed (WeatherClient handles this)
        lat, lon = client.geocode_city_state(city, state)
        grid_info = client.resolve_grid_point(lat, lon)
        
        # Fetch alerts
        if INCLUDE_ALERTS:
            logger.info(f"  Fetching alerts for {state}...")
            alerts = client.fetch_alerts(area=state, limit=20)
            logger.info(f"  Found {len(alerts)} alerts")
            
            for alert in alerts:
                props = alert.get("properties", {})
                
                # Extract narrative text
                description = props.get("description", "")
                instruction = props.get("instruction", "")
                narrative = f"{description}\n\n{instruction}".strip()
                
                if not narrative:
                    continue
                
                # Generate document ID
                issued_at = props.get("sent", datetime.now(timezone.utc).isoformat())
                headline = props.get("event", "Weather Alert")
                doc_id = generate_document_id(location_str, "alert", issued_at, headline)
                
                all_documents.append({
                    "id": doc_id,
                    "location": location_str,
                    "source_type": "alert",
                    "headline": headline,
                    "narrative_text": narrative,
                    "issued_at": issued_at,
                    "payload": alert
                })
        
        # Fetch forecasts
        if INCLUDE_FORECASTS:
            logger.info(f"  Fetching forecast...")
            forecast_data = client.fetch_forecast(lat, lon)
            
            if forecast_data:
                periods = forecast_data.get("properties", {}).get("periods", [])
                logger.info(f"  Found {len(periods)} forecast periods")
                
                for period in periods:
                    narrative = period.get("detailedForecast", "")
                    
                    if not narrative or not narrative.strip():
                        continue
                    
                    issued_at = forecast_data.get("properties", {}).get("updated", datetime.now(timezone.utc).isoformat())
                    headline = period.get("name", "Forecast")
                    doc_id = generate_document_id(location_str, "forecast", issued_at, headline)
                    
                    all_documents.append({
                        "id": doc_id,
                        "location": location_str,
                        "source_type": "forecast",
                        "headline": headline,
                        "narrative_text": narrative,
                        "issued_at": issued_at,
                        "payload": period
                    })
        
        # Rate limiting - be nice to NWS API
        time.sleep(0.5)
        
    except Exception as e:
        logger.error(f"  ❌ Failed to process {location_str}: {e}")
        continue

logger.info(f"\n📊 Collected {len(all_documents)} total documents")

# Upsert documents to database
if all_documents:
    logger.info("\n💾 Writing documents to weather_documents table...")
    conn = psycopg.connect(lakebase_url)
    try:
        docs_written = upsert_documents(conn, all_documents)
        logger.info(f"✅ Upserted {docs_written} documents")
    finally:
        conn.close()
else:
    logger.warning("⚠️  No documents to write")

logger.info("\n" + "="*70)

# COMMAND ----------

# MAGIC %md
# MAGIC ## Generate Embeddings for New Documents
# MAGIC
# MAGIC Process documents that don't have embeddings yet and generate vectors.

# COMMAND ----------

# DBTITLE 1,Generate and Write Embeddings
logger.info("Loading embedding model...")
model = SentenceTransformer(EMBEDDING_MODEL)
logger.info(f"✅ Model loaded: {EMBEDDING_MODEL}")

# Fetch documents without embeddings
conn = psycopg.connect(lakebase_url)
try:
    query = """
        SELECT d.id, d.location, d.source_type, d.headline, d.narrative_text
        FROM weather_documents d
        LEFT JOIN weather_embeddings e ON e.document_id = d.id
        WHERE e.document_id IS NULL
        ORDER BY d.synced_at DESC
        LIMIT 500
    """
    
    cursor = conn.cursor(row_factory=psycopg.rows.dict_row)
    cursor.execute(query)
    documents_to_embed = [dict(row) for row in cursor.fetchall()]
    cursor.close()
    
    logger.info(f"\n📊 Found {len(documents_to_embed)} documents without embeddings")
    
    if documents_to_embed:
        # Process in batches
        total_embeddings = 0
        
        for i in range(0, len(documents_to_embed), BATCH_SIZE):
            batch = documents_to_embed[i:i + BATCH_SIZE]
            logger.info(f"\nProcessing batch {i // BATCH_SIZE + 1} ({len(batch)} documents)...")
            
            # Generate embeddings
            rows = generate_embeddings_batch(model, batch)
            
            # Write to database
            count = write_embeddings_batch(conn, rows)
            total_embeddings += count
            logger.info(f"  ✅ Wrote {count} embedding rows")
        
        logger.info(f"\n✅ Total embeddings created: {total_embeddings}")
    else:
        logger.info("  ℹ️  All documents already have embeddings")
        total_embeddings = 0
    
finally:
    conn.close()

logger.info("\n" + "="*70)

# COMMAND ----------

# MAGIC %md
# MAGIC ## Job Summary
# MAGIC
# MAGIC Final statistics and completion status.

# COMMAND ----------

# DBTITLE 1,Print Summary
end_time = datetime.now()
elapsed = (end_time - start_time).total_seconds()

logger.info("Weather Sync Job Complete")
logger.info("="*70)
logger.info(f"📊 Summary:")
logger.info(f"   Locations processed: {len(LOCATIONS)}")
logger.info(f"   Documents collected: {len(all_documents) if all_documents else 0}")
logger.info(f"   Documents written: {docs_written if all_documents else 0}")
logger.info(f"   Embeddings created: {total_embeddings}")
logger.info(f"   Elapsed time: {elapsed:.2f} seconds")
logger.info(f"   Completed at: {end_time.isoformat()}")
logger.info("="*70)

print("\n✅ Weather sync job completed successfully!")
print(f"\n📈 Results:")
print(f"   • {len(all_documents) if all_documents else 0} weather documents synced")
print(f"   • {total_embeddings} new embeddings generated")
print(f"   • {elapsed:.1f}s total execution time")