"""
Local text-embedding helper, for semantic retrieval over destination
descriptions, activity descriptions, and trip notes (pgvector columns in
schema.sql).

Same lazy-loading pattern as get_embedding_model()/_embedding_model in the
Day 3 reference repo's mcp_server/alpaca_mcp_server.py (vector_search
tool): the model is loaded once, on first use, not at import time, since
loading it is a relatively expensive operation.

The resulting vector is interpolated into raw SQL as a `%s::vector` cast
(see planner usage in trip_mcp_server.py / seed_data.py) - no separate
`pgvector` pip package is needed, same as the reference repo.
"""

from __future__ import annotations

import logging
import os

logger = logging.getLogger("trip-mcp-server.embeddings")

EMBEDDING_MODEL = os.environ.get("EMBEDDING_MODEL", "sentence-transformers/all-MiniLM-L6-v2")
EMBEDDING_DIMENSIONS = 384  # matches all-MiniLM-L6-v2; must match schema.sql's vector(384) columns

_embedding_model = None


def get_embedding_model():
    """Lazy-load the sentence-transformers model (expensive, only on first use)."""
    global _embedding_model
    if _embedding_model is None:
        from sentence_transformers import SentenceTransformer

        logger.info(f"Loading embedding model: {EMBEDDING_MODEL}")
        _embedding_model = SentenceTransformer(EMBEDDING_MODEL)
    return _embedding_model


def embed_text(text: str) -> list[float]:
    """
    Embed a piece of free text (destination description, activity
    description, trip notes, user interests, search query).

    Args:
        text: The text to embed. Empty/whitespace-only text raises.

    Returns:
        A list of EMBEDDING_DIMENSIONS floats.

    Raises:
        ValueError: if text is empty.
    """
    if not text or not text.strip():
        raise ValueError("Cannot embed empty text.")
    model = get_embedding_model()
    return model.encode(text.strip()).tolist()
