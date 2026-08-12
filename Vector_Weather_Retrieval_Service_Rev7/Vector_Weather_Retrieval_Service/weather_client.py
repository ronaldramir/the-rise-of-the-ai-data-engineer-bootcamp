"""Client for National Weather Service API (api.weather.gov).

Provides functions to:
  - Resolve lat/lon coordinates to NWS grid points
  - Fetch active weather alerts by state/area
  - Fetch detailed forecasts for locations
  - Extract narrative text from alerts and forecasts for embedding

No API key required - NWS API is free and public.

API Documentation: https://www.weather.gov/documentation/services-web-api
"""

import logging
import time
from typing import Any, Dict, List, Optional

import requests

logger = logging.getLogger(__name__)

# NWS API base URL
NWS_API_BASE = "https://api.weather.gov"

# Nominatim (OpenStreetMap) Geocoding API (free, no API key required)
GEOCODING_API_BASE = "https://nominatim.openstreetmap.org/search"

# Required User-Agent header (NWS API requires this)
# Format: (YourApp, contact@email.com)
USER_AGENT = "WeatherPipelineApp/1.0 (Databricks)"

# Default timeout for API requests (seconds)
DEFAULT_TIMEOUT = 30

# Retry configuration
MAX_RETRIES = 3
RETRY_DELAY = 1  # seconds


class WeatherClient:
    """Client for National Weather Service API.
    
    Example:
        client = WeatherClient()
        grid = client.resolve_grid_point(47.6062, -122.3321)  # Seattle
        alerts = client.fetch_alerts(area="WA")
        forecast = client.fetch_forecast(47.6062, -122.3321)
    """
    
    def __init__(self, base_url: str = NWS_API_BASE, timeout: int = DEFAULT_TIMEOUT):
        """Initialize the weather client.
        
        Args:
            base_url: NWS API base URL (default: https://api.weather.gov)
            timeout: Request timeout in seconds (default: 30)
        """
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout
        self._session = requests.Session()
        self._session.headers.update({
            "User-Agent": USER_AGENT,
            "Accept": "application/geo+json",
        })
    
    def _get(self, path: str, params: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        """Execute a GET request with retry logic.
        
        Args:
            path: API endpoint path (e.g., "/points/47.6062,-122.3321")
            params: Optional query parameters
        
        Returns:
            JSON response as dict
        
        Raises:
            requests.HTTPError: If request fails after retries
        """
        url = f"{self.base_url}{path}"
        
        for attempt in range(MAX_RETRIES):
            try:
                response = self._session.get(url, params=params, timeout=self.timeout)
                response.raise_for_status()
                return response.json()
            
            except requests.exceptions.HTTPError as e:
                if response.status_code == 404:
                    # Don't retry on 404 - resource doesn't exist
                    logger.warning(f"Resource not found: {url}")
                    raise
                
                if attempt < MAX_RETRIES - 1:
                    logger.warning(f"Request failed (attempt {attempt + 1}/{MAX_RETRIES}): {e}")
                    time.sleep(RETRY_DELAY * (attempt + 1))  # Exponential backoff
                else:
                    logger.error(f"Request failed after {MAX_RETRIES} attempts: {e}")
                    raise
            
            except requests.exceptions.Timeout:
                if attempt < MAX_RETRIES - 1:
                    logger.warning(f"Request timeout (attempt {attempt + 1}/{MAX_RETRIES})")
                    time.sleep(RETRY_DELAY)
                else:
                    logger.error(f"Request timed out after {MAX_RETRIES} attempts")
                    raise
    
    def geocode_city_state(self, city: str, state: str) -> tuple[float, float]:
        """Convert city/state to lat/lon coordinates using Nominatim (OpenStreetMap).
        
        Args:
            city: City name (e.g., "Seattle")
            state: Two-letter state code (e.g., "WA")
        
        Returns:
            Tuple of (latitude, longitude)
        
        Raises:
            ValueError: If geocoding fails or returns no results
        
        Example:
            lat, lon = client.geocode_city_state("Seattle", "WA")
            # (47.6062, -122.3321)
        """
        logger.info(f"Geocoding: {city}, {state}")
        
        try:
            # Nominatim geocoding parameters
            # Format: "City, State, USA"
            query = f"{city}, {state}, USA"
            params = {
                "q": query,
                "format": "json",
                "limit": 1,
                "countrycodes": "us"
            }
            
            response = requests.get(
                GEOCODING_API_BASE,
                params=params,
                timeout=self.timeout,
                headers={"User-Agent": USER_AGENT}
            )
            response.raise_for_status()
            data = response.json()
            
            # Nominatim returns a list of results
            if not data or len(data) == 0:
                raise ValueError(f"No geocoding results found for {city}, {state}")
            
            # Get the first match
            result = data[0]
            lat = float(result.get("lat"))
            lon = float(result.get("lon"))
            
            logger.info(f"Geocoded {city}, {state} to ({lat:.4f}, {lon:.4f})")
            return lat, lon
        
        except Exception as e:
            logger.error(f"Geocoding failed for {city}, {state}: {e}")
            raise ValueError(f"Could not geocode {city}, {state}. Please provide exact coordinates.")
    
    def resolve_grid_point(self, lat: float, lon: float) -> Dict[str, Any]:
        """Resolve lat/lon to NWS grid point metadata.
        
        Args:
            lat: Latitude (e.g., 47.6062)
            lon: Longitude (e.g., -122.3321)
        
        Returns:
            Dict with keys:
                - city: City name (e.g., "Seattle")
                - state: State code (e.g., "WA")
                - office: NWS office code (e.g., "SEW")
                - grid_x: Grid X coordinate
                - grid_y: Grid Y coordinate
                - forecast_url: URL for detailed forecast
                - forecast_hourly_url: URL for hourly forecast
        
        Example:
            grid = client.resolve_grid_point(47.6062, -122.3321)
            # {"city": "Seattle", "state": "WA", "office": "SEW", ...}
        """
        logger.info(f"Resolving grid point for ({lat}, {lon})")
        
        try:
            data = self._get(f"/points/{lat},{lon}")
            props = data.get("properties", {})
            
            # Extract relevant fields
            grid_info = {
                "city": props.get("relativeLocation", {}).get("properties", {}).get("city", "Unknown"),
                "state": props.get("relativeLocation", {}).get("properties", {}).get("state", ""),
                "office": props.get("cwa", ""),  # County Warning Area (office code)
                "grid_x": props.get("gridX", 0),
                "grid_y": props.get("gridY", 0),
                "forecast_url": props.get("forecast", ""),
                "forecast_hourly_url": props.get("forecastHourly", ""),
            }
            
            logger.info(f"Resolved to: {grid_info['city']}, {grid_info['state']}")
            return grid_info
        
        except Exception as e:
            logger.error(f"Failed to resolve grid point for ({lat}, {lon}): {e}")
            raise
    
    def fetch_alerts(self, area: Optional[str] = None, limit: int = 100) -> List[Dict[str, Any]]:
        """Fetch active weather alerts.
        
        Args:
            area: Optional state code (e.g., "WA", "TX") or zone (e.g., "WAZ558")
            limit: Maximum number of alerts to return (default: 100)
        
        Returns:
            List of alert feature dicts. Each has:
                - id: Alert ID
                - properties: Alert metadata (event, headline, description, instruction, etc.)
        
        Example:
            alerts = client.fetch_alerts(area="WA")
            for alert in alerts:
                print(alert["properties"]["headline"])
        """
        logger.info(f"Fetching alerts for area: {area or 'all'}")
        
        try:
            params = {}
            if area:
                params["area"] = area
            
            data = self._get("/alerts/active", params=params)
            features = data.get("features", [])
            
            # Limit results
            alerts = features[:limit] if limit else features
            
            logger.info(f"Fetched {len(alerts)} alerts")
            return alerts
        
        except Exception as e:
            logger.error(f"Failed to fetch alerts for area {area}: {e}")
            raise
    
    def fetch_forecast(self, lat: float, lon: float) -> Dict[str, Any]:
        """Fetch detailed forecast for a location.
        
        Args:
            lat: Latitude
            lon: Longitude
        
        Returns:
            Forecast data dict with properties.periods list. Each period has:
                - name: Period name (e.g., "Tonight", "Friday")
                - temperature: Temperature value
                - temperatureUnit: "F" or "C"
                - windSpeed: Wind speed string
                - windDirection: Wind direction
                - shortForecast: Brief forecast
                - detailedForecast: Full narrative forecast text
        
        Example:
            forecast = client.fetch_forecast(47.6062, -122.3321)
            for period in forecast["properties"]["periods"]:
                print(period["name"], period["detailedForecast"])
        """
        logger.info(f"Fetching forecast for ({lat}, {lon})")
        
        try:
            # First, resolve to grid point
            grid = self.resolve_grid_point(lat, lon)
            forecast_url = grid.get("forecast_url")
            
            if not forecast_url:
                raise ValueError(f"No forecast URL for ({lat}, {lon})")
            
            # Fetch forecast from the resolved URL
            # Extract path from full URL (remove base)
            forecast_path = forecast_url.replace(self.base_url, "")
            data = self._get(forecast_path)
            
            logger.info(f"Fetched forecast with {len(data.get('properties', {}).get('periods', []))} periods")
            return data
        
        except Exception as e:
            logger.error(f"Failed to fetch forecast for ({lat}, {lon}): {e}")
            raise
    
    def fetch_hourly_forecast(self, lat: float, lon: float) -> Dict[str, Any]:
        """Fetch hourly forecast for a location.
        
        Args:
            lat: Latitude
            lon: Longitude
        
        Returns:
            Hourly forecast data with properties.periods list (one per hour)
        
        Example:
            hourly = client.fetch_hourly_forecast(47.6062, -122.3321)
            for period in hourly["properties"]["periods"][:24]:  # Next 24 hours
                print(period["startTime"], period["shortForecast"])
        """
        logger.info(f"Fetching hourly forecast for ({lat}, {lon})")
        
        try:
            grid = self.resolve_grid_point(lat, lon)
            hourly_url = grid.get("forecast_hourly_url")
            
            if not hourly_url:
                raise ValueError(f"No hourly forecast URL for ({lat}, {lon})")
            
            hourly_path = hourly_url.replace(self.base_url, "")
            data = self._get(hourly_path)
            
            logger.info(f"Fetched hourly forecast with {len(data.get('properties', {}).get('periods', []))} periods")
            return data
        
        except Exception as e:
            logger.error(f"Failed to fetch hourly forecast for ({lat}, {lon}): {e}")
            raise


# Standalone helper functions for extracting narrative text

def extract_narrative_from_alert(alert: Dict[str, Any]) -> str:
    """Extract narrative text from an alert for embedding.
    
    Combines headline, description, and instruction fields into one text block.
    
    Args:
        alert: Alert feature dict from fetch_alerts()
    
    Returns:
        Combined narrative text string
    
    Example:
        alert = client.fetch_alerts(area="WA")[0]
        narrative = extract_narrative_from_alert(alert)
    """
    props = alert.get("properties", {})
    
    parts = []
    
    # Add headline if present
    headline = (props.get("headline") or "").strip()
    if headline:
        parts.append(f"HEADLINE: {headline}")
    
    # Add event type
    event = (props.get("event") or "").strip()
    if event:
        parts.append(f"EVENT: {event}")
    
    # Add description (main alert text)
    description = (props.get("description") or "").strip()
    if description:
        parts.append(description)
    
    # Add instruction (what to do)
    instruction = (props.get("instruction") or "").strip()
    if instruction:
        parts.append(f"INSTRUCTIONS: {instruction}")
    
    # Join all parts with double newline
    narrative = "\n\n".join(parts)
    
    if not narrative:
        logger.warning(f"Alert {props.get('id', 'unknown')} has no narrative text")
        return ""
    
    return narrative


def extract_narrative_from_forecast(forecast: Dict[str, Any]) -> str:
    """Extract narrative text from a forecast for embedding.
    
    Combines all period detailedForecast fields into one text block.
    
    Args:
        forecast: Forecast data dict from fetch_forecast()
    
    Returns:
        Combined narrative text from all periods
    
    Example:
        forecast = client.fetch_forecast(47.6062, -122.3321)
        narrative = extract_narrative_from_forecast(forecast)
    """
    props = forecast.get("properties", {})
    periods = props.get("periods", [])
    
    if not periods:
        logger.warning("Forecast has no periods")
        return ""
    
    parts = []
    
    for period in periods:
        name = period.get("name", "")
        detailed = period.get("detailedForecast", "").strip()
        
        if detailed:
            # Format: "Tonight: Clear, with a low around 45..."
            parts.append(f"{name}: {detailed}")
    
    narrative = "\n\n".join(parts)
    
    if not narrative:
        logger.warning("Forecast has no detailed text")
        return ""
    
    return narrative


# Convenience functions that don't require a client instance

def resolve_grid_point(lat: float, lon: float) -> Dict[str, Any]:
    """Convenience function to resolve grid point without creating a client."""
    client = WeatherClient()
    return client.resolve_grid_point(lat, lon)


def fetch_alerts(area: Optional[str] = None, limit: int = 100) -> List[Dict[str, Any]]:
    """Convenience function to fetch alerts without creating a client."""
    client = WeatherClient()
    return client.fetch_alerts(area=area, limit=limit)


def fetch_forecast(lat: float, lon: float) -> Dict[str, Any]:
    """Convenience function to fetch forecast without creating a client."""
    client = WeatherClient()
    return client.fetch_forecast(lat, lon)


def fetch_hourly_forecast(lat: float, lon: float) -> Dict[str, Any]:
    """Convenience function to fetch hourly forecast without creating a client."""
    client = WeatherClient()
    return client.fetch_hourly_forecast(lat, lon)
