# fuel-route-optimizer

A stateless Django REST Framework API for optimizing fuel stops along driving routes across the US.

## Overview

This API takes a starting and ending address within the USA, computes the driving route, and determines the optimal fuel stops to minimize total fuel cost based on real-world fuel prices. It uses the free [OpenRouteService](https://openrouteservice.org/) API for geocoding and routing, and a greedy heuristic to select fuel stops.

Fuel prices are read from `data/fuel_prices.csv`, which is included in the repository. The file is loaded once at process startup. Route results are cached in memory for 15 minutes. There is no application database: SQLite is only Django's default for admin tables and is not durable on Render's ephemeral filesystem.

## Tech stack

- **Django 4.2 + Django REST Framework**
- **OpenRouteService** (free API key) for driving directions and geocoding
- **Pandas** for the fuel-price CSV
- **Gunicorn** as the production WSGI server
- **WhiteNoise** for static files collected into the image

## Local setup

```bash
git clone https://github.com/Anshul3977/fuel-route-optimizer.git
cd fuel-route-optimizer
python -m venv venv
source venv/bin/activate          # Windows: venv\Scripts\activate
pip install -r requirements.txt
cp .env.example .env
```

Edit `.env` and set `ORS_API_KEY`. Create a free key at <https://openrouteservice.org/dev/#/signup>. The key is required for route planning and the map. `GET /` and `GET /health` respond without it.

`data/fuel_prices.csv` is already in the repo. Replace that file only if you want a different price table with the same columns (`OPIS Truckstop ID`, `Truckstop Name`, `Address`, `City`, `State`, `Rack ID`, `Retail Price`).

```bash
python manage.py migrate
python manage.py runserver
```

Run the tests:

```bash
python manage.py test
```

Production-style process (same bind the container uses):

```bash
export SECRET_KEY=dev-only-change-me DEBUG=False ALLOWED_HOSTS=127.0.0.1,localhost
gunicorn fuel_optimizer.wsgi:application --bind 0.0.0.0:${PORT:-8000}
```

## API reference

### `GET /`

JSON index of the public endpoints. Does not call OpenRouteService.

### `GET /health`

Lightweight liveness check used by Render. Always returns HTTP 200:

```json
{"status": "ok"}
```

### `GET /api/route/health/`

Reports how many fuel stations were loaded from the CSV.

```json
{"status": "ok", "stations_loaded": 1234}
```

`status` is `degraded` when the CSV is missing or empty. The HTTP status is still 200.

### `POST /api/route/`

Body:

```json
{"start_location": "New York, NY", "end_location": "Los Angeles, CA"}
```

Response envelope:

```json
{
  "meta": {
    "start_location": "New York, NY",
    "end_location": "Los Angeles, CA",
    "cached": false,
    "api_calls_made": 3
  },
  "route": {
    "total_distance_miles": 2789.4,
    "total_fuel_cost_usd": 847.23,
    "fuel_stops": [],
    "route_geometry": {"type": "LineString", "coordinates": []}
  }
}
```

Without `ORS_API_KEY`, this returns HTTP 503 `routing_not_configured`. A provider timeout returns HTTP 503 `routing_api_timeout`. Locations outside the USA return HTTP 422.

### `GET /api/route/map/?start=Chicago,+IL&end=Dallas,+TX`

HTML Leaflet map for the same plan. Missing query params return HTTP 400. A missing API key or a provider timeout returns HTTP 503.

## Routing provider

Geocoding and directions use OpenRouteService only:

- Geocode: `GET https://api.openrouteservice.org/geocode/search` (`api_key` query parameter, `boundary.country=US`)
- Directions: `POST https://api.openrouteservice.org/v2/directions/driving-car/geojson` (`Authorization` header)

Each call uses a 5 second connect timeout and a 15 second read timeout. Timeouts and HTTP 429/502/503/504 are tried twice. Other HTTP errors, including an invalid key, are not retried. The API key is not included in error responses.

No other routing or maps key is read. OpenStreetMap tiles on the map page are loaded by the browser from `tile.openstreetmap.org` and do not need a key.

## Environment variables

| Name | Required | Purpose |
| --- | --- | --- |
| `ORS_API_KEY` | For routing and the map | Free OpenRouteService key. Not required for `/` or `/health`. |
| `SECRET_KEY` | Yes when `DEBUG` is false | Django secret. Render generates this. |
| `DEBUG` | Yes in production | Set to `False` on Render. Local default is true when unset. |
| `ALLOWED_HOSTS` | Yes in production | Comma-separated hosts. Local `.env.example` uses `*`. |
| `CSRF_TRUSTED_ORIGINS` | For browser admin forms on HTTPS | Comma-separated origins, for example `https://*.onrender.com`. |
| `PORT` | Set by Render | Port Gunicorn binds. Local default is `8000`. |

`RENDER_EXTERNAL_HOSTNAME` and `RENDER_EXTERNAL_URL` are injected by Render at runtime. The app adds them to `ALLOWED_HOSTS` and `CSRF_TRUSTED_ORIGINS` when they are present. Do not hardcode them.

## Render free tier

`render.yaml` defines one web service and no database:

- `plan: free` (512 MB, spins down after 15 minutes without traffic, filesystem is ephemeral)
- `region: singapore`
- `runtime: docker` using the repo `Dockerfile`
- `healthCheckPath: /health`

The image installs `requirements.txt`, runs `collectstatic --noinput`, and starts Gunicorn bound to `0.0.0.0:${PORT:-8000}` after `migrate`. Nothing in this repo is deployed for you.

When you choose to deploy:

1. Push the branch that contains `render.yaml`.
2. In the Render Dashboard, create a Blueprint from this repository: <https://dashboard.render.com/blueprint/new?repo=https://github.com/Anshul3977/fuel-route-optimizer>
3. Select the branch that contains `render.yaml`.
4. Render generates `SECRET_KEY`. Leave `DEBUG` and `ALLOWED_HOSTS` as the Blueprint sets them.
5. When Render prompts for `ORS_API_KEY` (`sync: false`), paste the free OpenRouteService key from <https://openrouteservice.org/dev/#/signup>. Do not commit that value.
6. Apply the Blueprint. The public URL is assigned by Render after the first successful deploy; this README does not name one.

Free-instance hours, bandwidth, and cold starts are described in Render's [free plan](https://render.com/docs/free) docs. The fuel CSV is baked into the image, so a spin-down does not drop station data. In-memory route cache is cleared whenever the process stops.

## Design notes

- One directions call plus two geocodes per uncached route.
- Station positions use US state centroids, so startup does not geocode every row in the CSV.
- Duplicate station IDs keep the cheapest retail price.
- The stop planner fills the tank when range is low, or when a cheaper station is worth a stop before the tank is too full.
