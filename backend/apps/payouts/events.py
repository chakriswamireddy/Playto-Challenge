import json
import logging

logger = logging.getLogger(__name__)

CHANNEL_PREFIX = 'dashboard'


def publish_dashboard_event(merchant_id: int, event_type: str) -> None:
    """
    Publish a lightweight trigger to the merchant's dashboard Redis channel.
    The SSE view re-fetches a full snapshot from the DB on receipt, so we
    only need the event_type here — no payload duplication.

    Silently no-ops when Redis is unavailable; the SSE fallback (DB polling)
    handles delivery in that case.
    """
    try:
        import redis
        from django.conf import settings

        redis_url = getattr(settings, 'REDIS_URL', getattr(settings, 'CELERY_BROKER_URL', 'redis://localhost:6379/0'))
        r = redis.from_url(redis_url)
        payload = json.dumps({'event_type': event_type})
        r.publish(f'{CHANNEL_PREFIX}.{merchant_id}', payload)
        r.close()
        logger.debug("Published %s event to dashboard.%s", event_type, merchant_id)
    except Exception as exc:
        logger.debug("Dashboard event publish skipped: %s", exc)
