# Fuel route API

A Django API that takes a start and finish location in the USA and returns the
driving route, cost-effective fuel stops and the total money spent on fuel.

The vehicle has a 500 mile range and does 10 miles per gallon. Prices come from
the supplied CSV file.

## Run it

Needs Python 3.12 or later.

```bash
python -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate
pip install -r requirements.txt
python manage.py migrate
python manage.py load_stations     # reads data/*.csv, takes a few seconds
python manage.py runserver
```

No API key is needed.

```bash
python manage.py test              # runs offline
```

## Use it

```
GET /api/route/?start=Chicago, IL&finish=Dallas, TX
GET /map/?start=Chicago, IL&finish=Dallas, TX
```

`start` and `finish` accept:

| Form | Example | Outside calls to find it |
| --- | --- | --- |
| City and state | `Chicago, IL` | 0 |
| ZIP code | `60601` | 0 |
| Latitude and longitude | `41.88,-87.63` | 0 |
| Street address | `350 5th Ave, New York, NY 10118` | 1 |

Routing adds one call. A repeated trip is served from the cache with none.
`meta.external_api_calls` in the response shows the count.

The response contains `fuel_stops` (with price, gallons, cost, `route_mile` and
`distance_from_route_miles`), `total_gallons`, `total_fuel_cost`, the `route` as
GeoJSON and a `map_url`. The Postman collection is in `postman/`.

| Status | Error code | Meaning |
| --- | --- | --- |
| 400 | `invalid_input`, `location_not_found` | Missing, unknown or non-US location |
| 422 | `no_route`, `no_fuel_plan` | No road route, or no station within range |
| 502 | `external_service_error` | OSRM or Nominatim failed |
| 503 | `stations_not_loaded` | `load_stations` has not been run |
| 504 | `external_service_timeout` | OSRM or Nominatim took more than 15 seconds |

## How it works

1. `services/locations.py` turns the two inputs into coordinates.
2. `services/routing.py` gets the route from OSRM and caches it.
3. `services/stations.py` finds the stations near the route.
4. `services/optimizer.py` chooses where to stop and how much to buy.
5. `services/planner.py` runs those steps and builds the response.

Stations are loaded once by `management/commands/load_stations.py` and kept in
memory, so restart the server after loading new prices.

### The optimizer

**Where to stop.** Moving from start to finish, it keeps the cheapest cost for
every possible tank level. At each station it compares buying with not buying, so
it can fill up where fuel is cheap and buy less, or nothing, further on.

**How much to buy.** At each chosen stop: if a cheaper stop is within range, buy
just enough to reach it. Otherwise fill up, or buy just enough to finish.

**Stop inconvenience cost.** Each stop adds $5 (`STOP_INCONVENIENCE_COST` in
settings) while comparing plans, to avoid stopping for a tiny saving. It is used
only for optimization. **`total_fuel_cost` contains actual fuel cost only.** Set
it to 0 for the lowest possible fuel bill with more stops.

### Routing provider

OSRM is used because it needs no key. To add OpenRouteService, write a function in
`services/routing.py` that returns the same three values as `fetch_from_osrm()`
and set `PROVIDER` to it.

## Assumptions

- The trip pays for every gallon it burns: the tank starts empty, and the first
  fill is at the cheapest station within 25 miles of the start (or the nearest
  one if there is none). It counts as mile 0.
- The vehicle may use its full range and arrive with an empty tank.
- The short drive from the route to a station is reported but not costed.
- Prices are US dollars per gallon. A station listed several times gets the
  median of its prices.
- Canadian rows in the file are ignored.

## Limitations and trade-offs

- **Station coordinates are city-level approximations, not exact station
  locations.** The CSV has none, and many addresses are highway exits that free
  geocoders handle poorly. `distance_from_route_miles` is measured to the city.
- A few town names occur twice in one state. `load_stations` lists cities whose
  ZIP codes are far apart so they can be checked.
- Stations within 10 miles of the route are used, widening to 25 if needed.
- The route is calculated for a car, so truck height and weight limits are ignored.
- The public OSRM and Nominatim servers are for light use. A production service
  would host its own or use a paid provider.
- SQLite and a file cache keep setup simple and suit a single server.
