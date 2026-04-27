from django.urls import path
from .views import PayoutCreateView, PayoutDetailView, PayoutListView

urlpatterns = [
    path('', PayoutCreateView.as_view(), name='payout-create'),
    path('list/', PayoutListView.as_view(), name='payout-list'),
    path('<uuid:pk>/', PayoutDetailView.as_view(), name='payout-detail'),
]
