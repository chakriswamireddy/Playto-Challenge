import logging
from django.core.exceptions import ValidationError
from .models import Payout

logger = logging.getLogger(__name__)


def transition(payout: Payout, new_status: str) -> Payout:
    """
    Enforce valid state transitions defined in Payout.VALID_TRANSITIONS.
    Raises ValidationError for any illegal move (e.g. completed -> pending).
    Must always be called inside a transaction.atomic() block so a failed
    transition rolls back any partial work done in the same transaction.
    """
    allowed = Payout.VALID_TRANSITIONS.get(payout.status, [])
    if new_status not in allowed:
        raise ValidationError(
            f"Illegal payout state transition: {payout.status} -> {new_status}. "
            f"Allowed from '{payout.status}': {allowed or ['none (terminal state)']}"
        )
    logger.debug("Payout %s: %s -> %s", payout.id, payout.status, new_status)
    payout.status = new_status
    return payout
