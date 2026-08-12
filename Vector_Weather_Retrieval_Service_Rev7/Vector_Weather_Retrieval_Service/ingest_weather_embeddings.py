"""Weather Embeddings Ingestion Script.

Reads weather documents from weather_documents table, chunks the narrative text,
generates embeddings using sentence-transformers/all-MiniLM-L6-v2, and writes
to weather_embeddings table.

Chunking parameters:
  - CHUNK_SIZE: 800 characters
  - CHUNK_OVERLAP: 100 characters
  - Model: sentence-transformers/all-MiniLM-L6-v2 (384 dimensions)

Usage:
    python ingest_weather_embeddings.py [--batch-size 100] [--limit 1000]
"""

import argparse
import logging
import sys
from datetime import datetime, timezone
from typing import List, Tuple

import psycopg2.extras
from sentence_transformers import SentenceTransformer

import lakebase

# Configure logging
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger(__name__)

# Chunking parameters (from spec)
CHUNK_SIZE = 800
CHUNK_OVERLAP = 100

# Embedding model
MODEL_NAME = "sentence-transformers/all-MiniLM-L6-v2"
EMBEDDING_DIM = 384


def chunk_text(text: str, chunk_size: int = CHUNK_SIZE, overlap: int = CHUNK_OVERLAP) -> List[str]:
    """Split text into overlapping chunks.
    
    Args:
        text: Text to chunk.
        chunk_size: Maximum characters per chunk.
        overlap: Number of overlapping characters between chunks.
    
    Returns:
        List of text chunks.
    
    Example:
        chunks = chunk_text("A" * 2000, chunk_size=800, overlap=100)
        # Returns 3 chunks: [0:800], [700:1500], [1400:2000]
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


def get_documents_without_embeddings(conn, limit: int = None) -> List[dict]:
    """Fetch documents that don't have embeddings yet.
    
    Args:
        conn: Active psycopg2 connection.
        limit: Optional limit on number of documents to fetch.
    
    Returns:
        List of document dicts with keys: id, location, source_type, headline, narrative_text.
    """
    query = """
        SELECT d.id, d.location, d.source_type, d.headline, d.narrative_text
        FROM weather_documents d
        LEFT JOIN weather_embeddings e ON e.document_id = d.id
        WHERE e.document_id IS NULL
        ORDER BY d.synced_at DESC
    """
    
    if limit:
        query += f" LIMIT {limit}"
    
    logger.info(f"Fetching documents without embeddings (limit: {limit or 'none'})")
    results = lakebase.run_query(conn, query)
    logger.info(f"Found {len(results)} documents to process")
    
    return results


def generate_embeddings_batch(
    model: SentenceTransformer,
    documents: List[dict],
) -> List[Tuple]:
    """Generate embeddings for a batch of documents.
    
    Args:
        model: SentenceTransformer model instance.
        documents: List of document dicts from get_documents_without_embeddings().
    
    Returns:
        List of tuples ready for INSERT:
            (document_id, chunk_index, chunk_text, embedding_list, model_name, created_at)
    """
    rows = []
    
    for doc in documents:
        doc_id = doc["id"]
        narrative = doc["narrative_text"]
        
        if not narrative or not narrative.strip():
            logger.warning(f"Skipping document {doc_id}: empty narrative_text")
            continue
        
        # Chunk the narrative
        chunks = chunk_text(narrative, CHUNK_SIZE, CHUNK_OVERLAP)
        logger.debug(f"Document {doc_id}: split into {len(chunks)} chunks")
        
        # Generate embeddings for all chunks
        embeddings = model.encode(chunks, show_progress_bar=False)
        
        # Prepare rows for batch insert
        created_at = datetime.now(timezone.utc)
        for idx, (chunk, embedding) in enumerate(zip(chunks, embeddings)):
            rows.append((
                doc_id,
                idx,
                chunk,
                embedding.tolist(),  # Convert numpy array to list
                MODEL_NAME,
                created_at,
            ))
    
    return rows


def write_embeddings_batch(conn, rows: List[Tuple]) -> int:
    """Write embeddings to weather_embeddings table using batch insert.
    
    Args:
        conn: Active psycopg2 connection.
        rows: List of tuples from generate_embeddings_batch().
    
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


def process_documents(
    batch_size: int = 100,
    limit: int = None,
) -> dict:
    """Main processing function.
    
    Args:
        batch_size: Number of documents to process per batch.
        limit: Optional limit on total documents to process.
    
    Returns:
        Dict with processing stats:
            {
                "documents_processed": 50,
                "embeddings_created": 127,
                "elapsed_seconds": 45.2
            }
    """
    start_time = datetime.now()
    
    # Load model
    logger.info(f"Loading embedding model: {MODEL_NAME}")
    model = SentenceTransformer(MODEL_NAME)
    logger.info(f"Model loaded (dimension: {EMBEDDING_DIM})")
    
    # Fetch documents
    with lakebase.get_connection() as conn:
        documents = get_documents_without_embeddings(conn, limit=limit)
    
    if not documents:
        logger.info("No documents to process")
        return {
            "documents_processed": 0,
            "embeddings_created": 0,
            "elapsed_seconds": 0,
        }
    
    # Process in batches
    total_embeddings = 0
    
    for i in range(0, len(documents), batch_size):
        batch = documents[i:i + batch_size]
        logger.info(f"Processing batch {i // batch_size + 1} ({len(batch)} documents)")
        
        # Generate embeddings
        rows = generate_embeddings_batch(model, batch)
        
        # Write to database
        with lakebase.get_connection() as conn:
            count = write_embeddings_batch(conn, rows)
            total_embeddings += count
    
    elapsed = (datetime.now() - start_time).total_seconds()
    
    stats = {
        "documents_processed": len(documents),
        "embeddings_created": total_embeddings,
        "elapsed_seconds": round(elapsed, 2),
    }
    
    logger.info(f"Processing complete: {stats}")
    return stats


def main():
    """CLI entry point."""
    parser = argparse.ArgumentParser(
        description="Ingest weather document embeddings into Lakebase."
    )
    parser.add_argument(
        "--batch-size",
        type=int,
        default=100,
        help="Number of documents to process per batch (default: 100)",
    )
    parser.add_argument(
        "--limit",
        type=int,
        default=None,
        help="Maximum number of documents to process (default: all)",
    )
    
    args = parser.parse_args()
    
    try:
        logger.info("="*70)
        logger.info("Weather Embeddings Ingestion")
        logger.info("="*70)
        logger.info(f"Chunk size: {CHUNK_SIZE}")
        logger.info(f"Chunk overlap: {CHUNK_OVERLAP}")
        logger.info(f"Model: {MODEL_NAME}")
        logger.info(f"Batch size: {args.batch_size}")
        logger.info(f"Limit: {args.limit or 'none'}")
        logger.info("="*70)
        
        stats = process_documents(
            batch_size=args.batch_size,
            limit=args.limit,
        )
        
        logger.info("="*70)
        logger.info("SUCCESS")
        logger.info("="*70)
        logger.info(f"Documents processed: {stats['documents_processed']}")
        logger.info(f"Embeddings created: {stats['embeddings_created']}")
        logger.info(f"Elapsed time: {stats['elapsed_seconds']}s")
        logger.info("="*70)
        
        return 0
    
    except Exception as e:
        logger.error("="*70)
        logger.error("FAILED")
        logger.error("="*70)
        logger.error(f"Error: {e}", exc_info=True)
        return 1


if __name__ == "__main__":
    sys.exit(main())
