import hashlib
import json
import logging
import time
from datetime import timedelta

from django.conf import settings
from django.db import transaction
from django.db.utils import OperationalError
from django.utils import timezone

from .models import IdempotencyKey

logger = logging.getLogger(__name__)

_LOCK_RETRY_ATTEMPTS = 6
_LOCK_RETRY_BASE_DELAY = 0.05   # seconds; doubles each attempt (50ms → 1.6s)


def _hash_body(body: dict) -> str:
    return hashlib.sha256(
        json.dumps(body, sort_keys=True).encode()
    ).hexdigest()


def get_or_create_idempotency_record(key: str, merchant, request_body: dict):
    """
    Returns (IdempotencyKey, is_new: bool).

    Concurrency contract:
      - Uses SELECT FOR UPDATE inside an atomic block.
      - If two requests race with the same key, the second blocks on the DB
        lock until the first transaction commits.  When it proceeds, it finds
        the already-committed record and returns is_new=False → caller serves
        the cached response without doing any work.
      - If the first request fails and deletes the record, the second will
        create a fresh one (is_new=True) and retry normally.

    SQLite note:
      SQLite serialises all writes at the file level.  When two threads hit
      this function simultaneously it raises OperationalError('database table
      is locked') on one of them.  We retry with exponential back-off so the
      losing thread simply waits for the winner to commit and then proceeds
      normally.  On PostgreSQL this retry path never fires because the DB
      blocks the writer at the row level until the lock is released.
    """
    request_hash = _hash_body(request_body)
    ttl_hours = getattr(settings, 'IDEMPOTENCY_KEY_TTL_HOURS', 24)

    for attempt in range(_LOCK_RETRY_ATTEMPTS):
        try:
            with transaction.atomic():
                try:
                    record = (
                        IdempotencyKey.objects
                        .select_for_update()
                        .get(key=key, merchant=merchant)
                    )
                    if record.is_expired():
                        logger.info("Idempotency key %s expired — treating as new", key[:12])
                        record.delete()
                        raise IdempotencyKey.DoesNotExist
                    return record, False

                except IdempotencyKey.DoesNotExist:
                    record = IdempotencyKey.objects.create(
                        key=key,
                        merchant=merchant,
                        request_hash=request_hash,
                        response_body={},
                        response_status=0,
                        expires_at=timezone.now() + timedelta(hours=ttl_hours),
                    )
                    return record, True

        except OperationalError as exc:
            if 'database table is locked' in str(exc) and attempt < _LOCK_RETRY_ATTEMPTS - 1:
                delay = _LOCK_RETRY_BASE_DELAY * (2 ** attempt)
                logger.debug(
                    "Idempotency lock contention (attempt %d/%d) — retrying in %.2fs",
                    attempt + 1, _LOCK_RETRY_ATTEMPTS, delay,
                )
                time.sleep(delay)
                continue
            raise   # re-raise after exhausting retries or non-lock errors
