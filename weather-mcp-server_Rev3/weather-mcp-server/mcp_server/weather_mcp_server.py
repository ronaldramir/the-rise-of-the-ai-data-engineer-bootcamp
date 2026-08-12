"""
Weather-forecast MCP server.

Exposes weather tools over MCP (Model Context Protocol) so a Databricks
Agent Bricks agent (or any MCP client) can call them like any other tool:
    - get_current_weather(location)
    - get_forecast(location, days)
    - get_travel_recommendation(location, date)

These tools are backed by Open-Meteo (see weather_broker.py), a free,
keyless weather API - no Databricks secret is needed for weather data
itself. Every call is best-effort logged to a Lakebase Postgres table
(weather_queries, see schema.sql and query_log.py) so a future dashboard
can show recent agent queries/predictions; a logging failure never
prevents a tool from returning its actual answer.

Deploy this as its own Databricks App (app.yaml + this FastMCP entrypoint),
separate from any dashboard app, so an Agent Bricks agent (or any MCP
client) can register its URL as an external MCP server.

Run locally:
    python weather_mcp_server.py
"""

from __future__ import annotations

import logging
import os

from fastmcp import FastMCP
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request

import query_log
import weather_broker

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("weather-mcp-server")

mcp = FastMCP("weather-forecast")


class RequestContextMiddleware(BaseHTTPMiddleware):
    """Middleware to capture HTTP headers containing end-user identity."""

    async def dispatch(self, request: Request, call_next):
        headers = {
            "x-forwarded-user": request.headers.get("x-forwarded-user"),
            "x-forwarded-email": request.headers.get("x-forwarded-email"),
        }
        query_log.set_request_context(headers)
        response = await call_next(request)
        return response


def _log(tool_name: str, location: str | None, params: dict, status: str, result_summary, error_message: str | None = None) -> None:
    """Best-effort logging wrapper - never lets a logging failure escape into the tool response."""
    try:
        query_log.log_query(
            tool_name=tool_name,
            location=location,
            params=params,
            status=status,
            result_summary=result_summary,
            error_message=error_message,
        )
    except Exception:
        logger.warning(f"Failed to log {tool_name} call (non-fatal)", exc_info=True)


@mcp.tool
def get_current_weather(location: str) -> dict:
    """
    Get current weather conditions for a location.

    Args:
        location: City name, optionally with state/country, e.g. "Chicago, IL"
            or "Austin, TX". Resolved via geocoding.

    Returns:
        A dict with temperature_f, feels_like_f, conditions, humidity_percent,
        wind_speed_mph, resolved_location, and as_of (ISO timestamp). On
        failure (unresolvable location or API error), returns
        {"status": "error", "message": ...} instead of raising.
    """
    params = {"location": location}
    try:
        result = weather_broker.get_current_conditions(location)
        result["status"] = "success"
        _log("get_current_weather", location, params, "success", result)
        return result
    except Exception as e:
        logger.exception(f"get_current_weather failed for {location!r}")
        error_result = {"status": "error", "message": f"Could not get weather for {location}: {e}"}
        _log("get_current_weather", location, params, "error", error_result, error_message=str(e))
        return error_result


@mcp.tool
def get_forecast(location: str, days: int = 5) -> dict:
    """
    Get a multi-day weather forecast for a location.

    Args:
        location: City name, optionally with state/country.
        days: Number of days to forecast, 1-16 (default 5).

    Returns:
        A dict with resolved_location and a `days` list, each entry holding
        date, temp_high_f, temp_low_f, precipitation_probability_percent,
        wind_speed_mph, and conditions. On failure, returns
        {"status": "error", "message": ...}.
    """
    params = {"location": location, "days": days}
    try:
        result = weather_broker.get_forecast(location, days)
        result["status"] = "success"
        logged_summary = {
            "resolved_location": result.get("resolved_location"),
            "days_count": len(result.get("days", [])),
            "first_date": result["days"][0]["date"] if result.get("days") else None,
            "last_date": result["days"][-1]["date"] if result.get("days") else None,
        }
        _log("get_forecast", location, params, "success", logged_summary)
        return result
    except Exception as e:
        logger.exception(f"get_forecast failed for {location!r}")
        error_result = {"status": "error", "message": f"Could not get forecast for {location}: {e}"}
        _log("get_forecast", location, params, "error", error_result, error_message=str(e))
        return error_result


@mcp.tool
def get_travel_recommendation(location: str, date: str) -> dict:
    """
    Give an umbrella/jacket recommendation for a location on a specific
    date, derived from the forecast (not a raw passthrough) - applies
    threshold rules (e.g. bring an umbrella if precipitation chance >= 40%)
    and explains which ones fired.

    Args:
        location: City name, optionally with state/country.
        date: ISO date "YYYY-MM-DD", must be today or within the next 16
            days. Convert relative phrases ("tomorrow", "this weekend") to
            an explicit ISO date before calling - call this tool once per
            day for a multi-day range like "this weekend".

    Returns:
        A dict with umbrella_recommended, jacket_recommended, advisories
        (list[str]), recommendation (human-readable sentence), reasoning
        (list[str] explaining which thresholds triggered), and the raw
        forecast_summary used. On failure (bad location, date out of range,
        or API error), returns {"status": "error", "message": ...}.
    """
    params = {"location": location, "date": date}
    try:
        result = weather_broker.get_recommendation(location, date)
        result["status"] = "success"
        _log("get_travel_recommendation", location, params, "success", result)
        return result
    except Exception as e:
        logger.exception(f"get_travel_recommendation failed for {location!r} on {date!r}")
        error_result = {"status": "error", "message": f"Could not get a recommendation for {location} on {date}: {e}"}
        _log("get_travel_recommendation", location, params, "error", error_result, error_message=str(e))
        return error_result


if __name__ == "__main__":
    # Add middleware to capture request headers for end-user identity.
    # This must be done before mcp.run() is called.
    if hasattr(mcp, "app") and mcp.app is not None:
        mcp.app.add_middleware(RequestContextMiddleware)

    # Databricks Apps route external HTTP traffic to this port via app.yaml;
    # streamable-http is the transport Databricks' MCP client/gateway expects.
    port = int(os.getenv("DATABRICKS_APP_PORT", os.getenv("PORT", 8000)))
    mcp.run(transport="http", host="0.0.0.0", port=port)
