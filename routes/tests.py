"""
Unit tests for the routes app.
"""

import pandas as pd
import requests
from unittest.mock import patch, MagicMock
from django.test import TestCase, override_settings
from django.urls import reverse
from rest_framework import status
from rest_framework.test import APIClient

from routes.services.fuel_optimizer import FuelDataStore
from routes.serializers import RouteRequestSerializer
from routes.services.routing import (
    OutsideUSAError,
    RoutingService,
    RoutingUnavailableError,
)


class FuelStoreTests(TestCase):
    @patch("routes.services.fuel_optimizer.pd.read_csv")
    @patch("routes.services.fuel_optimizer._CSV_PATH")
    def test_fuel_store_loads(self, mock_csv_path, mock_read_csv):
        # Setup mock to simulate path existing
        mock_csv_path.exists.return_value = True

        # Setup mock data for pd.read_csv
        mock_data = {
            "OPIS Truckstop ID": ["1", "2"],
            "Truckstop Name": ["Station A", "Station B"],
            "Address": ["123 Main", "456 Oak"],
            "City": ["Austin", "Dallas"],
            "State": ["TX", "TX"],
            "Rack ID": ["R1", "R2"],
            "Retail Price": [3.10, 3.20],
        }
        mock_read_csv.return_value = pd.DataFrame(mock_data)

        # Initialize fresh store
        store = FuelDataStore()
        # force re-init for test
        store._initialized = False
        store.__init__()

        df = store.get_all_stations()

        self.assertFalse(df.empty)
        expected_columns = ["station_id", "name", "address", "city", "state", "price"]
        self.assertListEqual(list(df.columns), expected_columns)
        self.assertEqual(len(df), 2)

    @patch("routes.services.fuel_optimizer.pd.read_csv")
    @patch("routes.services.fuel_optimizer._CSV_PATH")
    def test_deduplication(self, mock_csv_path, mock_read_csv):
        mock_csv_path.exists.return_value = True

        # Mock data with duplicate ID "1", different prices
        mock_data = {
            "OPIS Truckstop ID": ["1", "1", "2"],
            "Truckstop Name": ["Station A", "Station A", "Station B"],
            "Address": ["123 Main", "123 Main", "456 Oak"],
            "City": ["Austin", "Austin", "Dallas"],
            "State": ["TX", "TX", "TX"],
            "Rack ID": ["R1", "R1", "R2"],
            "Retail Price": [3.50, 3.10, 3.20],  # 3.10 should be kept for ID 1
        }
        mock_read_csv.return_value = pd.DataFrame(mock_data)

        store = FuelDataStore()
        store._initialized = False
        store.__init__()

        df = store.get_all_stations()
        
        # Should only have 2 rows now
        self.assertEqual(len(df), 2)
        
        # Check that the cheaper price was kept for ID "1"
        station_1 = df[df["station_id"] == "1"]
        self.assertEqual(station_1.iloc[0]["price"], 3.10)


class SerializerTests(TestCase):
    def test_route_request_serializer_valid(self):
        data = {"start_location": "New York, NY", "end_location": "Los Angeles, CA"}
        serializer = RouteRequestSerializer(data=data)
        self.assertTrue(serializer.is_valid())

    def test_route_request_serializer_same_start_end(self):
        data = {"start_location": "Austin, TX", "end_location": "Austin, TX"}
        serializer = RouteRequestSerializer(data=data)
        self.assertFalse(serializer.is_valid())
        self.assertIn("non_field_errors", serializer.errors)

    def test_route_request_serializer_short_input(self):
        data = {"start_location": "NY", "end_location": "Los Angeles, CA"}
        serializer = RouteRequestSerializer(data=data)
        self.assertFalse(serializer.is_valid())
        self.assertIn("start_location", serializer.errors)


class RoutingTests(TestCase):
    @patch("routes.services.routing.requests.request")
    def test_outside_usa_raises(self, mock_request):
        # Mock ORS response for geocoding to return coordinates in London, UK
        mock_response = MagicMock()
        mock_response.json.return_value = {
            "features": [
                {
                    "geometry": {"coordinates": [-0.1276, 51.5074]}, # lon, lat
                    "properties": {"country": "United Kingdom", "country_a": "GBR"}
                }
            ]
        }
        mock_response.raise_for_status = MagicMock()
        mock_request.return_value = mock_response

        routing = RoutingService(api_key="test")
        
        with self.assertRaises(OutsideUSAError):
            routing.geocode_address("London, UK")

    @patch("routes.services.routing.requests.request")
    def test_missing_api_key_does_not_call_provider(self, mock_request):
        routing = RoutingService(api_key="")
        with self.assertRaises(RoutingUnavailableError):
            routing.get_route((30.27, -97.74), (32.78, -96.80))
        mock_request.assert_not_called()

    @patch("routes.services.routing.time.sleep")
    @patch("routes.services.routing.requests.request")
    def test_timeout_is_retried_then_raised(self, mock_request, _mock_sleep):
        mock_request.side_effect = requests.Timeout("timed out")
        routing = RoutingService(api_key="test")

        with self.assertRaises(requests.Timeout):
            routing.geocode_address("Austin, TX")

        self.assertEqual(mock_request.call_count, 2)
        self.assertEqual(mock_request.call_args.kwargs["timeout"], (5, 15))

    @patch("routes.services.routing.time.sleep")
    @patch("routes.services.routing.requests.request")
    def test_client_error_is_not_retried(self, mock_request, mock_sleep):
        mock_response = MagicMock()
        mock_response.status_code = 401
        mock_response.raise_for_status.side_effect = requests.HTTPError("401")
        mock_request.return_value = mock_response
        routing = RoutingService(api_key="bad")

        with self.assertRaises(ConnectionError):
            routing.geocode_address("Austin, TX")

        self.assertEqual(mock_request.call_count, 1)
        mock_sleep.assert_not_called()


class APIViewTests(TestCase):
    def setUp(self):
        self.client = APIClient()

    @patch("routes.views.fuel_store")
    def test_health_endpoint(self, mock_store):
        # Mock the store to return 5 stations
        mock_store.get_all_stations.return_value = [1, 2, 3, 4, 5]
        
        url = reverse("fuel-route-health")
        response = self.client.get(url)
        
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data["status"], "ok")
        self.assertEqual(response.data["stations_loaded"], 5)
        self.assertGreater(response.data["stations_loaded"], 0)

    def test_render_health_endpoint(self):
        response = self.client.get("/health")
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.json(), {"status": "ok"})

    def test_render_health_endpoint_with_slash(self):
        response = self.client.get("/health/")
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.json(), {"status": "ok"})

    @override_settings(DEBUG=False, ALLOWED_HOSTS=["testserver"])
    def test_root_and_health_when_debug_false(self):
        root = self.client.get("/")
        health = self.client.get("/health")

        self.assertEqual(root.status_code, status.HTTP_200_OK)
        self.assertEqual(root.json()["status"], "ok")
        self.assertIn("optimize", root.json()["endpoints"])
        self.assertEqual(health.status_code, status.HTTP_200_OK)
        self.assertEqual(health.json(), {"status": "ok"})

    def test_route_without_ors_key_returns_503(self):
        with patch("routes.views.routing_service.api_key", ""):
            response = self.client.post(
                "/api/route/",
                {"start_location": "Austin, TX", "end_location": "Dallas, TX"},
                format="json",
            )
        self.assertEqual(response.status_code, status.HTTP_503_SERVICE_UNAVAILABLE)
        self.assertEqual(response.data["error"], "routing_not_configured")

    @patch("routes.views.routing_service.geocode_address", side_effect=requests.Timeout("slow"))
    def test_route_timeout_returns_503(self, _mock_geocode):
        response = self.client.post(
            "/api/route/",
            {"start_location": "Austin, TX", "end_location": "Dallas, TX"},
            format="json",
        )
        self.assertEqual(response.status_code, status.HTTP_503_SERVICE_UNAVAILABLE)
        self.assertEqual(response.data["error"], "routing_api_timeout")
        self.assertNotIn("ORS_API_KEY", response.content.decode())

    def test_map_without_params_is_not_500(self):
        response = self.client.get("/api/route/map/")
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)

    def test_map_without_ors_key_returns_503(self):
        with patch("routes.views.routing_service.api_key", ""):
            response = self.client.get(
                "/api/route/map/",
                {"start": "Austin, TX", "end": "Dallas, TX"},
            )
        self.assertEqual(response.status_code, status.HTTP_503_SERVICE_UNAVAILABLE)
