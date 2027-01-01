from django.db import models


class FuelStation(models.Model):
    """
    One US truck stop from the price file.

    latitude and longitude are the position of the station's CITY. They are an
    approximation, not the exact location of the station.
    """

    opis_id = models.PositiveIntegerField(unique=True)
    name = models.CharField(max_length=200)
    address = models.CharField(max_length=200)
    city = models.CharField(max_length=100)
    state = models.CharField(max_length=2)
    price = models.FloatField(help_text="Retail price in US dollars per gallon")
    latitude = models.FloatField()
    longitude = models.FloatField()

    def __str__(self):
        return f"{self.name}, {self.city}, {self.state}"
