"""Lightweight public endpoints that do not call external routing APIs."""

from django.http import JsonResponse
from django.views.decorators.http import require_safe


@require_safe
def health(request):
    """Render health check. Always HTTP 200 and independent of ORS or the CSV."""
    return JsonResponse({"status": "ok"})


@require_safe
def index(request):
    """Docs landing page. Must stay free of routing calls so it cannot 500 on a missing key."""
    return JsonResponse(
        {
            "service": "fuel-route-optimizer",
            "status": "ok",
            "endpoints": {
                "health": {"method": "GET", "path": "/health"},
                "stations": {"method": "GET", "path": "/api/route/health/"},
                "optimize": {"method": "POST", "path": "/api/route/"},
                "map": {
                    "method": "GET",
                    "path": "/api/route/map/?start=Chicago,+IL&end=Dallas,+TX",
                },
            },
        }
    )
