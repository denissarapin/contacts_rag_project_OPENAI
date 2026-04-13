import os
import threading
import time

import requests
from django.conf import settings
from django.core.cache import cache
from django.utils import timezone
from dotenv import load_dotenv

load_dotenv()

NOMINATIM_URL = "https://nominatim.openstreetmap.org/search"
OPEN_METEO_URL = "https://api.open-meteo.com/v1/forecast"

_nominatim_lock = threading.Lock()
_nominatim_last_ts = 0.0


def _weather_display_ttl() -> int:
    return int(getattr(settings, "WEATHER_DISPLAY_CACHE_TTL", 60 * 60 * 24 * 7))


def _weather_negative_ttl() -> int:
    return int(getattr(settings, "WEATHER_NEGATIVE_CACHE_TTL", 600))


def _display_cache_key(normalized_city_lower: str) -> str:
    return f"weather:display:{normalized_city_lower}"


def _negative_cache_key(normalized_city_lower: str) -> str:
    return f"weather:negative:{normalized_city_lower}"


def _nominatim_min_interval() -> float:
    return float(os.getenv("NOMINATIM_MIN_INTERVAL_SEC", "2.5"))


def _nominatim_get(params: dict, headers: dict, timeout: int):
    global _nominatim_last_ts
    interval = _nominatim_min_interval()
    with _nominatim_lock:
        now = time.monotonic()
        wait = _nominatim_last_ts + interval - now
        if wait > 0:
            time.sleep(wait)
        response = requests.get(NOMINATIM_URL, params=params, headers=headers, timeout=timeout)
        _nominatim_last_ts = time.monotonic()
    return response


def get_city_coordinates(city_name: str):
    normalized_city = (city_name or "").strip()
    if not normalized_city:
        return None

    cache_key = f"city_coords:{normalized_city.lower()}"
    if cache.has_key(cache_key):
        return cache.get(cache_key)

    response = _nominatim_get(
        {"q": normalized_city, "format": "json", "limit": 1},
        {"User-Agent": "contacts-django-app/1.0"},
        10,
    )
    response.raise_for_status()
    data = response.json()
    if not data:
        cache.set(cache_key, None, 60 * 60 * 24)
        return None

    coords = {"lat": float(data[0]["lat"]), "lon": float(data[0]["lon"])}
    cache.set(cache_key, coords, 60 * 60 * 24 * 30)
    return coords


def _store_successful_weather(normalized_lower: str, weather_payload: dict) -> dict:
    payload = {
        **weather_payload,
        "updated_at": timezone.now().isoformat(),
    }
    cache.set(
        _display_cache_key(normalized_lower),
        payload,
        _weather_display_ttl(),
    )
    cache.delete(_negative_cache_key(normalized_lower))
    return payload


def get_current_weather_for_city(city_name: str):
    normalized_city = (city_name or "").strip()
    if not normalized_city:
        return None

    nk = normalized_city.lower()
    neg_key = _negative_cache_key(nk)

    coords = get_city_coordinates(normalized_city)
    if not coords:
        cache.set(neg_key, 1, _weather_negative_ttl())
        return None

    response = requests.get(
        OPEN_METEO_URL,
        params={
            "latitude": coords["lat"],
            "longitude": coords["lon"],
            "current_weather": "true",
            "hourly": "relativehumidity_2m",
            "forecast_days": 1,
        },
        timeout=10,
    )
    response.raise_for_status()
    data = response.json()

    current_weather = data.get("current_weather") or {}
    temperature = current_weather.get("temperature")
    windspeed = current_weather.get("windspeed")

    humidity = None
    hourly = data.get("hourly") or {}
    humidity_list = hourly.get("relativehumidity_2m") or []
    if humidity_list:
        humidity = humidity_list[0]

    weather_payload = {
        "temperature": temperature,
        "humidity": humidity,
        "windspeed": windspeed,
    }
    return _store_successful_weather(nk, weather_payload)


def peek_cached_weather_for_city(city_name: str):
    normalized_city = (city_name or "").strip()
    if not normalized_city:
        return None
    return cache.get(_display_cache_key(normalized_city.lower()))


def weather_cache_has_entry(city_name: str) -> bool:
    normalized_city = (city_name or "").strip()
    if not normalized_city:
        return True
    nk = normalized_city.lower()
    return cache.has_key(_display_cache_key(nk)) or cache.has_key(_negative_cache_key(nk))
