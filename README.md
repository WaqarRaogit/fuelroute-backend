# FuelRoute API

A Django API that plans where to refuel on a U.S. road trip and shows what that
saves.

[![tests](https://github.com/WaqarRaogit/fuelroute-backend/actions/workflows/tests.yml/badge.svg)](https://github.com/WaqarRaogit/fuelroute-backend/actions/workflows/tests.yml)

![Map page: New York to Los Angeles with seven fuel stops and estimated savings](docs/map.png)

*New York to Los Angeles: 7 fuel stops, $857.18, which is $83.49 less than a
driver who does not compare prices. Map © OpenStreetMap contributors.*

| Trip | Optimized | Price-blind driver | Saving |
| --- | --- | --- | --- |
| Chicago, IL to Dallas, TX | $291.86 | $306.78 | $14.92 (4.9%) |
| New York, NY to Los Angeles, CA | $857.18 | $940.67 | $83.49 (8.9%) |
| Port Angeles, WA to Miami, FL | $1,083.28 | $1,210.89 | $127.61 (10.5%) |

- **One routing call** per new trip, none for a repeat.
- **No API key.** City, ZIP and coordinate inputs are resolved offline.
- **70 offline tests**, including comparisons with brute force.

## Quick start

With Docker, one command builds the app, loads the station data and starts it:

```bash
git clone https://github.com/WaqarRaogit/fuelroute-backend.git
cd fuelroute-backend
docker compose up --build
```

Then open <http://127.0.0.1:8000/map/>. To use another port, set `PORT` (in
PowerShell: `$env:PORT=8010`). The container runs Django's development server
and is reachable from your computer only.

### Without Docker

Needs Python 3.12 or later. On Windows (PowerShell):

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
python manage.py migrate
python manage.py load_stations
python manage.py runserver
```

On macOS or Linux, create and activate the environment with
`python3 -m venv .venv && source .venv/bin/activate`, then run the same
commands.

### Station data

`load_stations` reads `data/fuel-prices-for-be-assessment.csv` in a few seconds
and replaces any stations loaded before. It keeps US rows only, skips rows with
a missing or invalid ID or price, merges repeated station IDs using the median
price, and places each station at its city using offline ZIP code data.

Use `--csv path/to/file.csv` for another file, then restart the server. With
Docker the data is loaded while the image builds, so rebuild after changing it.

## The problem

Given a start and a finish in the USA, return the route, where to buy fuel
cheaply along it, and the total spent. The vehicle has a 500 mile range and does
10 miles per gallon, so its tank holds 50 gallons. Prices come from a CSV of
truck stops, and the map service should be called as little as possible.

## How I thought about the problem

- **The cheapest station is not the answer by itself.** What matters is how much
  fuel you have when you reach it and what lies ahead. So the planner searches
  over tank levels instead of grabbing the lowest price in sight.
- **The map service is the slow, limited part.** It is called once for the
  route. Everything else happens locally, and station positions are worked out
  once, when the data is loaded.
- **The price file has no coordinates.** Geocoding thousands of highway exits is
  slow and unreliable, so stations are placed at their city and every response
  says so.
- **A tiny saving is not worth a stop.** Each stop carries a $5 penalty while
  plans are compared. It never appears in the fuel bill.
- **The task did not say what is in the tank.** The default assumption is stated
  in each response, and the caller can override it.
- **Plausible numbers can still be wrong.** An early version gave a trip from
  Port Angeles, WA a first stop in Marysville, across Puget Sound and off the
  route, marked as mile 0. Now no station outside the route corridor can be
  selected, and a regression test covers it.

## Architecture

```
request -> views.py -> planner.py -> locations.py   text to coordinates
                                  -> routing.py     one OSRM call, cached
                                  -> stations.py    stations near the route
                                  -> optimizer.py   where to stop, how much to buy
                                  -> baseline.py    the driver it is compared with
```

`optimizer.py` and `baseline.py` are plain Python and NumPy, with no Django or
network code. Stations are read from SQLite once and then searched in memory.
Nothing is geocoded per station during a request.

## How the optimizer works

1. **Which stations count.** Those within 10 miles of the route, widening to 25
   only if the route has no workable plan within 10.
2. **Where to stop.** Moving from start to finish, it remembers the cheapest way
   to arrive with every possible amount of fuel. At each station it compares
   buying with driving past. This is dynamic programming.
3. **How much to buy.** If a cheaper chosen stop is within range, buy just
   enough to reach it. Otherwise fill up, or buy just enough to finish.

The tests check its plans against brute force, which tries every possible set of
stops on small random routes.

### The savings comparison

The baseline is a driver who ignores prices: they drive until the tank forces a
stop, pull in at the last station within reach and fill up. On the last stop
they buy only enough to finish.

- Same route, stations, vehicle and starting fuel.
- Both buy the same number of gallons, so the difference is purely price.
- By default both make their first stop at the same station, which favours the
  baseline.

It is an estimate against one simple habit, not a claim about how real drivers
behave.

## API

```
GET /api/route/?start=Chicago, IL&finish=Dallas, TX
```

```bash
curl "http://127.0.0.1:8000/api/route/?start=Chicago,%20IL&finish=Dallas,%20TX"
```

In PowerShell, use `curl.exe`.

| Parameter | Required | Value |
| --- | --- | --- |
| `start`, `finish` | Yes | See the forms below, up to 200 characters |
| `starting_fuel_gallons` | No | Fuel already in the tank, 0 to 50 |

| Location form | Example | Outside calls to find it |
| --- | --- | --- |
| City and state | `Chicago, IL` | 0 |
| ZIP code | `60601` | 0 |
| Latitude and longitude | `41.88,-87.63` | 0 |
| Street address | `350 5th Ave, New York, NY 10118` | 1 |

### Example response

Shortened: one of 3 stops and two route points are shown.

```json
{
  "start": {"query": "Chicago, IL", "latitude": 41.85, "longitude": -87.6779},
  "finish": {"query": "Dallas, TX", "latitude": 32.7673, "longitude": -96.7776},
  "distance_miles": 967.2,
  "duration_hours": 17.2,
  "vehicle": {"range_miles": 500, "mpg": 10},
  "starting_fuel_gallons": 2.2,
  "starting_fuel_assumption": "Not provided: just enough to reach the first fuel stop, priced at that stop and included in total_fuel_cost.",
  "starting_fuel": {
    "provided": false,
    "miles": 22.0,
    "gallons": 2.2,
    "price_per_gallon": 3.149,
    "cost": 6.94,
    "priced_at_station_id": 70108
  },
  "fuel_stops": [
    {
      "order": 1,
      "station_id": 70108,
      "name": "RICKY ROCKETS FUEL CENTER",
      "address": "SR-50 & SR-83",
      "city": "Midlothian",
      "state": "IL",
      "latitude": 41.635,
      "longitude": -87.7362,
      "route_mile": 22.0,
      "distance_from_route_miles": 2.6,
      "price_per_gallon": 3.149,
      "gallons": 29.6,
      "cost": 93.21
    }
  ],
  "total_gallons": 96.72,
  "total_fuel_cost": 291.86,
  "currency": "USD",
  "comparison": {
    "optimized_total_fuel_cost": 291.86,
    "naive_total_fuel_cost": 306.78,
    "estimated_savings": 14.92,
    "estimated_savings_percent": 4.9,
    "naive_fuel_stops": 2,
    "baseline": "..."
  },
  "route": {"type": "LineString", "coordinates": [[-87.6779, 41.84994], [-87.6617, 41.85242]]},
  "meta": {"external_api_calls": 1, "route_from_cache": false, "stop_inconvenience_cost": 5.0, "notes": ["..."]},
  "map_url": "http://127.0.0.1:8000/map/?start=Chicago%2C+IL&finish=Dallas%2C+TX"
}
```

`route` is GeoJSON, so its points are `[longitude, latitude]`. A trip of no
length returns no stops and zero cost.

### Starting fuel

| | Not provided | Provided |
| --- | --- | --- |
| Fuel at departure | Just enough to reach the first stop | What you sent |
| Its cost | Included, at that stop's price | Not included |
| First stop | Cheapest in the first 25 miles, else the first one along | Any station the fuel can reach |
| `total_gallons` | All fuel used | Only fuel bought |

Both modes choose from the same stations, because the corridor width depends on
the route and not on the starting fuel. If the fuel cannot reach the first
station, the API returns `no_fuel_plan`. A trip shorter than the fuel covers
needs no stops.

### Errors

Errors from `/api/route/` all have the same shape:

```json
{"error": {"code": "location_not_found", "message": "'ON' is not a US state."}}
```

| Status | Error code | Meaning |
| --- | --- | --- |
| 400 | `invalid_input` | `start` or `finish` missing or too long, or `starting_fuel_gallons` not 0 to 50 |
| 400 | `location_not_found` | Unknown or non-US location |
| 405 | `method_not_allowed` | Only GET is supported |
| 422 | `no_route` | No road route, for example Hawaii to Texas |
| 422 | `no_fuel_plan` | No station within range, or starting fuel too low |
| 502 | `external_service_error` | OSRM or Nominatim failed |
| 503 | `stations_not_loaded` | `load_stations` has not been run |
| 504 | `external_service_timeout` | OSRM or Nominatim took more than 15 seconds |

## Map page

Open `/map/`, enter a start and finish, and optionally the starting fuel. The
page shows the total cost, distance, gallons, stops and estimated savings, then
each stop as a card. Numbered markers on the map open price details. The
response's `map_url` links to the same trip.

## External API usage

| Input | First request | Repeat request |
| --- | --- | --- |
| City, ZIP or coordinates | 1 call (OSRM) | 0 |
| Two street addresses | 3 calls (2 Nominatim, 1 OSRM) | 0 |

Routes are cached for 24 hours and addresses for 30 days, in files under
`.cache/`. A "no road route" answer is cached for 24 hours too. Timeouts and
service errors are not cached. `meta.external_api_calls` reports the count in
each successful response.

To use another provider, write a function in `services/routing.py` that returns
the same three values as `fetch_from_osrm()` and set `PROVIDER` to it.

## Performance

Measured on a Windows laptop with the development server. Times vary with the
machine's power settings and the public OSRM server.

| | Chicago to Dallas | New York to Los Angeles |
| --- | --- | --- |
| First request, including OSRM | about 2.3 s | about 4 s |
| Cached repeat | about 0.15 s | 0.17 to 0.6 s |

- Loading the ZIP data and 6,626 stations takes 1 to 1.5 s, once.
- For New York to Los Angeles (453 nearby stations), finding the stations is the
  largest local cost. The optimizer takes about 0.05 s or less, and the baseline
  about 0.002 s.

## Tests

```bash
python manage.py test
```

The tests need no network: OSRM and Nominatim are replaced with fake replies.
GitHub Actions runs them on every push and pull request. They cover:

- the optimizer against brute force, with and without starting fuel,
- tank and range limits on random routes,
- the optimized plan never costing more than the baseline,
- every stop staying inside the route corridor, with its real route mile,
- CSV cleaning, location parsing, API errors and caching.

## Assumptions and limitations

- **Starting fuel:** the task did not specify it. By default the vehicle starts
  with just enough to reach the first stop, priced there and included in
  `total_fuel_cost`. `starting_fuel_gallons` gives stricter modeling.
- **Station coordinates are city-level approximations.** A station in the start
  city can show `route_mile` 0, and `distance_from_route_miles` is measured to
  the city.
- **Detour fuel is not costed.** The distance off the route is only reported.
- **The stop penalty is only for optimization.** It is not included in
  `total_fuel_cost` or the savings.
- **Public OSRM and Nominatim are for light use.** A production service would
  host its own or pay for one.
- Prices are US dollars per gallon, taken from the CSV.
- The vehicle may arrive with an empty tank.
- One mile of range is held back for rounding, so a single leg is at most 499
  miles.
- The US check is "within 25 miles of a US ZIP code", so coordinates just across
  the border, such as Windsor, Ontario, are accepted.
- Canadian stations are ignored, so a long stretch through Canada, such as from
  Alaska, can fail with `no_fuel_plan`.
- The route is for a car, so truck height and weight limits are ignored.

## Trade-offs

| Choice | Gain | Cost |
| --- | --- | --- |
| City-level station positions | No geocoding calls at run time | Approximate distances |
| $5 stop penalty | Fewer pointless stops | Fuel bill can be slightly above the minimum |
| Corridor fixed per route | Both fuel modes behave the same | A farther station is not used to rescue a low tank |
| SQLite, memory and a file cache | Nothing else to install | Suits one server |

## Future improvements

- Exact station coordinates, with detour fuel added to the cost.
- A country border check for coordinates.
- Limiting Nominatim to one call per second.
- A production server and settings (`DJANGO_SECRET_KEY`, `DJANGO_DEBUG=0`,
  `DJANGO_ALLOWED_HOSTS`) and a hosted routing provider with truck profiles.

## Postman

Import `postman/fuel-route-api.postman_collection.json` and start the server. The
`base_url` variable defaults to `http://127.0.0.1:8000`.
