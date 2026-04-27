"""
URL patterns for the routes app.
"""

from django.urls import path
from .views import FuelRouteView, HealthCheckView, RouteMapView

urlpatterns = [
    path("route/", FuelRouteView.as_view(), name="fuel-route"),
    path("route/health/", HealthCheckView.as_view(), name="fuel-route-health"),
    path("route/map/", RouteMapView.as_view(), name="fuel-route-map"),
]
