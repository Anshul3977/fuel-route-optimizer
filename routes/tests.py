"""
Unit tests for the routes app.
"""

import pandas as pd
from unittest.mock import patch, MagicMock
from django.test import TestCase
from django.urls import reverse
from rest_framework import status
from rest_framework.test import APIClient

from routes.services.fuel_optimizer import FuelDataStore
from routes.serializers import RouteRequestSerializer
from routes.services.routing import RoutingService, OutsideUSAError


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
