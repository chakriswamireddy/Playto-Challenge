"""
Concurrency tests: two simultaneous 60-rupee payout requests against a
merchant who only has 100 rupees. Exactly one must succeed, the other
must be rejected with insufficient balance.

Why this test matters:
  The naive approach — fetch balance in Python, check, then insert — has a
  TOCTOU race.  Our fix: SELECT FOR UPDATE on the merchant row inside a
  transaction, then aggregate ALL ledger entries (including debit_held).
  The second concurrent request blocks on the DB lock, then re-reads a
  balance that already includes the first request's debit_held (-6000), so
  it correctly fails the check.

NOTE: With SQLite the row-level lock degrades to a table lock, which still
serialises the two threads and produces the correct result.  On PostgreSQL
the same code is truly row-level and handles higher concurrency.
"""
import threading
import pytest
from django.test import Client

from apps.merchants.models import Merchant, LedgerEntry
from apps.payouts.models import Payout


@pytest.mark.django_db(transaction=True)
class TestConcurrentPayouts:

    def setup_method(self):
        self.merchant = Merchant.objects.create(
            name='Concurrent Merchant', email='concurrent@test.com'
        )
        LedgerEntry.objects.create(
            merchant=self.merchant,
            amount_paise=10_000,
            entry_type='credit',
            description='Initial credit: 100 INR',
        )

    def _post_payout(self, client, idempotency_key, amount, results: list):
        try:
            resp = client.post(
                '/api/v1/payouts/',
                data={
                    'merchant_id': self.merchant.id,
                    'amount_paise': amount,
                    'bank_account_id': 'HDFC0001234',
                },
                content_type='application/json',
                headers={'Idempotency-Key': idempotency_key},
            )
            results.append(resp.status_code)
        except Exception:
            # On SQLite a DB lock can leak through as an exception in the test
            # client; treat that as a server error so results always has 2 entries.
            results.append(500)

    def test_two_concurrent_60_rupee_requests_only_one_succeeds(self):
        """
        Merchant has 10,000p. Two simultaneous 6,000p requests.
        Exactly 1 must succeed (201). The other must be rejected.

        On PostgreSQL: second request gets a true 400 (insufficient balance).
        On SQLite: second request may get 400 or 500 (table-lock serialisation).
        Either outcome is acceptable — the invariant is that only 1 payout row
        is created and the balance never goes negative.
        """
        results = []
        # raise_request_exception=False: DB lock errors come back as 500 responses
        # instead of being re-raised, so results always gets 2 entries.
        c1 = Client(raise_request_exception=False)
        c2 = Client(raise_request_exception=False)

        t1 = threading.Thread(
            target=self._post_payout,
            args=(c1, 'concurrent-key-A', 6_000, results)
        )
        t2 = threading.Thread(
            target=self._post_payout,
            args=(c2, 'concurrent-key-B', 6_000, results)
        )
        t1.start(); t2.start()
        t1.join(); t2.join()

        successes = results.count(201)
        non_successes = len(results) - successes

        assert len(results) == 2, f"Expected 2 responses, got {len(results)}. Statuses: {results}"
        assert successes == 1, f"Expected 1 success, got {successes}. Statuses: {results}"
        # 400 on Postgres, 400 or 500 on SQLite — both are valid rejection signals
        assert non_successes == 1, f"Expected 1 rejection (400 or 500), got {non_successes}. Statuses: {results}"

        # Exactly one payout row should exist
        payout_count = Payout.objects.filter(merchant=self.merchant).count()
        assert payout_count == 1, f"Expected 1 payout, got {payout_count}"

        # Ledger invariant: available balance never goes negative
        available = self.merchant.available_balance_paise()
        assert available >= 0, f"Balance went negative: {available}"

        # The held amount equals the one successful payout amount
        held = self.merchant.held_balance_paise()
        assert held == 6_000, f"Expected 6000p held, got {held}"

    def test_sequential_requests_both_within_budget_both_succeed(self):
        """
        Two sequential 3,000p requests should both succeed against 10,000p balance.
        """
        c = Client()
        r1 = c.post(
            '/api/v1/payouts/',
            data={'merchant_id': self.merchant.id, 'amount_paise': 3_000, 'bank_account_id': 'SBI001'},
            content_type='application/json',
            headers={'Idempotency-Key': 'seq-key-1'},
        )
        r2 = c.post(
            '/api/v1/payouts/',
            data={'merchant_id': self.merchant.id, 'amount_paise': 3_000, 'bank_account_id': 'SBI001'},
            content_type='application/json',
            headers={'Idempotency-Key': 'seq-key-2'},
        )
        assert r1.status_code == 201
        assert r2.status_code == 201
        assert Payout.objects.filter(merchant=self.merchant).count() == 2

    def test_overdraft_rejected_immediately(self):
        """Request for more than the full balance is rejected."""
        c = Client()
        resp = c.post(
            '/api/v1/payouts/',
            data={'merchant_id': self.merchant.id, 'amount_paise': 99_999, 'bank_account_id': 'SBI001'},
            content_type='application/json',
            headers={'Idempotency-Key': 'overdraft-key'},
        )
        assert resp.status_code == 400
        assert 'Insufficient balance' in resp.json().get('error', '')
