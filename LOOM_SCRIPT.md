# Loom Recording Script — Fuel Optimizer API Demo (5 min max)

> **Prep checklist before hitting Record:**
> - `python manage.py runserver` is running
> - Postman is open with `postman_collection.json` imported
> - VS Code is open to `fuel_optimizer/` folder
> - Browser tab with `http://localhost:8000/api/route/health/` ready

---

## Minute 0:00–0:45 — Introduction

**Say:**
> "I'm going to demo a Django REST API that finds optimal fuel stops between
> any two US locations, minimizing cost based on real truckstop fuel price data.
> The vehicle has a 500-mile max range, 10 MPG, and a 50-gallon tank.
> The API makes at most 3 external calls per unique route — then everything
> is cached for 15 minutes."

**Do:**
- Show the project folder structure in VS Code Explorer
- Point out: `routes/services/`, `data/fuel_prices.csv`, `.env`

---

## Minute 0:45–1:30 — Code Overview

**Open `routes/services/fuel_optimizer.py`** — say:
> "FuelDataStore is a singleton — it loads the CSV once at startup,
> deduplicates stations keeping the cheapest price per station ID,
> and stores 6,738 unique stations in memory. Zero DB queries at runtime."

**Scroll to `OptimalFuelPlanner.plan()`** — say:
> "The planner uses a bounding-box filter to narrow down to states along the
> route — that's a vectorised pandas operation, very fast. Then a greedy
> algorithm walks the stations in route order: fill up when range drops below
> 50 miles, or when the current station is cheaper than the next two ahead."

**Open `routes/services/routing.py`** — say:
> "RoutingService wraps the free OpenRouteService API. One POST call for
> directions, two GET calls for geocoding — with in-memory caching so the
> same address is never geocoded twice."

**Open `routes/views.py`** — say:
> "The view checks an MD5-keyed in-memory cache first. On cache miss it
> runs the three API calls, then the planner, then stores the result.
> Cache hits return in under 100ms."

---

## Minute 1:30–2:00 — Health Check

**In Postman, run "Health Check" (GET /api/route/health/):**

**Say:**
> "This tells us the service is up and how many stations are loaded.
> 6,738 unique stations — loaded from the CSV at startup, not per request."

**Expected response:**
```json
{
    "status": "ok",
    "stations_loaded": 6738
}
```

---

## Minute 2:00–3:30 — Main Demo

**In Postman, run "Long Route - NYC to LA":**

**While waiting (5-10s first call), say:**
> "This is a ~2,800-mile transcontinental route. The API is geocoding both
> cities and fetching the full driving route from OpenRouteService — that's
> 3 external API calls total, then everything else is local computation."

**When response arrives, walk through it:**

> "total_distance_miles — 2,797 miles, that's accurate."

> "total_fuel_cost_usd — this is the exact sum of all stop costs, verified
> by an assertion in the view before it's returned."

> "fuel_stops — each entry has the station name, city, state, price per gallon,
> gallons purchased — remember we top off to 50 gallons each time — the cost
> at that stop, and the mile marker along the route."

> "Notice the algorithm picks cheaper stations. Look at stop 3 in Mississippi —
> $2.78/gallon — that's the look-ahead heuristic kicking in, bypassing a more
> expensive station to fill up here instead."

> "route_geometry is a GeoJSON LineString — plug this straight into Mapbox
> or Leaflet to render the route on a map."

---

## Minute 3:30–4:15 — Caching Demo

**In Postman, run "Long Route - NYC to LA" again immediately:**

**Say:**
> "Same request — watch the response time in the bottom status bar."

**Expected: response in under 200ms.**

> "Under 200 milliseconds — that's the in-memory cache. No API calls, no
> computation. The result is stored for 15 minutes keyed by an MD5 hash
> of the start and end location strings."

---

## Minute 4:15–4:45 — Error Handling

**Run "Error Case - Same Location":**
> "HTTP 400 — the serializer catches identical start and end before we
> even touch the routing API."

**Run "Error Case - Outside USA":**
> "HTTP 422 — ORS returns a result but our bounding box check (lat 24-49,
> lon -125 to -66) rejects it. The error is clean and specific."

---

## Minute 4:45–5:00 — Wrap Up

**Say:**
> "To summarize: the API uses Django 4.2 + Django REST Framework, OpenRouteService
> for the free routing and geocoding, pandas for the fuel price data, and
> in-memory caching for speed. At most 3 external calls per unique route —
> 2 geocodes and 1 route fetch — then everything is local.
>
> The fuel optimization is a greedy algorithm with a look-ahead price heuristic
> running against 6,738 deduplicated truckstop prices from the provided CSV.
>
> Thank you."
