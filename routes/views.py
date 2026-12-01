"""
Views for the routes app.
"""

import hashlib
import logging

import requests
from django.core.cache import cache
from django.template.loader import render_to_string
from django.http import HttpResponse
from rest_framework import status
from rest_framework.response import Response
from rest_framework.views import APIView

from .serializers import RouteRequestSerializer, RouteResponseSerializer
from .services.fuel_optimizer import OptimalFuelPlanner, fuel_store, US_STATE_COORDS
from .services.routing import (
    LocationNotFoundError,
    OutsideUSAError,
    RouteNotFoundError,
    RoutingUnavailableError,
    routing_service,
)

logger = logging.getLogger(__name__)


def _make_cache_key(start: str, end: str) -> str:
    return hashlib.md5("{}|{}".format(start, end).lower().encode()).hexdigest()


def _plan_route(start_loc: str, end_loc: str):
    """
    Shared planning logic used by both FuelRouteView and RouteMapView.
    Returns (result_dict, was_cached, api_calls_made).
    """
    cache_key = _make_cache_key(start_loc, end_loc)
    cached = cache.get(cache_key)
    if cached:
        return cached, True, 0

    # Geocode (2 GET calls) + route (1 POST call)
    start_coords = routing_service.geocode_address(start_loc)
    end_coords = routing_service.geocode_address(end_loc)
    route_data = routing_service.get_route(start_coords, end_coords)

    planner = OptimalFuelPlanner()
    plan_result = planner.plan(
        route_geometry=route_data["geometry"],
        total_distance_miles=route_data["distance_miles"],
        route_bbox=route_data.get("bbox"),
        duration_seconds=route_data.get("duration_seconds", 0.0),
    )

    # Guard: total must equal sum of individual stop costs
    computed_total = sum(s["stop_cost_usd"] for s in plan_result["fuel_stops"])
    assert abs(plan_result["total_fuel_cost_usd"] - computed_total) < 0.01, (
        "Cost mismatch: total={} computed={}".format(
            plan_result["total_fuel_cost_usd"], computed_total
        )
    )

    cache.set(cache_key, plan_result, timeout=900)
    return plan_result, False, 3


class FuelRouteView(APIView):
    """
    POST /api/route/
    Body: {"start_location": "...", "end_location": "..."}

    Returns optimal fuel stops + route geometry wrapped in a meta envelope.
    At most 3 external API calls per unique route (2 geocodes + 1 route);
    subsequent identical requests are served from in-memory cache (<100 ms).
    """

    def post(self, request):
        serializer = RouteRequestSerializer(data=request.data)
        if not serializer.is_valid():
            return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)

        start_loc = serializer.validated_data["start_location"]
        end_loc = serializer.validated_data["end_location"]

        try:
            plan_result, was_cached, api_calls = _plan_route(start_loc, end_loc)
        except LocationNotFoundError as exc:
            return Response(
                {"error": "location_not_found", "detail": str(exc)},
                status=status.HTTP_422_UNPROCESSABLE_ENTITY,
            )
        except RouteNotFoundError as exc:
            return Response(
                {"error": "route_not_found", "detail": str(exc)},
                status=status.HTTP_422_UNPROCESSABLE_ENTITY,
            )
        except OutsideUSAError:
            return Response(
                {"error": "outside_usa", "detail": "Only USA routes are supported."},
                status=status.HTTP_422_UNPROCESSABLE_ENTITY,
            )
        except RoutingUnavailableError as exc:
            return Response(
                {"error": "routing_not_configured", "detail": str(exc)},
                status=status.HTTP_503_SERVICE_UNAVAILABLE,
            )
        except (requests.Timeout, ConnectionError):
            return Response(
                {
                    "error": "routing_api_timeout",
                    "detail": "The routing provider timed out or could not be reached.",
                },
                status=status.HTTP_503_SERVICE_UNAVAILABLE,
            )
        except Exception as exc:
            logger.exception("Internal error in FuelRouteView")
            return Response(
                {"error": "internal_error", "detail": str(exc)},
                status=status.HTTP_500_INTERNAL_SERVER_ERROR,
            )

        route_serializer = RouteResponseSerializer(plan_result)
        response_data = {
            "meta": {
                "start_location": start_loc,
                "end_location": end_loc,
                "cached": was_cached,
                "api_calls_made": api_calls,
            },
            "route": dict(route_serializer.data),
        }
        return Response(response_data, status=status.HTTP_200_OK)


class RouteMapView(APIView):
    """
    GET /api/route/map/?start=Chicago,+IL&end=Dallas,+TX

    Returns an interactive Leaflet HTML map showing the route and fuel stops.
    Re-uses the same planning result as the POST endpoint (same cache key).
    """

    def get(self, request):
        start_loc = request.query_params.get("start", "").strip()
        end_loc = request.query_params.get("end", "").strip()

        if not start_loc or not end_loc:
            return HttpResponse(
                "<h2>Missing parameters. Use ?start=City,+ST&end=City,+ST</h2>",
                status=400,
            )
        if len(start_loc) < 3 or len(end_loc) < 3:
            return HttpResponse("<h2>Location names too short.</h2>", status=400)
        if start_loc.lower() == end_loc.lower():
            return HttpResponse("<h2>Start and end cannot be the same.</h2>", status=400)

        try:
            plan_result, was_cached, _ = _plan_route(start_loc, end_loc)
        except (LocationNotFoundError, OutsideUSAError) as exc:
            return HttpResponse("<h2>Location error: {}</h2>".format(exc), status=422)
        except RouteNotFoundError as exc:
            return HttpResponse("<h2>Route error: {}</h2>".format(exc), status=422)
        except RoutingUnavailableError as exc:
            return HttpResponse("<h2>{}</h2>".format(exc), status=503)
        except (requests.Timeout, ConnectionError):
            return HttpResponse("<h2>Routing API timed out. Try again.</h2>", status=503)
        except Exception as exc:
            logger.exception("Internal error in RouteMapView")
            return HttpResponse("<h2>Error: {}</h2>".format(exc), status=500)

        # Build stop marker data enriched with centroid coords
        stops_for_map = []
        for stop in plan_result["fuel_stops"]:
            state = stop["state"].strip().upper()
            centroid = US_STATE_COORDS.get(state, (39.5, -98.35))
            stops_for_map.append({
                **stop,
                "lat": centroid[0],
                "lon": centroid[1],
            })

        # GeoJSON coordinates are [lon, lat]; Leaflet wants [lat, lon]
        geom_coords = plan_result["route_geometry"].get("coordinates", [])
        leaflet_coords = [[c[1], c[0]] for c in geom_coords]

        context = {
            "start_location": start_loc,
            "end_location": end_loc,
            "plan": plan_result,
            "stops_for_map": stops_for_map,
            "leaflet_coords": leaflet_coords,
            "was_cached": was_cached,
        }

        html = render_to_string("routes/map.html", context)
        return HttpResponse(html, content_type="text/html")


class HealthCheckView(APIView):
    """
    GET /api/route/health/
    Returns {"status": "ok"|"degraded", "stations_loaded": <int>}
    """

    def get(self, request):
        count = len(fuel_store.get_all_stations())
        return Response(
            {
                "status": "ok" if count > 0 else "degraded",
                "stations_loaded": count,
            },
            status=status.HTTP_200_OK,
        )
