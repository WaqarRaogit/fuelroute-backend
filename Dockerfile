# A local demo image: Django's development server with the stations preloaded.
FROM python:3.12-slim

ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1
WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY . .
# Load the station data while building, so starting the container needs no setup.
RUN python manage.py migrate --noinput && python manage.py load_stations

# Run as an ordinary user. The route cache is the only thing it writes.
RUN useradd --create-home app && mkdir -p .cache && chown -R app .cache
USER app

EXPOSE 8000
CMD ["python", "manage.py", "runserver", "0.0.0.0:8000"]
