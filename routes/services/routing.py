"""
RoutingService — wraps the free OpenRouteService API for directions
and geocoding, with retry logic and caching.
"""

import os
import time
import logging
from typing import Any, Dict, Optional, Tuple

import requests
from dotenv import load_dotenv

load_dotenv()

logger = logging.getLogger(__name__)

# ─────────────────────────────────────────────────────────────────────
# Constants
# ─────────────────────────────────────────────────────────────────────
_ORS_DIRECTIONS_URL = (
    "https://api.openrouteservice.org/v2/directions/driving-car/geojson"
)
_ORS_GEOCODE_URL = "https://api.openrouteservice.org/geocode/search"

_MAX_RETRIES = 3
_RETRY_BACKOFF_SECONDS = 1.0

# Conversion factor: metres → miles
_METERS_TO_MILES = 0.000621371


class LocationNotFoundError(ValueError):
    """Raised when geocoding returns no results."""
    pass


class RouteNotFoundError(ValueError):
    """Raised when ORS cannot find a driving route."""
    pass


class OutsideUSAError(ValueError):
    """Raised when coordinates are outside the USA bounding box."""
    pass


class RoutingService:
    """
    Provides route calculation and geocoding via the free-tier
    OpenRouteService API.

    Attributes
    ----------
    api_key : str
        ORS API key read from the ``ORS_API_KEY`` environment variable.
    """

    def __init__(self, api_key: Optional[str] = None) -> None:
        self.api_key: str = api_key or os.getenv("ORS_API_KEY", "")
        if not self.api_key:
            logger.warning(
                "ORS_API_KEY is not set. Routing and geocoding calls will fail."
            )
        # Simple in-memory cache: address → (lat, lon)
        self._geocode_cache: Dict[str, Tuple[float, float]] = {}

    # ── helpers ──────────────────────────────────────────────────────

    @staticmethod
    def _retry_request(
        method: str,
        url: str,
        *,
        headers: Optional[Dict[str, str]] = None,
        params: Optional[Dict[str, Any]] = None,
        json_body: Optional[Dict[str, Any]] = None,
    ) -> requests.Response:
        """
        Execute an HTTP request with up to *_MAX_RETRIES* retries
        and exponential-ish backoff.
        """
        last_exc: Optional[Exception] = None
        for attempt in range(1, _MAX_RETRIES + 1):
            try:
                resp = requests.request(
                    method,
                    url,
                    headers=headers,
                    params=params,
                    json=json_body,
                    timeout=30,
                )
                resp.raise_for_status()
                return resp
            except requests.RequestException as exc:
                last_exc = exc
                logger.warning(
                    "ORS request failed (attempt %d/%d): %s",
                    attempt,
                    _MAX_RETRIES,
                    exc,
                )
                if attempt < _MAX_RETRIES:
                    time.sleep(_RETRY_BACKOFF_SECONDS * attempt)

        raise ConnectionError(
            f"ORS request to {url} failed after {_MAX_RETRIES} retries: {last_exc}"
        )

    # ── public API ───────────────────────────────────────────────────

    def get_route(
        self,
        start_coords: Tuple[float, float],
        end_coords: Tuple[float, float],
    ) -> Dict[str, Any]:
        """
        Fetch a driving route between two points.

        Parameters
        ----------
        start_coords : tuple (lat, lon) of the origin.
        end_coords   : tuple (lat, lon) of the destination.

        Returns
        -------
        dict  {"distance_miles", "duration_seconds", "geometry", "bbox"}
        """
        # ORS expects [lon, lat] ordering
        coordinates = [
            [start_coords[1], start_coords[0]],
            [end_coords[1], end_coords[0]],
        ]

        headers = {
            "Authorization": self.api_key,
            "Content-Type": "application/json; charset=utf-8",
        }

        resp = self._retry_request(
            "POST",
            _ORS_DIRECTIONS_URL,
            headers=headers,
            json_body={"coordinates": coordinates},
        )
        data = resp.json()

        try:
            feature = data["features"][0]
            props = feature["properties"]
            summary = props["summary"]
            geometry = feature["geometry"]

            distance_miles = summary["distance"] * _METERS_TO_MILES
            duration_seconds = summary["duration"]
            bbox = data.get("bbox", feature.get("bbox", []))

            return {
                "distance_miles": round(distance_miles, 2),
                "duration_seconds": round(duration_seconds, 1),
                "geometry": geometry,
                "bbox": bbox,
            }
        except (KeyError, IndexError) as exc:
            raise RouteNotFoundError(
                f"Unexpected ORS directions response structure or route not found: {exc}"
            ) from exc

    def geocode_address(self, address: str) -> Tuple[float, float]:
        """
        Geocode a US address string to (lat, lon).

        Results are cached in-memory so repeated lookups are free.

        Raises
        ------
        LocationNotFoundError  – address returned no ORS results.
        OutsideUSAError        – result coordinates fall outside the US bounding box.
        """
        # Check cache first
        cache_key = address.strip().lower()
        if cache_key in self._geocode_cache:
            logger.debug("Geocode cache hit for '%s'", address)
            return self._geocode_cache[cache_key]

        params = {
            "api_key": self.api_key,
            "text": address,
            "boundary.country": "US",
            "size": 1,
        }

        resp = self._retry_request(
            "GET",
            _ORS_GEOCODE_URL,
            params=params,
        )
        data = resp.json()

        features = data.get("features", [])
        if not features:
            raise LocationNotFoundError(
                f"Could not geocode address: '{address}'. "
                "No results returned from ORS."
            )

        feature = features[0]
        coords = feature["geometry"]["coordinates"]  # [lon, lat]
        lon, lat = coords[0], coords[1]

        # Verify the result is within the USA (rough bounding box check)
        # Bounding box roughly: lat 24 to 49, lon -125 to -66
        if not (24.0 <= lat <= 49.0 and -125.0 <= lon <= -66.0):
            raise OutsideUSAError(
                f"Address '{address}' resolved to coordinates outside the USA bounding box."
            )

        properties = feature.get("properties", {})
        country = properties.get("country", "")
        country_a = properties.get("country_a", "")

        if country_a != "USA" and "United States" not in country:
            raise OutsideUSAError(
                f"Address '{address}' resolved to '{country}' "
                f"(country_a='{country_a}'), which is not in the USA."
            )

        result = (lat, lon)
        self._geocode_cache[cache_key] = result
        logger.info("Geocoded '%s' -> (%f, %f)", address, lat, lon)
        return result


# ─────────────────────────────────────────────────────────────────────
# Module-level singleton instance
# ─────────────────────────────────────────────────────────────────────
routing_service = RoutingService()
