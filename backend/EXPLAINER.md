# EXPLAINER.md — Playto Payout Engine

---

## 1. The Ledger

### Balance calculation query

```python
# apps/merchants/models.py — Merchant.available_balance_paise()
result = self.ledger_entries.aggregate(total=Sum('amount_paise'))
return result['total'] or 0
```

```python
# apps/payouts/views.py — inside PayoutCreateView.post(), under SELECT FOR UPDATE
available = (
    LedgerEntry.objects
    .filter(merchant=locked_merchant)
    .aggregate(total=Sum('amount_paise'))
)['total'] or 0
```

### Why this model

Credits and debits are **append-only, immutable events**. The balance is always
*derived* from the ledger at query time — there is no `balance` column to drift
or become inconsistent.

`amount_paise` is always a `BigIntegerField` — never a float (rounding) or
Decimal (ORM complexity). Positive = money in, negative = money out.

Entry types and their signs:

| entry_type      | sign     | when created                          |
|-----------------|----------|---------------------------------------|
| `credit`        | positive | customer payment seeded/received      |
| `debit_held`    | negative | payout requested — funds reserved     |
| `debit_settled` | negative | payout succeeded — hold converted     |
| `debit_returned`| positive | payout failed — hold cancelled        |

**Critical design choice vs. the original plan:**

The plan's formula was `Sum(credit + debit_settled + debit_returned)`, which
*excludes* `debit_held`. This is subtly wrong: if the balance check excludes
`debit_held`, two concurrent requests both see the pre-hold balance and both
pass the check, causing an overdraft even with SELECT FOR UPDATE in place.

The fix: sum **all** entry types, including `debit_held` (which is negative).
This means the hold immediately reduces the visible available balance once the
first request's transaction commits — so the second concurrent request
correctly fails the balance check.

---

## 2. The Lock

### Exact code that prevents two concurrent payouts from overdrawing

```python
# apps/payouts/views.py — PayoutCreateView.post()
with transaction.atomic():
    # 1. Lock the merchant row — second concurrent request blocks here.
    locked_merchant = (
        Merchant.objects.select_for_update().get(id=merchant.id)
    )

    # 2. Re-read ALL ledger entries (including debit_held) AFTER acquiring lock.
    available = (
        LedgerEntry.objects
        .filter(merchant=locked_merchant)
        .aggregate(total=Sum('amount_paise'))
    )['total'] or 0

    # 3. Reject if insufficient.
    if amount_paise > available:
        ...return 400...

    # 4. Create payout + hold entry in the same transaction.
    payout = Payout.objects.create(...)
    LedgerEntry.objects.create(
        amount_paise=-amount_paise, entry_type='debit_held', ...
    )
```

### Database primitive

**PostgreSQL row-level lock** (`SELECT ... FOR UPDATE`).

The `SELECT FOR UPDATE` on the merchant row acquires an exclusive row lock for
the duration of the transaction. A second concurrent request blocks at that
same `SELECT FOR UPDATE` call until the first transaction commits. When the
second request proceeds, it re-reads the ledger — which now includes the first
request's `debit_held` entry (a negative amount). The balance check then sees
the reduced balance and correctly rejects the overdraft.

On **SQLite** (used for local dev and tests) this degrades to a file-level
write lock, which serialises the two requests at the DB level and produces the
same correct result, just with coarser granularity.

---

## 3. The Idempotency

### How the system knows it has seen a key before

`IdempotencyKey` table with a `UNIQUE(key, merchant_id)` constraint. On every
incoming request:

```python
# apps/payouts/idempotency.py
with transaction.atomic():
    try:
        record = IdempotencyKey.objects.select_for_update().get(
            key=key, merchant=merchant
        )
        # Key exists and not expired → return cached response
        return record, False
    except IdempotencyKey.DoesNotExist:
        # First time → create the record (with empty response for now)
        record = IdempotencyKey.objects.create(key=key, merchant=merchant, ...)
        return record, True
```

The response body and status code are written to `IdempotencyKey` *before the
outer transaction commits*, so any re-play immediately finds the populated
record and returns the exact same JSON.

### What happens if the first request is in flight when the second arrives

The `SELECT FOR UPDATE` on `IdempotencyKey` serialises same-key races:

1. **Request 1** enters the transaction, finds no matching key (`DoesNotExist`),
   creates the record, and holds the lock until it commits.
2. **Request 2** (same key) calls `SELECT FOR UPDATE` and *blocks at the DB
   level* until Request 1 commits.
3. Request 1 commits with the full response in the `response_body` field.
4. Request 2 unblocks, re-reads — now finds the record (`is_new=False`) — and
   returns the cached response with zero additional work.

If Request 1 fails (exception), it deletes the `IdempotencyKey` record before
returning 500, so Request 2 can retry cleanly.

On SQLite, where write contention causes `database table is locked` instead of
blocking, the idempotency function retries up to 6 times with exponential
back-off (50 ms → 1.6 s). This behaviour is documented in the code and is
irrelevant on PostgreSQL.

---

## 4. The State Machine

### Where failed-to-completed is blocked

```python
# apps/payouts/state_machine.py
VALID_TRANSITIONS = {
    Status.PENDING:    [Status.PROCESSING],
    Status.PROCESSING: [Status.COMPLETED, Status.FAILED],
    Status.COMPLETED:  [],   # terminal — nothing allowed
    Status.FAILED:     [],   # terminal — nothing allowed
}

def transition(payout: Payout, new_status: str) -> Payout:
    allowed = Payout.VALID_TRANSITIONS.get(payout.status, [])
    if new_status not in allowed:
        raise ValidationError(
            f"Illegal payout state transition: {payout.status} -> {new_status}."
        )
    payout.status = new_status
    return payout
```

`VALID_TRANSITIONS[Status.FAILED] = []`, so `transition(payout, COMPLETED)`
raises `ValidationError` immediately. The same applies to any backwards move
(`completed → pending`, `failed → processing`, etc.).

`transition()` is always called inside `transaction.atomic()`, so a rejected
transition rolls back any partial ledger changes in the same transaction — the
fund return and the status flip are atomic.

---

## 5. The AI Audit

### What AI gave me (wrong)

When drafting the balance check, the AI suggested:

```python
# AI-generated — DO NOT USE
merchant = Merchant.objects.get(id=merchant_id)
balance = sum(e.amount_paise for e in merchant.ledger_entries.all())
if amount_paise > balance:
    return Response({'error': 'Insufficient balance'}, status=400)
```

**What is wrong:**

1. **Python-level aggregation**: fetches all ledger rows into memory, then
   sums them in a Python loop. For a merchant with thousands of entries this
   is O(n) I/O and CPU instead of a single `SUM()` in the DB.

2. **No lock**: `Merchant.objects.get()` is a plain SELECT with no `FOR UPDATE`.
   Between the balance read and the payout INSERT, another concurrent request
   can read the same balance and both can proceed — classic TOCTOU race.

3. **Wrong filter — the subtler bug**: even in a corrected DB-aggregation form,
   the AI used `filter(entry_type__in=['credit', 'debit_settled', 'debit_returned'])`,
   which *excludes* `debit_held`. This means a second request, after the first
   has committed its hold, still sees the pre-hold balance. The SELECT FOR
   UPDATE lock helps, but the lock only blocks concurrent writers; once the
   first writer commits, the second is free to read the same stale balance.

### What I replaced it with

```python
with transaction.atomic():
    # Row-level lock — second concurrent request blocks here until we commit.
    locked_merchant = Merchant.objects.select_for_update().get(id=merchant.id)

    # Sum ALL entries, including debit_held (negative).
    # This is the only formula that prevents overdraft under concurrency.
    available = (
        LedgerEntry.objects
        .filter(merchant=locked_merchant)
        .aggregate(total=Sum('amount_paise'))
    )['total'] or 0

    if amount_paise > available:
        return Response({'error': 'Insufficient balance', 'available_paise': available}, status=400)

    payout = Payout.objects.create(...)
    LedgerEntry.objects.create(amount_paise=-amount_paise, entry_type='debit_held', ...)
```

The key insight: `debit_held` is already negative in the ledger, so including
it in the `SUM()` automatically reduces the available balance as soon as the
first request commits — no need for a separate "subtract held" step.

---

## Architecture Notes

- **Background worker**: Celery with Redis broker. `process_payout_task` simulates
  bank settlement (70% success / 20% failure / 10% hang). Hung payouts are
  rescued by `retry_stuck_payouts`, a Celery beat periodic task that runs every
  60 seconds and applies exponential back-off up to 3 attempts before marking
  the payout failed and returning funds.

- **Fund return atomicity**: `_finalize_failure()` transitions the payout to
  FAILED *and* creates the `debit_returned` ledger entry inside a single
  `transaction.atomic()`. There is no window where the payout is failed but the
  funds are not yet returned.

- **Ledger integrity invariant**: the sum of all `amount_paise` values for a
  merchant is always the merchant's true net balance. This can be verified at
  any time without joining any other table.
