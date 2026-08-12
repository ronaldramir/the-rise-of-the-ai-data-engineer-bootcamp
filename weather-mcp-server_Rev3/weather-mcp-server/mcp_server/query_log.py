"""
Best-effort logging of agent weather queries/predictions into Lakebase.

This lays the groundwork for a future dashboard (not built yet) that would
show recent agent queries/predictions, the same role schema_watchlist.sql +
the watchlist tools play in the reference repo.

Logging failures must never break a tool's actual response to the agent -
every public function here swallows its own exceptions and only logs a
warning.
"""

from __future__ import annotations

import logging
from contextvars import ContextVar

from psycopg2.extras import Json

import lakebase

logger = logging.getLogger("weather-mcp-server.query_log")

# Populated by RequestContextMiddleware in weather_mcp_server.py on each
# incoming request, so get_user_identity() can attribute a query to the
# actual end user (not the service principal running the Databricks App).
_request_context: ContextVar[dict] = ContextVar("request_context", default={})


def set_request_context(headers: dict) -> None:
    """Called by the request middleware to record the current request's headers."""
    _request_context.set(headers)


def get_user_identity() -> str:
    """
    Best-effort identity for the caller of the current tool invocation.

    Priority: X-Forwarded-User header (Databricks App context) -> the
    Databricks service principal running the app -> a generic fallback
    label for local runs with no Databricks context at all.
    """
    try:
        headers = _request_context.get()
        forwarded_user = headers.get("x-forwarded-user")
        if forwarded_user:
            return forwarded_user
    except Exception:
        pass

    try:
        from databricks.sdk import WorkspaceClient

        w = WorkspaceClient()
        return w.current_user.me().user_name or "unknown-service-principal"
    except Exception:
        return "local-dev-user"


def log_query(
    tool_name: str,
    location: str | None,
    params: dict,
    status: str,
    result_summary: dict | str,
    error_message: str | None = None,
) -> None:
    """
    Insert one row into weather_queries. Never raises - a failure here is
    logged as a warning and otherwise ignored.

    Args:
        tool_name: Name of the MCP tool that was called, e.g. "get_forecast".
        location: The location argument passed to the tool, if any.
        params: The raw arguments the tool was called with.
        status: "success" or "error".
        result_summary: The (possibly trimmed) result returned to the agent.
        error_message: The exception message, if status is "error".
    """
    try:
        user_identity = get_user_identity()
        sql = """
        INSERT INTO weather_queries
            (tool_name, location, request_params, status, result_summary, user_identity, error_message)
        VALUES
            (%s, %s, %s, %s, %s, %s, %s)
        """
        lakebase.run_write(
            sql,
            (
                tool_name,
                location,
                Json(params),
                status,
                Json(result_summary) if isinstance(result_summary, dict) else Json({"message": str(result_summary)}),
                user_identity,
                error_message,
            ),
        )
    except Exception:
        logger.warning("Failed to log query to Lakebase (non-fatal)", exc_info=True)
