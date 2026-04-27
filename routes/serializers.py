"""
Serializers for the routes app.
"""

from rest_framework import serializers


class RouteRequestSerializer(serializers.Serializer):
    start_location = serializers.CharField(max_length=200, required=True)
    end_location = serializers.CharField(max_length=200, required=True)

    def validate_start_location(self, value):
        value = value.strip()
        if len(value) < 3:
            raise serializers.ValidationError(
                "start_location must be at least 3 characters long."
            )
        return value

    def validate_end_location(self, value):
        value = value.strip()
        if len(value) < 3:
            raise serializers.ValidationError(
                "end_location must be at least 3 characters long."
            )
        return value

    def validate(self, data):
        if data.get("start_location", "").lower() == data.get("end_location", "").lower():
            raise serializers.ValidationError(
                "start_location and end_location cannot be the same."
            )
        return data


class FuelStopSerializer(serializers.Serializer):
    stop_number = serializers.IntegerField(read_only=True)
    station_name = serializers.CharField(read_only=True)
    city = serializers.CharField(read_only=True)
    state = serializers.CharField(read_only=True)
    price_per_gallon = serializers.FloatField(read_only=True)
    gallons_purchased = serializers.FloatField(read_only=True)
    stop_cost_usd = serializers.FloatField(read_only=True)
    mile_marker = serializers.FloatField(read_only=True)
    miles_until_next_stop = serializers.FloatField(read_only=True)
    fuel_level_on_arrival_gallons = serializers.FloatField(read_only=True)


class RouteResponseSerializer(serializers.Serializer):
    total_distance_miles = serializers.FloatField(read_only=True)
    total_fuel_cost_usd = serializers.FloatField(read_only=True)
    total_gallons_purchased = serializers.FloatField(read_only=True)
    average_price_per_gallon = serializers.FloatField(read_only=True)
    number_of_stops = serializers.IntegerField(read_only=True)
    estimated_drive_time_hours = serializers.FloatField(read_only=True)
    fuel_stops = FuelStopSerializer(many=True, read_only=True)
    route_geometry = serializers.DictField(read_only=True)


class MetaSerializer(serializers.Serializer):
    start_location = serializers.CharField(read_only=True)
    end_location = serializers.CharField(read_only=True)
    cached = serializers.BooleanField(read_only=True)
    api_calls_made = serializers.IntegerField(read_only=True)
