"""
URL configuration for fuel_optimizer project.
"""

from django.contrib import admin
from django.urls import include, path

from fuel_optimizer.views import health, index

urlpatterns = [
    path("", index, name="index"),
    # Both forms return 200 so Render's /health probe is not redirected.
    path("health", health, name="health"),
    path("health/", health, name="health-slash"),
    path("admin/", admin.site.urls),
    path("api/", include("routes.urls")),
]
