import logging

from rest_framework.views import APIView
from rest_framework.response import Response
from rest_framework import status

from .models import Merchant, LedgerEntry
from .serializers import MerchantSerializer, LedgerEntrySerializer
from apps.payouts.models import Payout
from apps.payouts.serializers import PayoutSerializer

logger = logging.getLogger(__name__)


class MerchantListView(APIView):
    """GET /api/v1/merchants/"""

    def get(self, request):
        merchants = Merchant.objects.all()
        return Response(MerchantSerializer(merchants, many=True).data)


class MerchantDashboardView(APIView):
    """
    GET /api/v1/merchants/<merchant_id>/dashboard/
    Returns balance snapshot + recent ledger entries + recent payouts.
    """

    def get(self, request, merchant_id):
        try:
            merchant = Merchant.objects.get(id=merchant_id)
        except Merchant.DoesNotExist:
            return Response({'error': 'Merchant not found'}, status=status.HTTP_404_NOT_FOUND)

        recent_entries = (
            merchant.ledger_entries
            .select_related('payout')
            .order_by('-created_at')[:20]
        )
        recent_payouts = (
            merchant.payouts
            .order_by('-created_at')[:20]
        )

        return Response({
            'merchant': MerchantSerializer(merchant).data,
            'available_balance_paise': merchant.available_balance_paise(),
            'held_balance_paise': merchant.held_balance_paise(),
            'recent_entries': LedgerEntrySerializer(recent_entries, many=True).data,
            'recent_payouts': PayoutSerializer(recent_payouts, many=True).data,
        })


class MerchantPayoutsView(APIView):
    """
    GET /api/v1/merchants/<merchant_id>/payouts/?status=<status>&page=<n>
    Paginated payout history for a single merchant.
    """

    def get(self, request, merchant_id):
        try:
            merchant = Merchant.objects.get(id=merchant_id)
        except Merchant.DoesNotExist:
            return Response({'error': 'Merchant not found'}, status=status.HTTP_404_NOT_FOUND)

        qs = merchant.payouts.order_by('-created_at')

        filter_status = request.query_params.get('status')
        if filter_status:
            qs = qs.filter(status=filter_status)

        page_size = 20
        try:
            page = max(1, int(request.query_params.get('page', 1)))
        except (TypeError, ValueError):
            page = 1

        start = (page - 1) * page_size
        total = qs.count()
        results = qs[start: start + page_size]

        return Response({
            'count': total,
            'page': page,
            'page_size': page_size,
            'results': PayoutSerializer(results, many=True).data,
        })


class MerchantLedgerView(APIView):
    """
    GET /api/v1/merchants/<merchant_id>/ledger/?entry_type=<type>&page=<n>
    Paginated ledger history for a single merchant.
    """

    def get(self, request, merchant_id):
        try:
            merchant = Merchant.objects.get(id=merchant_id)
        except Merchant.DoesNotExist:
            return Response({'error': 'Merchant not found'}, status=status.HTTP_404_NOT_FOUND)

        qs = merchant.ledger_entries.select_related('payout').order_by('-created_at')

        entry_type = request.query_params.get('entry_type')
        if entry_type:
            qs = qs.filter(entry_type=entry_type)

        page_size = 20
        try:
            page = max(1, int(request.query_params.get('page', 1)))
        except (TypeError, ValueError):
            page = 1

        start = (page - 1) * page_size
        total = qs.count()
        results = qs[start: start + page_size]

        return Response({
            'count': total,
            'page': page,
            'page_size': page_size,
            'available_balance_paise': merchant.available_balance_paise(),
            'held_balance_paise': merchant.held_balance_paise(),
            'results': LedgerEntrySerializer(results, many=True).data,
        })
