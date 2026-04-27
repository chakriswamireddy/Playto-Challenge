"""
Shared fixtures for the test suite.
"""
import pytest
from django.test import Client

from apps.merchants.models import Merchant, LedgerEntry


@pytest.fixture
def client():
    return Client()


@pytest.fixture
def merchant_with_balance(db):
    """Merchant seeded with 10,000 paise (100 INR)."""
    m = Merchant.objects.create(name='Test Merchant', email='test@test.com')
    LedgerEntry.objects.create(
        merchant=m,
        amount_paise=10_000,
        entry_type='credit',
        description='Test credit',
    )
    return m


@pytest.fixture
def rich_merchant(db):
    """Merchant with 50,000 paise for idempotency tests."""
    m = Merchant.objects.create(name='Idem Merchant', email='idem@test.com')
    LedgerEntry.objects.create(
        merchant=m,
        amount_paise=50_000,
        entry_type='credit',
        description='Test credit',
    )
    return m
