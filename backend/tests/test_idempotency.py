"""
Idempotency tests.

Guarantees verified:
  1. Same key + same merchant = same payout returned, no duplicate row.
  2. Same key + different merchants = independent payouts (key scoped per merchant).
  3. Different keys = different payouts.
  4. Missing key header = 400 immediately.
  5. State machine: illegal transitions are blocked.
  6. Payout processor: success path finalizes ledger correctly.
  7. Payout processor: failure path returns funds atomically.
"""
import pytest
from django.test import Client
from django.core.exceptions import ValidationError

from apps.merchants.models import Merchant, LedgerEntry
from apps.payouts.models import Payout
from apps.payouts.state_machine import transition
from apps.payouts.tasks import _finalize_success, _finalize_failure, simulate_bank_settlement


# ── Idempotency endpoint tests ────────────────────────────────────────────────

@pytest.mark.django_db(transaction=True)
class TestIdempotency:

    def setup_method(self):
        self.merchant = Merchant.objects.create(name='Idem Merchant', email='idem@test.com')
        LedgerEntry.objects.create(
            merchant=self.merchant, amount_paise=50_000,
            entry_type='credit', description='Test credit',
        )
        self.client = Client()

    def _payout(self, key, merchant=None, amount=10_000):
        m = merchant or self.merchant
        return self.client.post(
            '/api/v1/payouts/',
            data={'merchant_id': m.id, 'amount_paise': amount, 'bank_account_id': 'SBI0001234'},
            content_type='application/json',
            headers={'Idempotency-Key': key},
        )

    def test_same_key_returns_same_payout(self):
        r1 = self._payout('same-key-123')
        r2 = self._payout('same-key-123')

        assert r1.status_code == 201
        assert r2.status_code == 201
        assert r1.json()['id'] == r2.json()['id'], "Duplicate request must return same payout ID"
        assert Payout.objects.filter(merchant=self.merchant).count() == 1

    def test_different_keys_create_different_payouts(self):
        r1 = self._payout('key-aaa')
        r2 = self._payout('key-bbb')

        assert r1.status_code == 201
        assert r2.status_code == 201
        assert r1.json()['id'] != r2.json()['id']
        assert Payout.objects.filter(merchant=self.merchant).count() == 2

    def test_idempotency_key_scoped_per_merchant(self):
        """Same key string must not collide across different merchants."""
        merchant2 = Merchant.objects.create(name='Other', email='other@test.com')
        LedgerEntry.objects.create(
            merchant=merchant2, amount_paise=50_000,
            entry_type='credit', description='Credit',
        )
        r1 = self._payout('shared-key', merchant=self.merchant)
        r2 = self._payout('shared-key', merchant=merchant2)

        assert r1.status_code == 201
        assert r2.status_code == 201
        assert r1.json()['id'] != r2.json()['id'], "Keys must be merchant-scoped"

    def test_missing_idempotency_key_returns_400(self):
        resp = self.client.post(
            '/api/v1/payouts/',
            data={'merchant_id': self.merchant.id, 'amount_paise': 5_000, 'bank_account_id': 'SBI001'},
            content_type='application/json',
        )
        assert resp.status_code == 400
        assert 'Idempotency-Key' in resp.json().get('error', '')

    def test_zero_amount_rejected(self):
        resp = self.client.post(
            '/api/v1/payouts/',
            data={'merchant_id': self.merchant.id, 'amount_paise': 0, 'bank_account_id': 'SBI001'},
            content_type='application/json',
            headers={'Idempotency-Key': 'zero-key'},
        )
        assert resp.status_code == 400

    def test_unknown_merchant_returns_404(self):
        resp = self.client.post(
            '/api/v1/payouts/',
            data={'merchant_id': 999_999, 'amount_paise': 1_000, 'bank_account_id': 'SBI001'},
            content_type='application/json',
            headers={'Idempotency-Key': 'unk-merchant-key'},
        )
        assert resp.status_code == 404


# ── State machine tests ────────────────────────────────────────────────────────

@pytest.mark.django_db
class TestStateMachine:

    def _make_payout(self, initial_status):
        m = Merchant.objects.create(name='SM Merchant', email=f'sm_{initial_status}@test.com')
        return Payout.objects.create(
            merchant=m, amount_paise=1_000,
            bank_account_id='X', status=initial_status,
        )

    def test_pending_to_processing_allowed(self):
        p = self._make_payout(Payout.Status.PENDING)
        transition(p, Payout.Status.PROCESSING)
        assert p.status == Payout.Status.PROCESSING

    def test_processing_to_completed_allowed(self):
        p = self._make_payout(Payout.Status.PROCESSING)
        transition(p, Payout.Status.COMPLETED)
        assert p.status == Payout.Status.COMPLETED

    def test_processing_to_failed_allowed(self):
        p = self._make_payout(Payout.Status.PROCESSING)
        transition(p, Payout.Status.FAILED)
        assert p.status == Payout.Status.FAILED

    def test_completed_to_pending_blocked(self):
        """Terminal state: completed → pending must raise ValidationError."""
        p = self._make_payout(Payout.Status.COMPLETED)
        with pytest.raises(ValidationError):
            transition(p, Payout.Status.PENDING)

    def test_failed_to_completed_blocked(self):
        """Terminal state: failed → completed must raise ValidationError."""
        p = self._make_payout(Payout.Status.FAILED)
        with pytest.raises(ValidationError):
            transition(p, Payout.Status.COMPLETED)

    def test_pending_to_completed_skipping_processing_blocked(self):
        p = self._make_payout(Payout.Status.PENDING)
        with pytest.raises(ValidationError):
            transition(p, Payout.Status.COMPLETED)


# ── Payout processor unit tests ───────────────────────────────────────────────

@pytest.mark.django_db
class TestPayoutProcessor:

    def _setup(self):
        m = Merchant.objects.create(name='Proc Merchant', email='proc@test.com')
        LedgerEntry.objects.create(
            merchant=m, amount_paise=20_000,
            entry_type='credit', description='Credit',
        )
        payout = Payout.objects.create(
            merchant=m, amount_paise=5_000,
            bank_account_id='ICICI001', status=Payout.Status.PROCESSING,
        )
        LedgerEntry.objects.create(
            merchant=m, payout=payout,
            amount_paise=-5_000, entry_type='debit_held',
            description='Held for payout',
        )
        return m, payout

    def test_success_path_finalizes_ledger(self):
        m, payout = self._setup()
        balance_before = m.available_balance_paise()  # 20000 - 5000 = 15000

        from django.db import transaction
        with transaction.atomic():
            _finalize_success(payout)

        payout.refresh_from_db()
        assert payout.status == Payout.Status.COMPLETED
        assert payout.completed_at is not None

        # debit_held → debit_settled: balance unchanged (still 15000)
        m_fresh = Merchant.objects.get(id=m.id)
        assert m_fresh.available_balance_paise() == balance_before

        # No more held entries for this payout
        assert not LedgerEntry.objects.filter(payout=payout, entry_type='debit_held').exists()
        assert LedgerEntry.objects.filter(payout=payout, entry_type='debit_settled').exists()

    def test_failure_path_returns_funds(self):
        m, payout = self._setup()
        balance_before = m.available_balance_paise()  # 15000

        from django.db import transaction
        with transaction.atomic():
            _finalize_failure(payout, reason='Bank declined')

        payout.refresh_from_db()
        assert payout.status == Payout.Status.FAILED
        assert payout.failure_reason == 'Bank declined'

        # debit_held (-5000) + debit_returned (+5000) = net 0 → balance restored to 20000
        m_fresh = Merchant.objects.get(id=m.id)
        assert m_fresh.available_balance_paise() == balance_before + 5_000

        # held_balance_paise uses payout.status — since payout is FAILED, held = 0
        assert m_fresh.held_balance_paise() == 0

    def test_simulate_bank_settlement_distribution(self):
        """
        Over 1000 rolls the outcomes should roughly match the configured rates.
        We allow ±15% tolerance to avoid flakiness.
        """
        outcomes = {'success': 0, 'failure': 0, 'hang': 0}
        for _ in range(1000):
            outcomes[simulate_bank_settlement()] += 1

        # 70% success ± 15%
        assert 550 <= outcomes['success'] <= 850, f"Unexpected success rate: {outcomes}"
        # 20% failure ± 15%
        assert 50 <= outcomes['failure'] <= 350, f"Unexpected failure rate: {outcomes}"
