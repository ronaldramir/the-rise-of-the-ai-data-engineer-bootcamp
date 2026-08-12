-- ============================================================================
-- Weather Embeddings Table Setup with pgvector
-- ============================================================================
-- This table stores vector embeddings of chunked weather narrative text for
-- semantic similarity search.
--
-- Prerequisites:
-- 1. Run 01_setup_weather_documents.sql first
-- 2. pgvector extension must be enabled (should already be on Lakebase)
--
-- Run this script ONCE in your Lakebase SQL editor.
-- ============================================================================

-- Ensure pgvector extension is enabled (should already be on Lakebase)
CREATE EXTENSION IF NOT EXISTS vector;

-- Create the weather_embeddings table
CREATE TABLE IF NOT EXISTS weather_embeddings (
    id SERIAL PRIMARY KEY,
    document_id TEXT NOT NULL REFERENCES weather_documents(id) ON DELETE CASCADE,
    chunk_index INTEGER NOT NULL,
    chunk_text TEXT NOT NULL,
    embedding vector(384) NOT NULL,
    model_name TEXT NOT NULL DEFAULT 'sentence-transformers/all-MiniLM-L6-v2',
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (document_id, chunk_index)
);

-- Create index on document_id for JOIN queries
CREATE INDEX IF NOT EXISTS idx_weather_embeddings_document_id 
    ON weather_embeddings (document_id);

-- Create HNSW index for fast vector similarity search
-- This index enables efficient nearest-neighbor queries using cosine distance
-- Note: This index is created AFTER the table, and you should populate the
-- table with data before creating this index for best performance
CREATE INDEX IF NOT EXISTS idx_weather_embeddings_vector_cosine 
    ON weather_embeddings 
    USING hnsw (embedding vector_cosine_ops);

-- Alternative: IVFFlat index (uncomment if HNSW has issues)
-- CREATE INDEX IF NOT EXISTS idx_weather_embeddings_vector_ivfflat 
--     ON weather_embeddings 
--     USING ivfflat (embedding vector_cosine_ops) WITH (lists = 100);

COMMENT ON TABLE weather_embeddings IS 
    'Vector embeddings of weather document chunks for semantic similarity search';

COMMENT ON COLUMN weather_embeddings.document_id IS 
    'Foreign key to weather_documents.id';

COMMENT ON COLUMN weather_embeddings.chunk_index IS 
    'Sequential chunk number within the document (0-indexed)';

COMMENT ON COLUMN weather_embeddings.chunk_text IS 
    'Text fragment that was embedded (for display in search results)';

COMMENT ON COLUMN weather_embeddings.embedding IS 
    '384-dimensional vector from sentence-transformers/all-MiniLM-L6-v2';

COMMENT ON COLUMN weather_embeddings.model_name IS 
    'Name of the sentence-transformer model used to generate this embedding';

-- Verify the table and indexes were created successfully
SELECT 
    schemaname,
    tablename,
    indexname,
    indexdef
FROM pg_indexes
WHERE tablename = 'weather_embeddings'
ORDER BY indexname;

-- Verify the table structure
SELECT 
    table_name,
    column_name,
    data_type,
    is_nullable,
    column_default
FROM information_schema.columns
WHERE table_name = 'weather_embeddings'
ORDER BY ordinal_position;