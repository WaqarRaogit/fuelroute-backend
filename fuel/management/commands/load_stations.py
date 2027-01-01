"""Load the fuel price CSV:  python manage.py load_stations"""

import csv
from collections import defaultdict
from statistics import median

from django.conf import settings
from django.core.management.base import BaseCommand
from django.db import transaction

from fuel.models import FuelStation
from fuel.services import places
from fuel.services.geo import miles_between

# A city whose ZIP codes are further apart than this may be two different towns.
SPREAD_WARNING_MILES = 25


class Command(BaseCommand):
    help = "Clean the fuel price CSV, add city positions and save the stations."

    def add_arguments(self, parser):
        parser.add_argument("--csv", default=settings.FUEL_PRICES_CSV)

    def handle(self, *args, **options):
        # 1. Read the file, trim the text and keep US rows only.
        with open(options["csv"], newline="", encoding="utf-8-sig") as file:
            rows = [
                {column: value.strip() for column, value in row.items()}
                for row in csv.DictReader(file)
            ]
        us_rows = [row for row in rows if row["State"] in places.STATE_CODES]

        # 2. Some stations are listed several times. Group them by ID.
        grouped = defaultdict(list)
        for row in us_rows:
            grouped[int(row["OPIS Truckstop ID"])].append(row)

        # 3. Build one station per ID, with the median price and city position.
        stations, unmatched, spread_out = [], [], set()
        for opis_id, group in grouped.items():
            row = group[0]
            city, state = row["City"], row["State"]
            position = places.find_city(city, state)
            if position is None:
                unmatched.append(f"{city}, {state}")
                continue
            if any(
                miles_between(*position, *point) > SPREAD_WARNING_MILES
                for point in places.city_points(city, state)
            ):
                spread_out.add(f"{city}, {state}")
            stations.append(
                FuelStation(
                    opis_id=opis_id,
                    name=row["Truckstop Name"],
                    address=row["Address"],
                    city=city,
                    state=state,
                    price=median(float(r["Retail Price"]) for r in group),
                    latitude=position[0],
                    longitude=position[1],
                )
            )

        # 4. Replace the old stations. If anything fails, the old data stays.
        with transaction.atomic():
            FuelStation.objects.all().delete()
            FuelStation.objects.bulk_create(stations, batch_size=1000)

        self.stdout.write(f"Rows in the file:        {len(rows)}")
        self.stdout.write(f"Rows outside the USA:    {len(rows) - len(us_rows)}")
        self.stdout.write(f"Stations saved:          {len(stations)}")
        self.stdout.write(f"Stations with no match:  {len(unmatched)}")
        for place in sorted(set(unmatched)):
            self.stdout.write(f"  {place}")
        self.stdout.write(
            f"Cities to double-check:  {len(spread_out)} "
            f"(ZIP codes more than {SPREAD_WARNING_MILES} miles from the middle)"
        )
        for place in sorted(spread_out):
            self.stdout.write(f"  {place}")
