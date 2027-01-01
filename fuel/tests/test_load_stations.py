"""Tests for the CSV loader, using small made-up files."""

import tempfile
from io import StringIO
from pathlib import Path

from django.core.management import CommandError, call_command
from django.test import TestCase

from fuel.models import FuelStation

HEADER = "OPIS Truckstop ID,Truckstop Name,Address,City,State,Rack ID,Retail Price\n"


class LoadStationsTests(TestCase):
    def load(self, *rows):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "prices.csv"
            path.write_text(HEADER + "\n".join(rows), encoding="utf-8")
            output = StringIO()
            call_command("load_stations", csv=path, stdout=output)
        return output.getvalue()

    def test_duplicate_ids_become_one_station_with_the_median_price(self):
        self.load(
            "5,A,I-80,Chicago,IL,1,3.00",
            "5,A again,I-80,Chicago,IL,1,3.10",
            "5,A third,I-80,Chicago,IL,1,9.00",
        )
        self.assertEqual(FuelStation.objects.get().price, 3.10)

    def test_canadian_rows_are_removed(self):
        self.load("1,A,I-80,Chicago,IL,1,3.00", "2,B,HWY 1,Toronto,ON,1,3.00")
        self.assertEqual(
            list(FuelStation.objects.values_list("opis_id", flat=True)), [1]
        )

    def test_extra_spaces_are_removed(self):
        self.load("1,A,I-80,  Big    Cabin  , OK ,1, 3.00 ")
        station = FuelStation.objects.get()
        self.assertEqual((station.city, station.state), ("Big Cabin", "OK"))

    def test_rows_with_a_bad_price_or_id_are_skipped(self):
        output = self.load(
            "1,Good,I-80,Chicago,IL,1,3.00",
            "2,Empty,I-80,Chicago,IL,1,",
            "3,Text,I-80,Chicago,IL,1,N/A",
            "4,Zero,I-80,Chicago,IL,1,0",
            "5,Negative,I-80,Chicago,IL,1,-2",
            "6,Not a number,I-80,Chicago,IL,1,nan",
            "x,Bad ID,I-80,Chicago,IL,1,3.00",
            "7,Short row,I-80,Chicago,IL",
        )
        self.assertEqual(
            list(FuelStation.objects.values_list("opis_id", flat=True)), [1]
        )
        self.assertIn("Rows with a bad ID or price: 7", output)

    def test_a_file_with_no_usable_rows_keeps_the_old_stations(self):
        self.load("1,A,I-80,Chicago,IL,1,3.00")
        with self.assertRaises(CommandError):
            self.load("2,B,I-80,Chicago,IL,1,N/A")
        self.assertEqual(FuelStation.objects.get().opis_id, 1)
