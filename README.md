# FuelRoute API

A Django API that takes a start and finish location in the USA and returns the
driving route, cost-effective fuel stops and the total money spent on fuel.

The vehicle has a 500 mile range and does 10 miles per gallon (a 50 gallon tank).
Fuel prices come from the supplied CSV file. Built with Django 6.1.4, Django REST
framework, NumPy and SQLite. No API key is needed.

## Run it locally

Needs Python 3.12 or later.

```bash
git clone https://github.com/WaqarRaogit/fuelroute-backend.git
cd fuelroute-backend
python -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate
pip install -r requirements.txt
python manage.py migrate
python manage.py load_stations
python manage.py runserver
```

### Load the station data

`load_stations` reads `data/fuel-prices-for-be-assessment.csv`, takes a few
seconds and replaces any stations loaded before. It:

- keeps US rows only,
- skips rows with a missing or invalid ID or price,
- merges repeated station IDs, using the median price,
- places each station at its city, using offline ZIP code data.

Use `--csv path/to/file.csv` for another file. Restart the server afterwards,
because stations are kept in memory.

## API

```
GET /api/route/?start=Chicago, IL&finish=Dallas, TX
```

```bash
curl "http://127.0.0.1:8000/api/route/?start=Chicago,%20IL&finish=Dallas,%20TX"
```

`start` and `finish` (up to 200 characters each) accept:

| Form | Example | Outside calls to find it |
| --- | --- | --- |
| City and state | `Chicago, IL` | 0 |
| ZIP code | `60601` | 0 |
| Latitude and longitude | `41.88,-87.63` | 0 |
| Street address | `350 5th Ave, New York, NY 10118` | 1 |

### Example response

Shortened: one of three stops and two route points are shown.

```json
{
  "start": {"query": "Chicago, IL", "latitude": 41.85, "longitude": -87.6779},
  "finish": {"query": "Dallas, TX", "latitude": 32.7673, "longitude": -96.7776},
  "distance_miles": 967.2,
  "duration_hours": 17.2,
  "vehicle": {"range_miles": 500, "mpg": 10},
  "starting_fuel": {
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
  "route": {
    "type": "LineString",
    "coordinates": [[-87.6779, 41.84994], [-87.6617, 41.85242]]
  },
  "meta": {
    "external_api_calls": 1,
    "route_from_cache": false,
    "stop_inconvenience_cost": 5.0,
    "notes": ["..."]
  },
  "map_url": "http://127.0.0.1:8000/map/?start=Chicago%2C+IL&finish=Dallas%2C+TX"
}
```

`route` is GeoJSON, so its points are `[longitude, latitude]`. A trip of no
length returns no stops and zero cost.

### Errors

Errors from `/api/route/` all have the same shape:

```json
{"error": {"code": "location_not_found", "message": "'ON' is not a US state."}}
```

| Status | Error code | Meaning |
| --- | --- | --- |
| 400 | `invalid_input` | `start` or `finish` is missing or too long |
| 400 | `location_not_found` | Unknown or non-US location |
| 405 | `method_not_allowed` | Only GET is supported |
| 422 | `no_route` | No road route, for example Hawaii to Texas |
| 422 | `no_fuel_plan` | No station within range along the route |
| 502 | `external_service_error` | OSRM or Nominatim failed |
| 503 | `stations_not_loaded` | `load_stations` has not been run |
| 504 | `external_service_timeout` | OSRM or Nominatim took more than 15 seconds |

## Map page

```
http://127.0.0.1:8000/map/?start=Chicago, IL&finish=Dallas, TX
```

Or open `/map/` and use the form. It shows the total cost, distance, gallons,
the fuel stops and the route, with numbered markers that open price details.

## Architecture

```
request -> views.py -> planner.py -> locations.py   text to coordinates
                                  -> routing.py     one OSRM call, cached
                                  -> stations.py    stations near the route
                                  -> optimizer.py   where to stop, how much to buy
```

`optimizer.py` is plain Python and NumPy, with no Django or network code.
Stations are read from SQLite once and then searched in memory. Nothing is
geocoded per station during a request.

### How the optimizer works

1. **Which stations count.** Only stations within 10 miles of the route, widening
   to 25 miles if no plan is possible. None outside that corridor is ever used.
2. **Where to stop.** Moving from start to finish, it keeps the cheapest cost for
   every possible tank level. At each station it compares buying with not buying,
   so it can fill up where fuel is cheap and buy less, or nothing, further on.
3. **How much to buy.** At each chosen stop: if a cheaper stop is within range,
   buy just enough to reach it. Otherwise fill up, or buy just enough to finish.
4. **Stop penalty.** Each stop adds $5 (`STOP_INCONVENIENCE_COST`) while
   comparing plans, to avoid stopping for a tiny saving. It is **not** part of
   `total_fuel_cost`. Set it to 0 for the lowest fuel bill with more stops.

## External API usage

| Input | First request | Repeat request |
| --- | --- | --- |
| City, ZIP or coordinates | 1 call (OSRM route) | 0 |
| Two street addresses | 3 calls (2 Nominatim, 1 OSRM) | 0 |

Routes are cached for 24 hours and addresses for 30 days, in files under
`.cache/`. `meta.external_api_calls` shows the count for each response. A "no
route" answer is not cached.

To use another routing provider, write a function in `services/routing.py` that
returns the same three values as `fetch_from_osrm()` and set `PROVIDER` to it.

## Assumptions

- Prices are US dollars per gallon, taken from the CSV.
- Station coordinates are city-level approximations.
- **Starting fuel:** the trip pays for every gallon it burns. The first stop is
  the cheapest station in the first 25 miles of the route, or else the first one
  further along. The tank starts with just enough fuel to reach it. That fuel is
  priced at the same station, returned as `starting_fuel` and included in the
  totals.
- The vehicle may arrive with an empty tank.
- One mile of range is held back for rounding, so a single leg is at most 499
  miles.
- The drive from the route to a station is reported as
  `distance_from_route_miles`, but its fuel is not added to the cost.

## Limitations

- Station positions are their city's position, not the exact station, so
  `distance_from_route_miles` is measured to the city.
- A few town names occur twice in one state. `load_stations` lists cities whose
  ZIP codes are far apart so they can be checked.
- The US check is "within 25 miles of a US ZIP code", so coordinates just across
  the border, such as Windsor, Ontario, are accepted.
- Canadian stations are ignored, so a route with a long stretch through Canada,
  such as one from Alaska, can fail with `no_fuel_plan`.
- The route is for a car, so truck height and weight limits are ignored.
- The public OSRM and Nominatim servers are for light use.
- SQLite, a file cache and Django's development settings suit a demo on one
  server. A deployment needs `DJANGO_SECRET_KEY`, `DJANGO_DEBUG=0`,
  `DJANGO_ALLOWED_HOSTS` and a production web server.

## Future improvements

- Exact station coordinates, and the detour fuel added to the cost.
- A country border check for coordinates.
- Caching "no route" answers and limiting Nominatim to one call per second.
- A self-hosted or paid routing provider with truck profiles.

## Tests

```bash
python manage.py test
```

The tests run offline; OSRM and Nominatim are replaced with fake replies.

## Postman

Import `postman/fuel-route-api.postman_collection.json` and start the server. The
`base_url` variable defaults to `http://127.0.0.1:8000`.
