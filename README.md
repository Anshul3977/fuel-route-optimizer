# fuel-route-optimizer

A stateless Django REST Framework API for optimizing fuel stops along driving routes across the US.

## Overview
This API takes a starting and ending address within the USA, computes the driving route, and determines the optimal fuel stops to minimize total fuel cost based on real-world fuel prices. It uses the free OpenRouteService API for geocoding and routing, and implements a greedy heuristic algorithm to select cost-effective fuel stops.

## Tech Stack
- **Django 5.x + Django REST Framework:** Robust framework for API development.
- **OpenRouteService API (free tier):** Used for driving directions and geocoding addresses to coordinates.
- **Pandas:** Efficiently loads and processes the CSV fuel price dataset.
- **In-memory caching:** Reduces API calls and latency for repeated routes.

## Setup

Step-by-step:
1. Clone repo
2. Create virtual environment and activate:
   ```bash
   python -m venv venv
   venv\Scripts\activate        # Windows
   # source venv/bin/activate   # macOS / Linux
   ```
3. Install dependencies:
   ```bash
   pip install -r requirements.txt
   ```
4. Copy `.env.example` to `.env` and fill in `ORS_API_KEY`:
   (Get free key at https://openrouteservice.org/dev/#/signup)
5. Copy the `fuel_prices.csv` into `data/fuel_prices.csv`
6. Run the server:
   ```bash
   python manage.py runserver
   ```

## API Reference

### `POST /api/route/`
Calculates optimal fuel stops for a route between two locations.

**Request:**
```json
{
  "start_location": "New York, NY",
  "end_location": "Los Angeles, CA"
}
```

**Response:**
```json
{
  "total_distance_miles": 2789.4,
  "total_fuel_cost_usd": 847.23,
  "fuel_stops": [
    {
      "stop_number": 1,
      "station_name": "LOVES TRAVEL STOP #450",
      "city": "West Memphis",
      "state": "AR",
      "price_per_gallon": 3.325,
      "gallons_purchased": 50.0,
      "stop_cost_usd": 166.27,
      "mile_marker": 487.2
    }
  ],
  "route_geometry": { "type": "LineString", "coordinates": [...] }
}
```

### `GET /api/route/health/`
Returns service health and station count.

**Response:**
```json
{
  "status": "ok",
  "stations_loaded": 1234
}
```

## Design Decisions
- **One ORS API call for routing:** Geocoding is separate but cheap, keeping external API dependencies low.
- **State-centroid approximation:** For station locations, using state centroids avoids 8000+ geocoding calls, drastically speeding up initialization and route calculation.
- **CSV deduplication:** Keeps the cheapest price per station when duplicates exist, ensuring the best deal is always considered.
- **Greedy look-ahead algorithm:** Balances cost vs. reachability by filling up when range is low or when the current station is cheaper than upcoming options.

## Postman Testing
Example `curl` commands for testing:

**Health Check:**
```bash
curl -X GET http://127.0.0.1:8000/api/route/health/
```

**Calculate Route:**
```bash
curl -X POST http://127.0.0.1:8000/api/route/ \
-H "Content-Type: application/json" \
-d '{"start_location": "Houston, TX", "end_location": "Austin, TX"}'
```
