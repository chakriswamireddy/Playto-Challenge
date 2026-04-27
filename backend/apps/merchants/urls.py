from django.urls import path
from .views import MerchantListView, MerchantDashboardView, MerchantPayoutsView, MerchantLedgerView
from .sse import merchant_dashboard_stream

urlpatterns = [
    path('', MerchantListView.as_view(), name='merchant-list'),
    path('<int:merchant_id>/dashboard/', MerchantDashboardView.as_view(), name='merchant-dashboard'),
    path('<int:merchant_id>/dashboard/stream/', merchant_dashboard_stream, name='merchant-dashboard-stream'),
    path('<int:merchant_id>/payouts/', MerchantPayoutsView.as_view(), name='merchant-payouts'),
    path('<int:merchant_id>/ledger/', MerchantLedgerView.as_view(), name='merchant-ledger'),
]
