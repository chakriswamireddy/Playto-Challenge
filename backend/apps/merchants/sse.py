"""
Server-Sent Events for the merchant dashboard.

GET /api/v1/merchants/<merchant_id>/dashboard/stream/

Event flow:
  1. Client connects → immediate full snapshot sent as 'dashboard' event.
  2. When a payout is created/completed/failed, the Celery task (or view)
     publishes a tiny trigger to Redis channel 'dashboard.<merchant_id>'.
  3. This view re-fetches a fresh snapshot and pushes it to the client.
  4. Heartbeats every SSE_HEARTBEAT_INTERVAL seconds keep the connection
     alive through proxies and load balancers.

Fallback: if Redis is unavailable the view polls the DB every 5 seconds
and pushes a snapshot whenever the payout count or ledger count changes.

WSGI note: each connected client ties one Django worker thread for the
lifetime of the connection. For high concurrency, run gunicorn with gevent
workers or switch to ASGI (Django Channels).
"""
import json
import logging
import time

from django.conf import settings
from django.http import JsonResponse, StreamingHttpResponse
from django.utils import timezone

from apps.payouts.models import Payout
from apps.payouts.serializers import PayoutSerializer
from .models import Merchant, LedgerEntry
from .serializers import LedgerEntrySerializer, MerchantSerializer

logger = logging.getLogger(__name__)

_HEARTBEAT_INTERVAL = getattr(settings, 'SSE_HEARTBEAT_INTERVAL', 15)
_POLL_INTERVAL = 5  # seconds between DB polls in fallback mode


# ── Shared helpers ────────────────────────────────────────────────────────────

def _build_snapshot(merchant: Merchant) -> dict:
    recent_entries = (
        merchant.ledger_entries
        .select_related('payout')
        .order_by('-created_at')[:20]
    )
    recent_payouts = merchant.payouts.order_by('-created_at')[:20]
    return {
        'merchant': MerchantSerializer(merchant).data,
        'available_balance_paise': merchant.available_balance_paise(),
        'held_balance_paise': merchant.held_balance_paise(),
        'recent_entries': LedgerEntrySerializer(recent_entries, many=True).data,
        'recent_payouts': PayoutSerializer(recent_payouts, many=True).data,
    }


def _sse(event_type: str, data: dict) -> str:
    return f"event: {event_type}\ndata: {json.dumps(data)}\n\n"


# ── Redis pub/sub stream ──────────────────────────────────────────────────────

def _stream_redis(merchant: Merchant):
    import redis as redis_lib

    redis_url = getattr(settings, 'REDIS_URL', getattr(settings, 'CELERY_BROKER_URL', 'redis://localhost:6379/0'))
    r = redis_lib.from_url(redis_url)
    pubsub = r.pubsub(ignore_subscribe_messages=True)
    channel = f"dashboard.{merchant.id}"
    pubsub.subscribe(channel)

    yield _sse('dashboard', {**_build_snapshot(merchant), 'event_type': 'initial'})

    last_heartbeat = time.monotonic()

    try:
        while True:
            now = time.monotonic()
            if now - last_heartbeat >= _HEARTBEAT_INTERVAL:
                yield _sse('heartbeat', {'ts': timezone.now().isoformat()})
                last_heartbeat = now

            # get_message blocks up to 1 s then returns None — keeps the
            # heartbeat timer accurate without spinning.
            message = pubsub.get_message(timeout=1.0)
            if message and message['type'] == 'message':
                try:
                    event_type = json.loads(message['data']).get('event_type', 'update')
                except (json.JSONDecodeError, TypeError):
                    event_type = 'update'

                merchant.refresh_from_db()
                yield _sse('dashboard', {**_build_snapshot(merchant), 'event_type': event_type})
    finally:
        pubsub.unsubscribe(channel)
        pubsub.close()
        r.close()


# ── DB-poll fallback stream ───────────────────────────────────────────────────

def _stream_poll(merchant: Merchant):
    yield _sse('dashboard', {**_build_snapshot(merchant), 'event_type': 'initial'})

    last_heartbeat = time.monotonic()
    last_payout_count = merchant.payouts.count()
    last_entry_count = merchant.ledger_entries.count()

    while True:
        time.sleep(_POLL_INTERVAL)
        now = time.monotonic()

        if now - last_heartbeat >= _HEARTBEAT_INTERVAL:
            yield _sse('heartbeat', {'ts': timezone.now().isoformat()})
            last_heartbeat = now

        merchant.refresh_from_db()
        new_payout_count = merchant.payouts.count()
        new_entry_count = merchant.ledger_entries.count()

        if new_payout_count != last_payout_count or new_entry_count != last_entry_count:
            last_payout_count = new_payout_count
            last_entry_count = new_entry_count
            yield _sse('dashboard', {**_build_snapshot(merchant), 'event_type': 'update'})


# ── View ──────────────────────────────────────────────────────────────────────

def merchant_dashboard_stream(request, merchant_id):
    """
    GET /api/v1/merchants/<merchant_id>/dashboard/stream/

    Returns an infinite Server-Sent Events stream.  Connect with:
        const es = new EventSource('/api/v1/merchants/1/dashboard/stream/');
        es.addEventListener('dashboard', e => console.log(JSON.parse(e.data)));
        es.addEventListener('heartbeat', e => console.log('ping', e.data));
    """
    try:
        merchant = Merchant.objects.get(id=merchant_id)
    except Merchant.DoesNotExist:
        return JsonResponse({'error': 'Merchant not found'}, status=404)

    # Pick Redis pub/sub when Redis is reachable, fall back to DB polling.
    try:
        import redis as redis_lib
        redis_url = getattr(settings, 'REDIS_URL', getattr(settings, 'CELERY_BROKER_URL', 'redis://localhost:6379/0'))
        probe = redis_lib.from_url(redis_url)
        probe.ping()
        probe.close()
        stream = _stream_redis(merchant)
        logger.debug("SSE: using Redis pub/sub for merchant %s", merchant_id)
    except Exception:
        logger.info("SSE: Redis unavailable — using DB-poll fallback for merchant %s", merchant_id)
        stream = _stream_poll(merchant)

    response = StreamingHttpResponse(stream, content_type='text/event-stream; charset=utf-8')
    response['Cache-Control'] = 'no-cache'
    response['X-Accel-Buffering'] = 'no'   # disable Nginx/proxy buffering
    return response
