"""
Celery tasks for payout processing and retry handling.

Architecture:
  POST /api/v1/payouts/
      └─► process_payout_task.delay(payout_id, attempt=1)
                └─► simulate_bank_settlement() [outside transaction]
                        70% success  → COMPLETED, ledger finalized
                        20% failure  → FAILED, held funds returned
                        10% hang     → task returns without updating status
                                        retry_stuck_payouts() (every 60s) rescues these
"""
import logging
import random
from datetime import timedelta

from celery import shared_task
from django.conf import settings
from django.db import transaction
from django.utils import timezone

from .models import Payout
from .state_machine import transition
from .events import publish_dashboard_event
from apps.merchants.models import LedgerEntry

logger = logging.getLogger(__name__)


# ── Simulation helper ─────────────────────────────────────────────────────────

def simulate_bank_settlement() -> str:
    """
    Returns 'success', 'failure', or 'hang'.
    Rates controlled by PAYOUT_SUCCESS_RATE / PAYOUT_FAILURE_RATE settings.
    """
    success_rate = getattr(settings, 'PAYOUT_SUCCESS_RATE', 70)
    failure_rate = getattr(settings, 'PAYOUT_FAILURE_RATE', 20)
    roll = random.randint(1, 100)
    if roll <= success_rate:
        return 'success'
    elif roll <= success_rate + failure_rate:
        return 'failure'
    return 'hang'


# ── Core helpers (also used by retry handler) ─────────────────────────────────

def _finalize_success(payout: Payout):
    """
    Called inside transaction.atomic().
    Transition payout to COMPLETED and convert the held debit to settled.
    """
    transition(payout, Payout.Status.COMPLETED)
    payout.completed_at = timezone.now()
    payout.save(update_fields=['status', 'completed_at', 'updated_at'])

    # Flip the entry_type in-place — the negative amount stays, so it
    # permanently reduces available_balance_paise() from now on.
    LedgerEntry.objects.filter(
        payout=payout, entry_type='debit_held'
    ).update(entry_type='debit_settled')

    logger.info("[SUCCESS] Payout %s completed", payout.id)
    publish_dashboard_event(payout.merchant_id, 'payout_completed')


def _finalize_failure(payout: Payout, reason: str):
    """
    Called inside transaction.atomic().
    Transition to FAILED and return the held funds to the merchant balance
    atomically with the state change.
    """
    transition(payout, Payout.Status.FAILED)
    payout.failure_reason = reason
    payout.save(update_fields=['status', 'failure_reason', 'updated_at'])

    # Create a positive 'debit_returned' entry.  This cancels the negative
    # 'debit_held' so that available_balance_paise() (sum of all entries)
    # restores to its pre-hold value.
    LedgerEntry.objects.create(
        merchant=payout.merchant,
        payout=payout,
        amount_paise=payout.amount_paise,   # positive = back to merchant
        entry_type='debit_returned',
        description=f'Funds returned for failed payout {payout.id}: {reason}',
    )

    logger.info("[FAIL] Payout %s failed: %s", payout.id, reason)
    publish_dashboard_event(payout.merchant_id, 'payout_failed')


# ── Main payout processor task ────────────────────────────────────────────────

@shared_task(name='apps.payouts.tasks.process_payout_task')
def process_payout_task(payout_id: str, attempt: int = 1):
    """
    Picks up a PENDING payout, marks it PROCESSING, simulates bank settlement,
    then either completes or fails it.

    The 'hang' case (10%): task exits without updating status.
    retry_stuck_payouts() detects it after PAYOUT_PROCESSING_TIMEOUT_SECONDS
    and re-enqueues or fails it.
    """
    logger.info("[WORKER] Processing payout %s (attempt %d)", payout_id, attempt)

    # Step 1: transition to PROCESSING (under lock)
    with transaction.atomic():
        try:
            payout = Payout.objects.select_for_update().get(id=payout_id)
        except Payout.DoesNotExist:
            logger.warning("[WORKER] Payout %s not found — skipping", payout_id)
            return

        if payout.status in (Payout.Status.COMPLETED, Payout.Status.FAILED):
            logger.info("[WORKER] Payout %s already terminal (%s) — skipping", payout_id, payout.status)
            return

        if payout.status == Payout.Status.PROCESSING:
            # Could be a duplicate delivery from the queue; safe to skip.
            logger.info("[WORKER] Payout %s already processing — skipping", payout_id)
            return

        transition(payout, Payout.Status.PROCESSING)
        payout.attempt_count = attempt
        payout.processing_started_at = timezone.now()
        payout.save(update_fields=['status', 'attempt_count', 'processing_started_at', 'updated_at'])

    # Step 2: simulate the external bank call (outside the transaction so the
    # PROCESSING status is committed and visible before we 'call' the bank).
    outcome = simulate_bank_settlement()
    logger.debug("[WORKER] Payout %s outcome: %s", payout_id, outcome)

    if outcome == 'hang':
        # Deliberately do nothing. The payout stays in PROCESSING.
        # retry_stuck_payouts() will rescue it after the timeout.
        logger.info("[HANG] Payout %s hung — will be retried by scheduler", payout_id)
        return

    # Step 3: finalize (under a fresh lock)
    with transaction.atomic():
        payout = Payout.objects.select_for_update().get(id=payout_id)

        # Guard: another worker or the retry handler may have already resolved this.
        if payout.status in (Payout.Status.COMPLETED, Payout.Status.FAILED):
            logger.info("[WORKER] Payout %s already finalized by another process", payout_id)
            return

        if outcome == 'success':
            _finalize_success(payout)
        else:  # 'failure'
            _finalize_failure(payout, reason='Bank settlement declined')


# ── Periodic retry handler ────────────────────────────────────────────────────

@shared_task(name='apps.payouts.tasks.retry_stuck_payouts')
def retry_stuck_payouts():
    """
    Scheduled every 60 seconds (CELERY_BEAT_SCHEDULE in settings).
    Finds payouts stuck in PROCESSING for longer than
    PAYOUT_PROCESSING_TIMEOUT_SECONDS and either re-enqueues them
    (with exponential backoff) or fails them after PAYOUT_MAX_RETRY_ATTEMPTS.
    """
    timeout_seconds = getattr(settings, 'PAYOUT_PROCESSING_TIMEOUT_SECONDS', 30)
    max_attempts = getattr(settings, 'PAYOUT_MAX_RETRY_ATTEMPTS', 3)

    cutoff = timezone.now() - timedelta(seconds=timeout_seconds)

    stuck = Payout.objects.filter(
        status=Payout.Status.PROCESSING,
        processing_started_at__lt=cutoff,
    )

    rescued = 0
    failed = 0

    for payout in stuck:
        with transaction.atomic():
            locked = Payout.objects.select_for_update().get(id=payout.id)

            # Double-check: might have resolved between the query and the lock.
            if locked.status != Payout.Status.PROCESSING:
                continue

            if locked.attempt_count >= max_attempts:
                _finalize_failure(locked, reason=f'Max retry attempts ({max_attempts}) exceeded')
                logger.warning(
                    "[TIMEOUT] Payout %s exhausted retries — moved to FAILED", locked.id
                )
                failed += 1
            else:
                next_attempt = locked.attempt_count + 1
                # Exponential backoff: 2^attempt seconds, capped at 900 (15 min)
                delay = min(2 ** next_attempt, 900)

                # Reset to PENDING so the worker picks it up fresh.
                locked.status = Payout.Status.PENDING
                locked.save(update_fields=['status', 'updated_at'])

                process_payout_task.apply_async(
                    args=[str(locked.id)],
                    kwargs={'attempt': next_attempt},
                    countdown=delay,
                )
                logger.info(
                    "[RETRY] Payout %s re-queued as attempt %d (delay %ds)",
                    locked.id, next_attempt, delay,
                )
                rescued += 1

    if rescued or failed:
        logger.info(
            "[RETRY HANDLER] rescued=%d failed=%d", rescued, failed
        )
    return {'rescued': rescued, 'failed': failed}
