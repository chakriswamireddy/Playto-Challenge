import logging

from django.db import transaction
from django.db.models import Sum
from rest_framework.views import APIView
from rest_framework.response import Response
from rest_framework import status

from apps.merchants.models import Merchant, LedgerEntry
from .models import Payout
from .serializers import PayoutCreateSerializer, PayoutSerializer
from .idempotency import get_or_create_idempotency_record
from .events import publish_dashboard_event

logger = logging.getLogger(__name__)


class PayoutCreateView(APIView):
    """
    GET  /api/v1/payouts/        — list payouts
    POST /api/v1/payouts/        — create payout (requires Idempotency-Key header)
    """

    def get(self, request):
        return PayoutListView().get(request)

    def post(self, request):
        idempotency_key = request.headers.get('Idempotency-Key', '').strip()
        if not idempotency_key:
            return Response(
                {'error': 'Idempotency-Key header is required'},
                status=status.HTTP_400_BAD_REQUEST,
            )

        # ── Input validation ──────────────────────────────────────────────────
        input_serializer = PayoutCreateSerializer(data=request.data)
        if not input_serializer.is_valid():
            return Response(input_serializer.errors, status=status.HTTP_400_BAD_REQUEST)

        validated = input_serializer.validated_data
        merchant_id = validated['merchant_id']
        amount_paise = validated['amount_paise']
        bank_account_id = validated['bank_account_id']

        try:
            merchant = Merchant.objects.get(id=merchant_id)
        except Merchant.DoesNotExist:
            return Response({'error': 'Merchant not found'}, status=status.HTTP_404_NOT_FOUND)

        # ── Idempotency check ─────────────────────────────────────────────────
        # Only hash the fields that define payout identity (not merchant_id,
        # which is already part of the idempotency key scope).
        request_body = {
            'amount_paise': amount_paise,
            'bank_account_id': bank_account_id,
        }

        # ── Idempotency check + payout creation (single try/except) ─────────────
        # get_or_create_idempotency_record is inside the try block so that
        # transient errors (e.g. SQLite lock retries exhausted) return 500
        # rather than being re-raised to the test client as raw exceptions.
        try:
            idem_record, is_new = get_or_create_idempotency_record(
                idempotency_key, merchant, request_body
            )

            if not is_new:
                logger.info(
                    "Duplicate idempotency key %s for merchant %s — returning cached %d",
                    idempotency_key[:12], merchant.id, idem_record.response_status,
                )
                return Response(idem_record.response_body, status=idem_record.response_status)

            with transaction.atomic():
                # Row-level lock on the merchant row.
                # A concurrent request with a different idempotency key will
                # block here until this transaction commits, then re-read the
                # ledger (which now includes our debit_held entry).
                # This makes check-then-deduct atomic at the DB level.
                locked_merchant = (
                    Merchant.objects.select_for_update().get(id=merchant.id)
                )

                # Sum ALL entry types (including debit_held, which is negative).
                # The plan's formula (credit + settled + returned only) wrongly
                # excludes debit_held, so a second concurrent request would see
                # the same pre-hold balance and both payouts would go through.
                available = (
                    LedgerEntry.objects
                    .filter(merchant=locked_merchant)
                    .aggregate(total=Sum('amount_paise'))
                )['total'] or 0

                if amount_paise > available:
                    resp_body = {
                        'error': 'Insufficient balance',
                        'available_paise': available,
                        'requested_paise': amount_paise,
                    }
                    idem_record.response_body = resp_body
                    idem_record.response_status = status.HTTP_400_BAD_REQUEST
                    idem_record.save(update_fields=['response_body', 'response_status'])
                    return Response(resp_body, status=status.HTTP_400_BAD_REQUEST)

                payout = Payout.objects.create(
                    merchant=locked_merchant,
                    amount_paise=amount_paise,
                    bank_account_id=bank_account_id,
                    status=Payout.Status.PENDING,
                )

                # Hold funds: a negative debit entry that immediately reduces
                # the available balance visible to concurrent requests.
                LedgerEntry.objects.create(
                    merchant=locked_merchant,
                    payout=payout,
                    amount_paise=-amount_paise,
                    entry_type='debit_held',
                    description=f'Funds held for payout {payout.id}',
                )

                # Persist the response before commit so re-plays are consistent.
                resp_body = PayoutSerializer(payout).data
                idem_record.payout = payout
                idem_record.response_body = resp_body
                idem_record.response_status = status.HTTP_201_CREATED
                idem_record.save(update_fields=['payout', 'response_body', 'response_status'])

            # Enqueue outside the transaction so the worker never races to pick
            # up a payout whose DB row hasn't committed yet.
            _enqueue_payout(str(payout.id))
            publish_dashboard_event(merchant.id, 'payout_created')

            logger.info(
                "Payout %s created for merchant %s amount %dp",
                payout.id, merchant.name, amount_paise,
            )
            return Response(resp_body, status=status.HTTP_201_CREATED)

        except Exception as exc:
            # Clean up the idempotency record so the client can safely retry.
            try:
                idem_record.delete()
            except Exception:
                pass
            logger.exception("Payout creation failed for merchant %s: %s", merchant.id, exc)
            return Response({'error': 'Internal server error'}, status=status.HTTP_500_INTERNAL_SERVER_ERROR)


class PayoutDetailView(APIView):
    """GET /api/v1/payouts/<uuid:pk>/"""

    def get(self, request, pk):
        try:
            payout = Payout.objects.select_related('merchant').get(id=pk)
        except Payout.DoesNotExist:
            return Response({'error': 'Payout not found'}, status=status.HTTP_404_NOT_FOUND)
        return Response(PayoutSerializer(payout).data)


class PayoutListView(APIView):
    """GET /api/v1/payouts/?merchant_id=<id>&status=<status>"""

    def get(self, request):
        qs = Payout.objects.select_related('merchant').all()

        merchant_id = request.query_params.get('merchant_id')
        if merchant_id:
            qs = qs.filter(merchant_id=merchant_id)

        filter_status = request.query_params.get('status')
        if filter_status:
            qs = qs.filter(status=filter_status)

        # Manual pagination (keeps response consistent without DRF paginator wrapping)
        page_size = 20
        try:
            page = max(1, int(request.query_params.get('page', 1)))
        except (TypeError, ValueError):
            page = 1

        start = (page - 1) * page_size
        end = start + page_size
        total = qs.count()
        results = qs[start:end]

        return Response({
            'count': total,
            'page': page,
            'page_size': page_size,
            'results': PayoutSerializer(results, many=True).data,
        })


def _enqueue_payout(payout_id: str):
    """Fire-and-forget: send payout_id to Celery worker."""
    try:
        from apps.payouts.tasks import process_payout_task
        process_payout_task.delay(payout_id, attempt=1)
        logger.debug("Enqueued payout %s", payout_id)
    except Exception as exc:
        # If Celery/Redis is down, log the error. The periodic retry_stuck_payouts
        # task will rescue any payout that never reaches 'processing'.
        logger.error("Failed to enqueue payout %s: %s", payout_id, exc)
