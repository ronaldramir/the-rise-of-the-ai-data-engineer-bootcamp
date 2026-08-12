#!/usr/bin/env python3
"""
Weather Data Sync Script - Optimized for Serverless

Syncs weather data from NWS API directly to Postgres database.
Generates embeddings for vector search with memory optimization.
"""

import sys
import json
import hashlib
import gc
from datetime import datetime, timezone
from collections import defaultdict

# Add project directory to path
sys.path.append('/Workspace/Users/ronaldramir@gmail.com/Vector_Weather_Retrieval_Service')

import lakebase
from weather_client import WeatherClient, extract_narrative_from_alert, extract_narrative_from_forecast
import psycopg2.extras

# Constants
CHUNK_SIZE = 800
CHUNK_OVERLAP = 100

# Locations to monitor
LOCATIONS = [
    {"city": "Seattle", "state": "WA"},
    {"city": "Chicago", "state": "IL"},
    {"city": "Austin", "state": "TX"},
    {"city": "Miami", "state": "FL"},
    {"city": "Denver", "state": "CO"},
]


def generate_document_id(location, source_type, issued_at, headline):
    """Generate unique document ID (same as in app.py)"""
    key = f"{location}|{source_type}|{issued_at}|{headline}"
    return hashlib.sha256(key.encode()).hexdigest()[:32]


def chunk_text(text, chunk_size=CHUNK_SIZE, overlap=CHUNK_OVERLAP):
    """Split text into overlapping chunks"""
    if len(text) <= chunk_size:
        return [text]
    chunks = []
    start = 0
    while start < len(text):
        end = start + chunk_size
        chunks.append(text[start:end])
        start = end - overlap
    return chunks


def load_embedding_model():
    """Load embedding model with serverless optimization"""
    print("Loading embedding model for serverless...")
    try:
        from sentence_transformers import SentenceTransformer
        # Explicitly use CPU and minimal memory
        model = SentenceTransformer(
            "sentence-transformers/all-MiniLM-L6-v2",
            device='cpu'
        )
        print("✓ Embedding model loaded (CPU mode)")
        return model
    except Exception as e:
        print(f"⚠️  Could not load embedding model: {e}")
        print("⚠️  Will update documents only (embeddings will be skipped)")
        return None


def process_location(location_str, city, state, weather_client, embedding_model, cursor):
    """Process a single location with memory optimization"""
    synced = 0
    embeddings = 0
    alerts_count = 0
    forecasts_count = 0
    
    print(f"Processing {location_str}...")
    
    # ========== ALERTS ==========
    alerts = weather_client.fetch_alerts(area=state)
    for alert in alerts[:10]:  # Limit to 10 alerts per location
        headline = alert.get("properties", {}).get("headline", "No headline")
        issued = alert.get("properties", {}).get("sent", datetime.now(timezone.utc).isoformat())
        narrative = extract_narrative_from_alert(alert)
        
        doc_id = generate_document_id(location_str, "alert", issued, headline)
        
        # Insert document with upsert
        cursor.execute("""
            INSERT INTO weather_documents (id, location, source_type, headline, issued_at, narrative_text, payload, synced_at)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
            ON CONFLICT (id) DO UPDATE SET
                narrative_text = EXCLUDED.narrative_text,
                payload = EXCLUDED.payload,
                synced_at = EXCLUDED.synced_at
        """, (
            doc_id, location_str, "alert", headline, issued,
            narrative, json.dumps(alert), datetime.now(timezone.utc)
        ))
        
        # Generate and insert embeddings (if model available)
        if embedding_model:
            chunks = chunk_text(narrative)
            for chunk_idx, chunk in enumerate(chunks):
                embedding = embedding_model.encode(chunk).tolist()
                cursor.execute("""
                    INSERT INTO weather_embeddings (document_id, chunk_index, chunk_text, embedding)
                    VALUES (%s, %s, %s, %s)
                    ON CONFLICT (document_id, chunk_index) DO UPDATE SET
                        chunk_text = EXCLUDED.chunk_text,
                        embedding = EXCLUDED.embedding
                """, (doc_id, chunk_idx, chunk, embedding))
                embeddings += 1
        
        synced += 1
        alerts_count += 1
    
    # ========== FORECASTS ==========
    # Geocode city/state to lat/lon first
    try:
        lat, lon = weather_client.geocode_city_state(city, state)
        forecast = weather_client.fetch_forecast(lat, lon)
    except Exception as e:
        print(f"  ⚠️  Geocoding failed for {city}, {state}: {e}")
        forecast = None
    if forecast:
        periods = forecast.get("properties", {}).get("periods", [])
        for period in periods[:7]:  # Next 7 periods
            name = period.get("name", "Unknown")
            start_time = period.get("startTime", datetime.now(timezone.utc).isoformat())
            narrative = extract_narrative_from_forecast(period)
            
            doc_id = generate_document_id(location_str, "forecast", start_time, name)
            
            cursor.execute("""
                INSERT INTO weather_documents (id, location, source_type, headline, issued_at, narrative_text, payload, synced_at)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
                ON CONFLICT (id) DO UPDATE SET
                    narrative_text = EXCLUDED.narrative_text,
                    payload = EXCLUDED.payload,
                    synced_at = EXCLUDED.synced_at
            """, (
                doc_id, location_str, "forecast", name, start_time,
                narrative, json.dumps(period), datetime.now(timezone.utc)
            ))
            
            # Generate and insert embeddings (if model available)
            if embedding_model:
                chunks = chunk_text(narrative)
                for chunk_idx, chunk in enumerate(chunks):
                    embedding = embedding_model.encode(chunk).tolist()
                    cursor.execute("""
                        INSERT INTO weather_embeddings (document_id, chunk_index, chunk_text, embedding)
                        VALUES (%s, %s, %s, %s)
                        ON CONFLICT (document_id, chunk_index) DO UPDATE SET
                            chunk_text = EXCLUDED.chunk_text,
                            embedding = EXCLUDED.embedding
                    """, (doc_id, chunk_idx, chunk, embedding))
                    embeddings += 1
            
            synced += 1
            forecasts_count += 1
    
    print(f"  ✓ {location_str}: {alerts_count} alerts, {forecasts_count} forecasts")
    return synced, embeddings, alerts_count, forecasts_count


def sync_weather_data():
    """Main sync function with serverless optimization"""
    print(f"\n{'='*60}")
    print(f"Weather Sync Job - {datetime.now(timezone.utc).strftime('%Y-%m-%d %H:%M:%S')} UTC")
    print(f"{'='*60}\n")
    
    # Initialize clients
    weather_client = WeatherClient()
    print("✓ Weather client initialized")
    
    # Load embedding model (may fail in serverless)
    embedding_model = load_embedding_model()
    
    synced_count = 0
    embeddings_count = 0
    by_location = {}
    
    try:
        # Use connection context manager properly
        with lakebase.get_connection() as conn:
            cursor = conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor)
            print("✓ Database connection established\n")
            
            for loc in LOCATIONS:
                city = loc["city"]
                state = loc["state"]
                location_str = f"{city}, {state}"
                
                # Process location
                synced, embeddings, alerts, forecasts = process_location(
                    location_str, city, state, weather_client, embedding_model, cursor
                )
                
                synced_count += synced
                embeddings_count += embeddings
                by_location[location_str] = {"alerts": alerts, "forecasts": forecasts}
                
                # Commit after each location
                conn.commit()
                
                # Force garbage collection
                gc.collect()
            
            cursor.close()
        
        print(f"\n✅ Sync completed successfully!")
        print(f"   • Documents synced: {synced_count}")
        print(f"   • Embeddings generated: {embeddings_count}")
        if embeddings_count == 0 and embedding_model is None:
            print(f"   ⚠️  Note: Embeddings were skipped (model unavailable in serverless)")
        print(f"\nDocument breakdown:")
        for location, counts in sorted(by_location.items()):
            print(f"   • {location}: {counts['alerts']} alerts, {counts['forecasts']} forecasts")
        
        return {
            "status": "success",
            "synced": synced_count,
            "embeddings": embeddings_count,
            "model_loaded": embedding_model is not None,
            "timestamp": datetime.now(timezone.utc).isoformat()
        }
        
    except Exception as e:
        error_msg = f"❌ Unexpected error: {str(e)}"
        print(error_msg)
        print(f"Error type: {type(e).__name__}")
        import traceback
        print(f"\nTraceback:\n{traceback.format_exc()}")
        return {"status": "error", "error": str(e)}


if __name__ == "__main__":
    result = sync_weather_data()
    print(f"\nResult: {json.dumps(result, indent=2)}")
    sys.exit(0 if result["status"] == "success" else 1)
