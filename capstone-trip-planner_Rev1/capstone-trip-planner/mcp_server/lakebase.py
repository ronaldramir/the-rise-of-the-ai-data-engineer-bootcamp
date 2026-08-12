"""
Lakebase (Databricks-managed Postgres) connection helper.

Same pattern as weather-mcp-server/mcp_server/lakebase.py and the Day 3
reference repo: connects using a single secret holding a standard Postgres
connection URL (e.g. postgresql://role:password@host:5432/databricks_postgres
?sslmode=require) pointing at a native Postgres role with a static,
non-expiring password.
"""

from __future__ import annotations

import base64
import os
from contextlib import contextmanager

import psycopg2
from dotenv import load_dotenv
from psycopg2.extras import RealDictCursor
from sqlalchemy import create_engine

load_dotenv()  # no-op if there's no .env file (e.g. deployed as a Databricks App)

_SCOPE = os.environ.get("LAKEBASE_SECRET_SCOPE", "database")
_KEY = os.environ.get("LAKEBASE_SECRET_KEY", "lakebase-url-capstone")


def _lakebase_url() -> str:
    """
    Return the Lakebase connection URL.

    If LAKEBASE_URL is set (local development - see .env.example), use it
    directly and skip Databricks auth entirely. Otherwise fetch it from the
    Databricks secret scope (requires a Databricks auth context - a
    workspace notebook, or a local Databricks CLI profile/env vars).
    """
    env_url = os.environ.get("LAKEBASE_URL")
    if env_url:
        return env_url

    from databricks.sdk import WorkspaceClient

    secret = WorkspaceClient().secrets.get_secret(scope=_SCOPE, key=_KEY)
    return base64.b64decode(secret.value).decode("utf-8")


@contextmanager
def get_connection():
    """Yield a raw psycopg2 connection with a RealDictCursor factory."""
    conn = psycopg2.connect(_lakebase_url(), cursor_factory=RealDictCursor)
    try:
        yield conn
    finally:
        conn.close()


def get_engine():
    """Return a SQLAlchemy engine for Lakebase."""
    return create_engine(_lakebase_url())


def run_query(sql: str, params: tuple | dict | None = None) -> list[dict]:
    """Run a read query against Lakebase and return rows as list[dict]."""
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(sql, params)
            return cur.fetchall()


def run_write(sql: str, params: tuple | dict | None = None) -> int:
    """Run an INSERT/UPDATE/DELETE against Lakebase, return affected row count."""
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(sql, params)
            conn.commit()
            return cur.rowcount


def run_write_returning(sql: str, params: tuple | dict | None = None) -> list[dict]:
    """Run an INSERT/UPDATE with a RETURNING clause, commit, and return the rows."""
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(sql, params)
            rows = cur.fetchall()
            conn.commit()
            return rows
