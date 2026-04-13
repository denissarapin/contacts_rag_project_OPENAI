import logging

import requests
from celery import shared_task

logger = logging.getLogger(__name__)


@shared_task
def refresh_weather_for_all_cities() -> None:
    from .models import Contact
    from .services import get_current_weather_for_city

    cities = (
        Contact.objects.exclude(city__isnull=True)
        .exclude(city="")
        .values_list("city", flat=True)
        .distinct()
    )
    for city in cities:
        c = (city or "").strip()
        if not c:
            continue
        try:
            get_current_weather_for_city(c)
        except requests.HTTPError as exc:
            if exc.response is not None and exc.response.status_code == 429:
                logger.warning("Weather/Nominatim 429 while refreshing %r", c)
            else:
                logger.warning("Weather HTTP error for %r: %s", c, exc)
        except requests.RequestException as exc:
            logger.warning("Weather request failed for %r: %s", c, exc)


@shared_task
def index_contact_embedding(contact_id: int) -> None:
    from .ai.embeddings import embed_texts
    from .models import Contact

    try:
        c = Contact.objects.get(pk=contact_id)
    except Contact.DoesNotExist:
        return
    text = (c.search_document or "").strip()
    if not text:
        return
    try:
        vec = embed_texts([text], embedding_kind="document")[0]
    except Exception as exc:
        logger.warning("index_contact_embedding %s: %s", contact_id, exc)
        return
    Contact.objects.filter(pk=contact_id).update(embedding=vec)


@shared_task(bind=True)
def prefetch_weather_cities(self, city_names: list[str]) -> None:
    from .services import get_current_weather_for_city, weather_cache_has_entry

    for city in city_names:
        if weather_cache_has_entry(city):
            continue
        try:
            get_current_weather_for_city(city)
        except requests.HTTPError as exc:
            if exc.response is not None and exc.response.status_code == 429:
                logger.warning("Nominatim 429 for %r, retry batch in 30s", city)
                raise self.retry(countdown=30, max_retries=20)
            raise
