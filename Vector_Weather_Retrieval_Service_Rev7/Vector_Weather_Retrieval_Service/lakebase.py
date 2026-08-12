"""Lakebase (Postgres) connection helper for Weather Pipeline.

Provides connection management and query execution utilities for the
weather project's Lakebase Postgres instance.

Connection URL is stored in Databricks Secrets:
  - Scope: weather-database
  - Key: lakebase-url
  - Format: postgresql://weather_app:PASSWORD@HOST:5432/databricks_postgres?sslmode=require

Usage:
    from lakebase import get_connection, run_query, run_write
    
    # Query data
    with get_connection() as conn:
        results = run_query(conn, "SELECT * FROM weather_documents LIMIT 10")
    
    # Write data
    with get_connection() as conn:
        run_write(
            conn,
            "INSERT INTO weather_documents (id, location, source_type, ...) VALUES (%s, %s, %s, ...)",
            [("id1", "Seattle, WA", "alert", ...)]
        )
"""

import base64
import logging
import os
from contextlib import contextmanager
from typing import Any, Dict, List, Optional, Tuple

import psycopg2
import psycopg2.extras
from databricks.sdk import WorkspaceClient

logger = logging.getLogger(__name__)

# Secret configuration from environment variables (set in app.yaml)
SECRET_SCOPE = os.environ.get("LAKEBASE_SECRET_SCOPE", "weather-database")
SECRET_KEY = os.environ.get("LAKEBASE_SECRET_KEY", "lakebase-url")


def _get_lakebase_url() -> str:
    """Retrieve and decode the Lakebase connection URL from Databricks Secrets.
    
    Returns:
        The decoded PostgreSQL connection URL.
    
    Raises:
        ValueError: If the secret cannot be retrieved or decoded.
    """
    try:
        w = WorkspaceClient()
        secret = w.secrets.get_secret(scope=SECRET_SCOPE, key=SECRET_KEY)
        
        # First decode (SDK stores in base64)
        first_decode = base64.b64decode(secret.value).decode("utf-8")
        
        # Check if double-encoded (our setup script also encoded it)
        if not first_decode.startswith("postgresql://"):
            # Double-encoded, decode again
            decoded = base64.b64decode(first_decode).decode("utf-8")
            logger.debug("Fixed double-encoded secret")
        else:
            decoded = first_decode
        
        if not decoded.startswith("postgresql://"):
            raise ValueError("Invalid connection URL format")
        
        return decoded
    
    except Exception as e:
        logger.error(f"Failed to retrieve Lakebase URL: {e}")
        raise ValueError(f"Cannot access secret {SECRET_SCOPE}/{SECRET_KEY}: {e}") from e


@contextmanager
def get_connection():
    """Context manager for Lakebase Postgres connections.
    
    Yields:
        psycopg2.connection: Active database connection.
    
    Example:
        with get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute("SELECT * FROM weather_documents")
            results = cursor.fetchall()
    """
    connection_url = _get_lakebase_url()
    conn = None
    
    try:
        logger.debug("Opening Lakebase connection")
        conn = psycopg2.connect(connection_url)
        yield conn
    
    except psycopg2.Error as e:
        logger.error(f"Database error: {e}")
        if conn:
            conn.rollback()
        raise
    
    finally:
        if conn:
            conn.close()
            logger.debug("Closed Lakebase connection")


def run_query(
    conn: psycopg2.extensions.connection,
    query: str,
    params: Optional[Tuple] = None,
    fetch_one: bool = False,
) -> List[Dict[str, Any]]:
    """Execute a SELECT query and return results as dictionaries.
    
    Args:
        conn: Active psycopg2 connection.
        query: SQL SELECT statement.
        params: Optional query parameters (tuple).
        fetch_one: If True, return only the first row (or None).
    
    Returns:
        List of dictionaries (column_name -> value), or single dict if fetch_one=True.
    
    Example:
        results = run_query(conn, "SELECT * FROM weather_documents WHERE location = %s", ("Seattle, WA",))
    """
    with conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cursor:
        cursor.execute(query, params or ())
        
        if fetch_one:
            result = cursor.fetchone()
            return dict(result) if result else None
        else:
            return [dict(row) for row in cursor.fetchall()]


def run_write(
    conn: psycopg2.extensions.connection,
    query: str,
    params: Optional[List[Tuple]] = None,
    batch: bool = False,
) -> int:
    """Execute an INSERT/UPDATE/DELETE query.
    
    Args:
        conn: Active psycopg2 connection.
        query: SQL write statement (INSERT, UPDATE, DELETE).
        params: List of tuples for batch writes, or single tuple.
        batch: If True, use execute_values for bulk inserts (faster).
    
    Returns:
        Number of rows affected.
    
    Example:
        # Single insert
        run_write(conn, "INSERT INTO weather_documents (...) VALUES (%s, %s)", [("id1", "Seattle")])
        
        # Batch insert (faster)
        rows = [("id1", "Seattle"), ("id2", "Portland"), ...]
        run_write(conn, "INSERT INTO weather_documents (...) VALUES %s", rows, batch=True)
    """
    with conn.cursor() as cursor:
        if batch and params:
            # Use execute_values for bulk inserts (much faster)
            psycopg2.extras.execute_values(cursor, query, params)
            rowcount = cursor.rowcount
        else:
            # Single statement or executemany
            if params and isinstance(params, list) and len(params) > 1:
                cursor.executemany(query, params)
            else:
                cursor.execute(query, params[0] if params else None)
            rowcount = cursor.rowcount
        
        conn.commit()
        return rowcount


def ensure_table(conn: psycopg2.extensions.connection, table_name: str, create_ddl: str) -> None:
    """Ensure a table exists; create it if missing.
    
    Args:
        conn: Active psycopg2 connection.
        table_name: Name of the table to check.
        create_ddl: Full CREATE TABLE statement (should include IF NOT EXISTS).
    
    Example:
        ensure_table(
            conn,
            "weather_documents",
            '''CREATE TABLE IF NOT EXISTS weather_documents (
                id TEXT PRIMARY KEY,
                location TEXT NOT NULL,
                ...
            )'''
        )
    """
    with conn.cursor() as cursor:
        # Check if table exists
        cursor.execute(
            "SELECT EXISTS (SELECT 1 FROM information_schema.tables WHERE table_name = %s)",
            (table_name,)
        )
        exists = cursor.fetchone()[0]
        
        if not exists:
            logger.info(f"Creating table: {table_name}")
            cursor.execute(create_ddl)
            conn.commit()
            logger.info(f"Table {table_name} created successfully")
        else:
            logger.debug(f"Table {table_name} already exists")
