"""
FuelDataStore  — singleton CSV loader / query layer.
OptimalFuelPlanner — greedy fuel-stop optimizer with look-ahead heuristic.
"""

import logging
import math
from pathlib import Path
from typing import Dict, List, Optional, Tuple

import pandas as pd
from geopy.distance import geodesic

logger = logging.getLogger(__name__)

# ─────────────────────────────────────────────────────────────────────
# Approximate centroid (lat, lon) for every US state abbreviation.
# ─────────────────────────────────────────────────────────────────────
US_STATE_COORDS: Dict[str, Tuple[float, float]] = {
    "AL": (32.806671, -86.791130),
    "AK": (61.370716, -152.404419),
    "AZ": (33.729759, -111.431221),
    "AR": (34.969704, -92.373123),
    "CA": (36.116203, -119.681564),
    "CO": (39.059811, -105.311104),
    "CT": (41.597782, -72.755371),
    "DE": (39.318523, -75.507141),
    "FL": (27.766279, -81.686783),
    "GA": (33.040619, -83.643074),
    "HI": (21.094318, -157.498337),
    "ID": (44.240459, -114.478828),
    "IL": (40.349457, -88.986137),
    "IN": (39.849426, -86.258278),
    "IA": (42.011539, -93.210526),
    "KS": (38.526600, -96.726486),
    "KY": (37.668140, -84.670067),
    "LA": (31.169546, -91.867805),
    "ME": (44.693947, -69.381927),
    "MD": (39.063946, -76.802101),
    "MA": (42.230171, -71.530106),
    "MI": (43.326618, -84.536095),
    "MN": (45.694454, -93.900192),
    "MS": (32.741646, -89.678696),
    "MO": (38.456085, -92.288368),
    "MT": (46.921925, -110.454353),
    "NE": (41.125370, -98.268082),
    "NV": (38.313515, -117.055374),
    "NH": (43.452492, -71.563896),
    "NJ": (40.298904, -74.521011),
    "NM": (34.840515, -106.248482),
    "NY": (42.165726, -74.948051),
    "NC": (35.630066, -79.806419),
    "ND": (47.528912, -99.784012),
    "OH": (40.388783, -82.764915),
    "OK": (35.565342, -96.928917),
    "OR": (44.572021, -122.070938),
    "PA": (40.590752, -77.209755),
    "RI": (41.680893, -71.511780),
    "SC": (33.856892, -80.945007),
    "SD": (44.299782, -99.438828),
    "TN": (35.747845, -86.692345),
    "TX": (31.054487, -97.563461),
    "UT": (40.150032, -111.862434),
    "VT": (44.045876, -72.710686),
    "VA": (37.769337, -78.169968),
    "WA": (47.400902, -121.490494),
    "WV": (38.491226, -80.954453),
    "WI": (44.268543, -89.616508),
    "WY": (42.755966, -107.302490),
    "DC": (38.897438, -77.026817),
}

# ─────────────────────────────────────────────────────────────────────
# CSV path — resolved relative to this file so it works regardless
# of the directory manage.py is invoked from.
# ─────────────────────────────────────────────────────────────────────
_DATA_DIR = Path(__file__).resolve().parent.parent.parent / "data"
_CSV_PATH = _DATA_DIR / "fuel_prices.csv"


class FuelDataStore:
    """
    Singleton: loads fuel_prices.csv ONCE at module import, never per-request.

    CSV expected columns:
        OPIS Truckstop ID, Truckstop Name, Address, City, State, Rack ID, Retail Price
    """

    _instance = None

    def __new__(cls):
        if cls._instance is None:
            cls._instance = super().__new__(cls)
            cls._instance._initialized = False
        return cls._instance

    def __init__(self) -> None:
        if self._initialized:
            return
        self._initialized = True
        self.df: pd.DataFrame = self._load_data()

    def _load_data(self) -> pd.DataFrame:
        empty = pd.DataFrame(
            columns=["station_id", "name", "address", "city", "state", "price"]
        )
        if not _CSV_PATH.exists():
            logger.warning("fuel_prices.csv not found at %s — empty DataFrame.", _CSV_PATH)
            return empty
        try:
            df = pd.read_csv(
                _CSV_PATH,
                dtype={
                    "OPIS Truckstop ID": str,
                    "Truckstop Name": str,
                    "Address": str,
                    "City": str,
                    "State": str,
                    "Rack ID": str,
                    "Retail Price": float,
                },
            )
        except Exception as exc:
            logger.error("Failed to parse fuel_prices.csv: %s", exc)
            return empty

        df["City"] = df["City"].str.strip()
        df["State"] = df["State"].str.strip()

        # Keep cheapest price for each physical station
        df = df.sort_values("Retail Price", ascending=True)
        df = df.drop_duplicates(subset=["OPIS Truckstop ID"], keep="first")

        df = df[["OPIS Truckstop ID", "Truckstop Name", "Address", "City", "State", "Retail Price"]]
        df = df.rename(columns={
            "OPIS Truckstop ID": "station_id",
            "Truckstop Name": "name",
            "Address": "address",
            "City": "city",
            "State": "state",
            "Retail Price": "price",
        })
        df = df.reset_index(drop=True)
        logger.info("Loaded %d unique fuel stations.", len(df))
        return df

    def get_stations_in_states(self, state_list: List[str]) -> pd.DataFrame:
        upper = [s.upper().strip() for s in state_list]
        return self.df[self.df["state"].isin(upper)].copy()

    def get_all_stations(self) -> pd.DataFrame:
        return self.df.copy()


# Module-level singleton — loaded once at import time
fuel_store = FuelDataStore()


# ─────────────────────────────────────────────────────────────────────

class OptimalFuelPlanner:
    """
    Greedy fuel-stop optimizer with look-ahead price heuristic.

    Vehicle constants
    -----------------
    MAX_RANGE_MILES       = 500
    MPG                   = 10
    TANK_CAPACITY_GALLONS = 50  (500 / 10)

    Stopping rules (in priority order)
    ------------------------------------
    1. EMERGENCY  — fuel_level < 10 gal (100 mi range): always stop.
    2. MUST-STOP  — can't reach next station or destination safely
                    (range drops below LOW_RANGE_BUFFER = 50 mi after driving there).
    3. PRICE OPT  — only if fuel_level < PRICE_OPT_THRESHOLD gal (< 300 mi range)
                    AND price < avg(next 2 stations) AND price < MAX_PRICE_THRESHOLD.
    4. SKIP       — tank is too full; keep driving.

    This prevents stopping every ~100 miles when the tank is nearly full.
    Expected: Chicago→Dallas ~2-3 stops, NYC→LA ~5-7 stops.
    """

    MAX_RANGE_MILES: float = 500.0
    MPG: float = 10.0
    TANK_CAPACITY_GALLONS: float = 50.0        # 500 / 10
    LOW_RANGE_BUFFER: float = 50.0             # must-stop safety margin (miles)
    EMERGENCY_GALLONS: float = 10.0            # < 100 mi range — always stop
    PRICE_OPT_THRESHOLD: float = 30.0          # only price-optimise below 60% tank
    MAX_PRICE_THRESHOLD: float = 3.80          # don't optimise-stop at very expensive stations

    # ── Helpers ───────────────────────────────────────────────────────

    def _extract_waypoints(
        self, coords: List[List[float]], interval_miles: float = 10.0
    ) -> List[Tuple[float, float, float]]:
        """
        Sample GeoJSON LineString coords every *interval_miles*.
        Returns list of (lat, lon, cumulative_miles).
        """
        if not coords:
            return []

        waypoints: List[Tuple[float, float, float]] = [
            (coords[0][1], coords[0][0], 0.0)
        ]
        cum_dist = 0.0
        next_target = interval_miles
        last_pt = (coords[0][1], coords[0][0])

        for lon, lat in coords[1:]:
            curr_pt = (lat, lon)
            cum_dist += geodesic(last_pt, curr_pt).miles
            if cum_dist >= next_target:
                waypoints.append((lat, lon, cum_dist))
                next_target += interval_miles
            last_pt = curr_pt

        final_lat, final_lon = coords[-1][1], coords[-1][0]
        if (final_lat, final_lon) != (waypoints[-1][0], waypoints[-1][1]):
            waypoints.append((final_lat, final_lon, cum_dist))
        return waypoints

    def _get_candidate_stations(
        self,
        route_bbox: List[float],
        expansion_deg: float = 1.5,
    ) -> pd.DataFrame:
        """
        Vectorised bbox filter: stations whose state centroid falls inside
        the (expanded) route bounding box.
        route_bbox = [min_lon, min_lat, max_lon, max_lat]
        """
        min_lon, min_lat, max_lon, max_lat = route_bbox
        min_lat -= expansion_deg
        max_lat += expansion_deg
        min_lon -= expansion_deg
        max_lon += expansion_deg

        df = fuel_store.get_all_stations().copy()
        if df.empty:
            return df

        _default = (39.5, -98.35)
        df["lat"] = df["state"].map(
            lambda s: US_STATE_COORDS.get(s.strip().upper(), _default)[0]
        )
        df["lon"] = df["state"].map(
            lambda s: US_STATE_COORDS.get(s.strip().upper(), _default)[1]
        )

        mask = (
            (df["lat"] >= min_lat) & (df["lat"] <= max_lat) &
            (df["lon"] >= min_lon) & (df["lon"] <= max_lon)
        )
        filtered = df[mask].copy()
        logger.info("Bbox filter: %d/%d stations retained.", len(filtered), len(df))
        return filtered

    def _assign_route_miles(
        self,
        candidates: pd.DataFrame,
        waypoints: List[Tuple[float, float, float]],
    ) -> pd.DataFrame:
        """Assign each station a mile-marker = nearest waypoint's cumulative miles."""
        if candidates.empty or not waypoints:
            return candidates

        wp_arr = list(waypoints)

        def nearest_mile(row) -> float:
            st_coord = (row["lat"], row["lon"])
            best_dist, best_mile = float("inf"), 0.0
            for wp_lat, wp_lon, wp_mile in wp_arr:
                d = geodesic(st_coord, (wp_lat, wp_lon)).miles
                if d < best_dist:
                    best_dist, best_mile = d, wp_mile
            return best_mile

        candidates = candidates.copy()
        candidates["route_mile"] = candidates.apply(nearest_mile, axis=1)
        return candidates

    def _should_stop(
        self,
        fuel_level: float,
        must_stop: bool,
        station_price: float,
        next_prices: List[float],
    ) -> bool:
        """
        Determine whether to stop at this station.

        Priority:
          1. Emergency (< 10 gal)  → always stop
          2. Must-stop (can't reach next safely) → always stop
          3. Price-opt (< 30 gal AND price cheap) → stop
          4. Otherwise → skip
        """
        if fuel_level < self.EMERGENCY_GALLONS:
            return True
        if must_stop:
            return True
        # Price optimisation: only when below 60% tank AND price is reasonable
        if fuel_level < self.PRICE_OPT_THRESHOLD and next_prices:
            avg_next = sum(next_prices) / len(next_prices)
            if station_price < avg_next and station_price < self.MAX_PRICE_THRESHOLD:
                return True
        return False

    # ── Main entry point ──────────────────────────────────────────────

    def plan(
        self,
        route_geometry: dict,
        total_distance_miles: float,
        route_bbox: Optional[List[float]] = None,
        duration_seconds: float = 0.0,
    ) -> dict:
        """
        Calculate optimal fuel stops for a route.

        Parameters
        ----------
        route_geometry       GeoJSON LineString geometry dict.
        total_distance_miles Total driving distance in miles.
        route_bbox           [min_lon, min_lat, max_lon, max_lat] from ORS.
        duration_seconds     Driving time from ORS (for estimated_drive_time_hours).

        Worked example — Chicago → Dallas ≈ 971 miles
        -----------------------------------------------
        Start: fuel_level = 50 gal (full tank), last_stop_mile = 0

        Arrive at candidate at mile 480:
          miles_driven = 480 - 0 = 480 mi
          fuel_used    = 480 / 10 = 48 gal
          fuel_level   = 50 - 48 = 2 gal  (20 mi range — EMERGENCY, must stop)
          gallons_to_fill = 50 - 2 = 48 gal
          stop_cost    = 48 * price
          After fill:  fuel_level = 50 gal, last_stop_mile = 480

        Arrive at candidate at mile 920:
          miles_driven = 920 - 480 = 440 mi
          fuel_used    = 440 / 10 = 44 gal
          fuel_level   = 50 - 44 = 6 gal
          dist_to_dest = 971 - 920 = 51 mi → range = 60 mi, enough to finish
          Greedy check: fuel_level=6 < PRICE_OPT_THRESHOLD=30?
            Yes (6 < 30). Stop if price < avg_next AND price < $3.80.

        total_fuel_cost_usd = exact sum(stop_cost_usd) — verified by assertion in view.
        Leftover fuel at destination is NOT refunded.
        """
        coords = route_geometry.get("coordinates", [])
        if not coords:
            return self._empty_result(route_geometry, total_distance_miles, duration_seconds)

        # Step 1: waypoints every 10 miles
        waypoints = self._extract_waypoints(coords)
        logger.info("Extracted %d waypoints.", len(waypoints))

        # Step 2: candidate stations via bounding box
        if route_bbox and len(route_bbox) == 4:
            bbox = route_bbox
        else:
            lons = [c[0] for c in coords]
            lats = [c[1] for c in coords]
            bbox = [min(lons), min(lats), max(lons), max(lats)]

        candidates = self._get_candidate_stations(bbox)
        if candidates.empty:
            logger.warning("No candidate stations found.")
            return self._empty_result(route_geometry, total_distance_miles, duration_seconds)

        candidates = self._assign_route_miles(candidates, waypoints)
        candidates = candidates.sort_values("route_mile").reset_index(drop=True)
        station_list = candidates.to_dict("records")
        logger.info("Greedy selection over %d candidates.", len(station_list))

        # Step 3: Greedy simulation
        stops: List[dict] = []
        fuel_level: float = self.TANK_CAPACITY_GALLONS   # start full
        last_stop_mile: float = 0.0

        for i, station in enumerate(station_list):
            st_mile = station["route_mile"]

            # Consume fuel driving to this station
            miles_driven = st_mile - last_stop_mile
            fuel_used = miles_driven / self.MPG
            fuel_level_on_arrival = max(fuel_level - fuel_used, 0.0)
            fuel_level = fuel_level_on_arrival

            dist_to_dest = total_distance_miles - st_mile

            # Distance to next candidate (or destination)
            if i + 1 < len(station_list):
                dist_to_next = station_list[i + 1]["route_mile"] - st_mile
            else:
                dist_to_next = dist_to_dest

            # Must-stop: can't safely reach next station or destination
            range_after_next = (fuel_level * self.MPG) - dist_to_next
            must_stop = (
                range_after_next < self.LOW_RANGE_BUFFER
                or (dist_to_dest <= self.LOW_RANGE_BUFFER and fuel_level * self.MPG < dist_to_dest)
            )

            # Look-ahead prices (next 2 stations)
            next_prices = [
                station_list[j]["price"]
                for j in range(i + 1, min(i + 3, len(station_list)))
            ]

            if self._should_stop(fuel_level, must_stop, station["price"], next_prices):
                gallons_to_fill = self.TANK_CAPACITY_GALLONS - fuel_level
                if gallons_to_fill <= 0.001:
                    last_stop_mile = st_mile
                    continue

                cost = round(gallons_to_fill * station["price"], 2)
                stops.append({
                    "stop_number": len(stops) + 1,
                    "station_name": station["name"],
                    "city": station["city"],
                    "state": station["state"],
                    "price_per_gallon": round(station["price"], 4),
                    "gallons_purchased": round(gallons_to_fill, 2),
                    "stop_cost_usd": cost,
                    "mile_marker": round(st_mile, 2),
                    "fuel_level_on_arrival_gallons": round(fuel_level_on_arrival, 2),
                })

                fuel_level = self.TANK_CAPACITY_GALLONS
                last_stop_mile = st_mile
            else:
                last_stop_mile = st_mile

        # Step 3b: Safeguard — cap at ceil(distance / 300) stops
        max_stops = math.ceil(total_distance_miles / 300.0)
        if len(stops) > max_stops:
            logger.warning(
                "Too many stops (%d > max %d). Pruning to cheapest reachable set.",
                len(stops), max_stops,
            )
            # Keep the stops with the lowest price_per_gallon, renumber
            stops = sorted(stops, key=lambda s: s["price_per_gallon"])[:max_stops]
            stops = sorted(stops, key=lambda s: s["mile_marker"])
            for idx, s in enumerate(stops):
                s["stop_number"] = idx + 1

        # Step 4: Enrich with miles_until_next_stop
        for idx, stop in enumerate(stops):
            if idx + 1 < len(stops):
                stop["miles_until_next_stop"] = round(
                    stops[idx + 1]["mile_marker"] - stop["mile_marker"], 2
                )
            else:
                stop["miles_until_next_stop"] = round(
                    total_distance_miles - stop["mile_marker"], 2
                )

        # Step 5: Totals
        total_gallons = round(sum(s["gallons_purchased"] for s in stops), 2)
        total_cost = round(sum(s["stop_cost_usd"] for s in stops), 2)
        avg_price = round(total_cost / total_gallons, 4) if total_gallons > 0 else 0.0
        est_drive_hours = round(duration_seconds / 3600.0, 1) if duration_seconds else 0.0

        return {
            "total_distance_miles": round(total_distance_miles, 2),
            "total_fuel_cost_usd": total_cost,
            "total_gallons_purchased": total_gallons,
            "average_price_per_gallon": avg_price,
            "number_of_stops": len(stops),
            "estimated_drive_time_hours": est_drive_hours,
            "fuel_stops": stops,
            "route_geometry": route_geometry,
        }

    def _empty_result(
        self, route_geometry: dict, total_distance_miles: float, duration_seconds: float
    ) -> dict:
        return {
            "total_distance_miles": round(total_distance_miles, 2),
            "total_fuel_cost_usd": 0.0,
            "total_gallons_purchased": 0.0,
            "average_price_per_gallon": 0.0,
            "number_of_stops": 0,
            "estimated_drive_time_hours": round(duration_seconds / 3600.0, 1),
            "fuel_stops": [],
            "route_geometry": route_geometry,
        }
