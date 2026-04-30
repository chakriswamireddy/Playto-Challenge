# EXPLAINER — Playto Payout Engine

**Full-stack payout system with ledger-based accounting, concurrent request handling, idempotency guarantees, and real-time updates.**

---

## Table of Contents

1. [The Ledger](#1-the-ledger)
2. [The Lock](#2-the-lock)
3. [The Idempotency](#3-the-idempotency)
4. [The State Machine](#4-the-state-machine)
5. [The AI Audit](#5-the-ai-audit)
6. [Architecture Overview](#6-architecture-overview)
7. [Backend Deep Dive](#7-backend-deep-dive)
8. [Frontend Deep Dive](#8-frontend-deep-dive)
9. [Data Flow & Integration](#9-data-flow--integration)
10. [Setup & Deployment](#10-setup--deployment)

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
   UPDATE lock helps, but once the first writer commits, the second is free
   to read the same stale balance.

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

## 6. Architecture Overview

### System Components

```
┌─────────────────────────────────────────────────────────────────┐
│                        Frontend (React)                          │
│  ┌────────────────┐  ┌──────────────┐  ┌────────────────────┐  │
│  │ MerchantSelect │  │ BalanceCard  │  │  PayoutForm        │  │
│  │                │  │              │  │  (idempotency-key) │  │
│  └────────────────┘  └──────────────┘  └────────────────────┘  │
│           │                  │                     │             │
│           └──────────────────┴─────────────────────┘             │
│                              │                                   │
│                    React Query (polling/cache)                   │
│                              │                                   │
└──────────────────────────────┼───────────────────────────────────┘
                               │ HTTP/REST API
                               │ (+ optional SSE for real-time)
┌──────────────────────────────┼───────────────────────────────────┐
│                              │                                   │
│                    Django REST Framework                         │
│                              │                                   │
│  ┌───────────────────────────┴────────────────────────┐         │
│  │                   API Views                         │         │
│  │  • PayoutCreateView (idempotency check)            │         │
│  │  • MerchantDashboardView (balance + history)       │         │
│  │  • merchant_dashboard_stream (SSE endpoint)        │         │
│  └───────────────────────────┬────────────────────────┘         │
│                              │                                   │
│  ┌───────────────────────────┴────────────────────────┐         │
│  │              Database (PostgreSQL/SQLite)           │         │
│  │  • Merchant (merchants)                            │         │
│  │  • LedgerEntry (append-only event log)             │         │
│  │  • Payout (state machine: pending→processing→done) │         │
│  │  • IdempotencyKey (24h TTL, per-merchant)          │         │
│  └───────────────────────────┬────────────────────────┘         │
│                              │                                   │
│  ┌───────────────────────────┴────────────────────────┐         │
│  │              Celery Background Workers              │         │
│  │  • process_payout_task (simulate bank settlement)  │         │
│  │  • retry_stuck_payouts (beat: every 60s)           │         │
│  └────────────────────────────────────────────────────┘         │
│                              │                                   │
│                        Redis (broker)                            │
└──────────────────────────────────────────────────────────────────┘
```

### Tech Stack

**Backend:**
- Django 4.2 + DRF 3.15
- PostgreSQL 15 (production) / SQLite (local dev)
- Celery 5.3 + Redis 5.0
- django-celery-beat (periodic tasks)

**Frontend:**
- React 19 + Vite 8
- TanStack Query (data fetching + caching)
- Axios (HTTP client)
- Tailwind CSS 4

---

## 7. Backend Deep Dive

### Project Structure

```
backend/
├── apps/
│   ├── merchants/
│   │   ├── models.py          # Merchant, LedgerEntry
│   │   ├── serializers.py     # DRF serializers
│   │   ├── views.py           # MerchantListView, MerchantDashboardView
│   │   ├── sse.py             # Server-Sent Events (real-time updates)
│   │   └── migrations/
│   │       └── 0003_seed_merchants.py  # Auto-seed on first deploy
│   └── payouts/
│       ├── models.py          # Payout, IdempotencyKey
│       ├── views.py           # PayoutCreateView (POST /api/v1/payouts/)
│       ├── tasks.py           # Celery tasks (process_payout_task, retry)
│       ├── state_machine.py   # transition() with validation
│       ├── idempotency.py     # get_or_create_idempotency_key()
│       └── events.py          # Redis pub/sub for SSE notifications
├── config/
│   ├── settings/
│   │   ├── base.py            # Shared settings
│   │   ├── local.py           # SQLite, CORS_ALLOW_ALL
│   │   └── production.py      # PostgreSQL, security headers
│   ├── celery.py              # Celery app config
│   └── urls.py                # /api/v1/payouts/, /api/v1/merchants/
├── scripts/
│   └── seed.py                # Manual seed script (now also in migration)
├── tests/
│   ├── test_concurrency.py    # Two simultaneous 60₹ from 100₹ balance
│   └── test_idempotency.py    # Same key → same response
├── docker-compose.yml         # Full stack: db, redis, web, worker, beat
├── Dockerfile
├── requirements.txt
└── manage.py
```

### Core Models

#### Merchant (`apps/merchants/models.py`)

```python
class Merchant(models.Model):
    name = models.CharField(max_length=255)
    email = models.EmailField(unique=True)
    created_at = models.DateTimeField(auto_now_add=True)

    def available_balance_paise(self):
        # Sum ALL ledger entries (credit, debit_held, debit_settled, debit_returned)
        result = self.ledger_entries.aggregate(total=Sum('amount_paise'))
        return result['total'] or 0

    def held_balance_paise(self):
        # Sum only pending/processing payout holds
        result = self.ledger_entries.filter(
            entry_type='debit_held',
            payout__status__in=['pending', 'processing']
        ).aggregate(total=Sum('amount_paise'))
        return abs(result['total'] or 0)  # Return positive for display
```

#### LedgerEntry (`apps/merchants/models.py`)

```python
class LedgerEntry(models.Model):
    ENTRY_TYPES = [
        ('credit', 'Credit'),               # +balance (payment received)
        ('debit_held', 'Debit Held'),       # -balance (payout requested, funds held)
        ('debit_settled', 'Debit Settled'), # -balance (payout succeeded, hold converted)
        ('debit_returned', 'Debit Returned'),# +balance (payout failed, hold cancelled)
    ]

    merchant = models.ForeignKey(Merchant, on_delete=models.CASCADE, related_name='ledger_entries')
    payout = models.ForeignKey('payouts.Payout', on_delete=models.SET_NULL, null=True, blank=True)
    amount_paise = models.BigIntegerField()  # Signed integer (no floats!)
    entry_type = models.CharField(max_length=20, choices=ENTRY_TYPES)
    description = models.TextField()
    created_at = models.DateTimeField(auto_now_add=True)
```

#### Payout (`apps/payouts/models.py`)

```python
class Payout(models.Model):
    STATUS_CHOICES = [
        ('pending', 'Pending'),
        ('processing', 'Processing'),
        ('completed', 'Completed'),
        ('failed', 'Failed'),
    ]

    VALID_TRANSITIONS = {
        'pending': ['processing'],
        'processing': ['completed', 'failed'],
        'completed': [],  # Terminal
        'failed': [],     # Terminal
    }

    merchant = models.ForeignKey('merchants.Merchant', on_delete=models.CASCADE, related_name='payouts')
    amount_paise = models.BigIntegerField()
    bank_account_id = models.CharField(max_length=100)
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default='pending', db_index=True)
    idempotency_key = models.CharField(max_length=255, db_index=True)
    attempts = models.IntegerField(default=0)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
```

#### IdempotencyKey (`apps/payouts/models.py`)

```python
class IdempotencyKey(models.Model):
    key = models.CharField(max_length=255)
    merchant = models.ForeignKey('merchants.Merchant', on_delete=models.CASCADE)
    response_body = models.TextField(blank=True)
    response_status = models.IntegerField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        unique_together = [['key', 'merchant']]  # One key per merchant
        indexes = [
            models.Index(fields=['created_at']),  # For TTL cleanup
        ]
```

### API Endpoints

#### POST `/api/v1/payouts/` — Create Payout

**Headers:**
- `Idempotency-Key: <uuid>` (required)
- `Content-Type: application/json`

**Body:**
```json
{
  "merchant_id": 1,
  "amount_paise": 500000,
  "bank_account_id": "ACC001"
}
```

**Response (201 Created):**
```json
{
  "id": 42,
  "merchant": 1,
  "amount_paise": 500000,
  "bank_account_id": "ACC001",
  "status": "pending",
  "created_at": "2026-04-27T04:30:00Z"
}
```

**Flow:**
1. Extract `Idempotency-Key` header
2. Call `get_or_create_idempotency_key(key, merchant)` — returns `(record, is_new)`
3. If `is_new=False`, return cached response from `record.response_body`
4. If `is_new=True`:
   - `SELECT FOR UPDATE` on merchant
   - Check balance: `SUM(ledger_entries.amount_paise) >= amount_paise`
   - Create `Payout` with `status=pending`
   - Create `LedgerEntry` with `entry_type=debit_held, amount_paise=-amount_paise`
   - Dispatch `process_payout_task.delay(payout.id)`
   - Cache response in `IdempotencyKey.response_body`
   - Return 201

#### GET `/api/v1/merchants/<id>/dashboard/` — Dashboard Data

**Response:**
```json
{
  "merchant": {"id": 1, "name": "Riya Designs Studio", "email": "riya@riyadesigns.in"},
  "available_balance_paise": 1050000,
  "held_balance_paise": 0,
  "recent_entries": [
    {"id": 5, "amount_paise": 500000, "entry_type": "credit", "description": "Client payment", "created_at": "..."},
    ...
  ],
  "recent_payouts": [
    {"id": 3, "amount_paise": 200000, "status": "completed", "created_at": "..."},
    ...
  ]
}
```

#### GET `/api/v1/merchants/<id>/dashboard/stream/` — SSE (Optional)

Server-Sent Events for real-time updates. Client connects once, server pushes
`dashboard` events whenever a payout state changes.

```
event: dashboard
data: {"merchant": {...}, "available_balance_paise": 1050000, ...}

event: dashboard
data: {"merchant": {...}, "available_balance_paise": 850000, ...}
```

**Implementation:** Redis pub/sub. When `process_payout_task` completes, it
publishes `PUBLISH dashboard.<merchant_id> {"trigger": true}`. The SSE view
listens on that channel and pushes a fresh snapshot to connected clients.

### Background Worker: Celery Tasks

#### `process_payout_task(payout_id)` (`apps/payouts/tasks.py`)

```python
@shared_task
def process_payout_task(payout_id):
    with transaction.atomic():
        payout = Payout.objects.select_for_update().get(id=payout_id)
        transition(payout, 'processing')
        payout.save()

    # Simulate bank API call (non-transactional, can be slow)
    time.sleep(random.uniform(2, 8))
    outcome = random.choices(['success', 'failure', 'timeout'], weights=[70, 20, 10])[0]

    with transaction.atomic():
        payout = Payout.objects.select_for_update().get(id=payout_id)
        if outcome == 'success':
            transition(payout, 'completed')
            # Convert hold to settled
            LedgerEntry.objects.create(
                merchant=payout.merchant,
                payout=payout,
                amount_paise=-payout.amount_paise,
                entry_type='debit_settled',
                description=f'Payout {payout.id} settled'
            )
        elif outcome == 'failure':
            transition(payout, 'failed')
            # Return funds
            LedgerEntry.objects.create(
                merchant=payout.merchant,
                payout=payout,
                amount_paise=payout.amount_paise,
                entry_type='debit_returned',
                description=f'Payout {payout.id} failed, funds returned'
            )
        # outcome == 'timeout' → stays in processing, picked up by retry handler

        payout.attempts += 1
        payout.save()

    # Notify SSE clients
    publish_dashboard_update(payout.merchant_id)
```

#### `retry_stuck_payouts()` — Celery Beat Task

Runs every 60 seconds. Finds payouts stuck in `processing` for >30 seconds,
retries up to 3 times with exponential back-off, then marks failed.

```python
@shared_task
def retry_stuck_payouts():
    timeout = timezone.now() - timedelta(seconds=30)
    stuck = Payout.objects.filter(status='processing', updated_at__lt=timeout, attempts__lt=3)

    for payout in stuck:
        process_payout_task.apply_async(args=[payout.id], countdown=2 ** payout.attempts)

    # Mark abandoned payouts as failed
    abandoned = Payout.objects.filter(status='processing', attempts__gte=3)
    for payout in abandoned:
        with transaction.atomic():
            payout = Payout.objects.select_for_update().get(id=payout.id)
            transition(payout, 'failed')
            LedgerEntry.objects.create(
                merchant=payout.merchant, payout=payout,
                amount_paise=payout.amount_paise, entry_type='debit_returned',
                description=f'Payout {payout.id} abandoned after 3 retries'
            )
            payout.save()
```

---

## 8. Frontend Deep Dive

### Project Structure

```
frontend/
├── src/
│   ├── components/
│   │   ├── MerchantSelector.jsx   # Dropdown to pick merchant
│   │   ├── BalanceCard.jsx        # Shows available + held balance
│   │   ├── PayoutForm.jsx         # Form with idempotency-key generation
│   │   ├── PayoutTable.jsx        # Payout history with status badges
│   │   ├── LedgerTable.jsx        # Ledger entries (credits/debits)
│   │   └── ui/
│   │       ├── Card.jsx
│   │       ├── Button.jsx
│   │       ├── Badge.jsx
│   │       └── Spinner.jsx
│   ├── hooks/
│   │   ├── useDashboard.js        # React Query hook (polling configurable)
│   │   └── usePayoutMutation.js   # POST /payouts/ with optimistic update
│   ├── api/
│   │   ├── client.js              # Axios instance
│   │   ├── merchants.js           # fetchMerchants(), fetchDashboard()
│   │   └── payouts.js             # createPayout()
│   ├── pages/
│   │   └── Dashboard.jsx          # Main page
│   ├── utils/
│   │   └── currency.js            # formatPaise(500000) → "₹5,000.00"
│   └── main.jsx                   # Entry point
├── .env                           # VITE_API_BASE_URL=/api/v1
├── vite.config.js                 # Proxy /api → localhost:8000
└── package.json
```

### Key Components

#### PayoutForm.jsx

```jsx
export default function PayoutForm({ merchantId, onSuccess }) {
  const [amount, setAmount] = useState('')
  const [bankAccount, setBankAccount] = useState('')
  const mutation = usePayoutMutation(merchantId, onSuccess)

  const handleSubmit = (e) => {
    e.preventDefault()
    mutation.mutate({
      merchant_id: merchantId,
      amount_paise: parseFloat(amount) * 100,  // Rupees to paise
      bank_account_id: bankAccount,
      idempotency_key: uuidv4(),  // Fresh key per submission
    })
  }

  return (
    <form onSubmit={handleSubmit}>
      <input value={amount} onChange={e => setAmount(e.target.value)} placeholder="Amount (₹)" />
      <input value={bankAccount} onChange={e => setBankAccount(e.target.value)} placeholder="Bank Account ID" />
      <Button type="submit" disabled={mutation.isPending}>
        {mutation.isPending ? 'Processing...' : 'Request Payout'}
      </Button>
    </form>
  )
}
```

#### usePayoutMutation.js

```js
import { useMutation, useQueryClient } from '@tanstack/react-query'
import { createPayout } from '../api/payouts'

export function usePayoutMutation(merchantId, onSuccess) {
  const queryClient = useQueryClient()

  return useMutation({
    mutationFn: createPayout,
    onSuccess: () => {
      queryClient.invalidateQueries(['dashboard', merchantId])  // Refresh dashboard
      onSuccess?.()
    },
  })
}
```

#### useDashboard.js

```js
import { useQuery } from '@tanstack/react-query'
import { fetchDashboard } from '../api/merchants'

export function useDashboard(merchantId) {
  const pollingMs = parseInt(import.meta.env.VITE_POLLING_INTERVAL_MS)
  return useQuery({
    queryKey: ['dashboard', merchantId],
    queryFn: () => fetchDashboard(merchantId),
    enabled: !!merchantId,
    refetchInterval: pollingMs > 0 ? pollingMs : false,  // Polling (3s) or disabled (0)
    staleTime: 1000,
  })
}
```

**Configuration (`.env`):**
- `VITE_POLLING_INTERVAL_MS=3000` → poll every 3s
- `VITE_POLLING_INTERVAL_MS=0` → no polling (SSE alternative)

### Data Flow

1. User selects merchant → `useDashboard(merchantId)` fires
2. React Query fetches `/api/v1/merchants/<id>/dashboard/`
3. Dashboard renders balance + tables
4. User submits payout form → `usePayoutMutation` POSTs to `/api/v1/payouts/`
   - Includes `Idempotency-Key: <uuid>` header
   - Backend creates payout + hold entry, dispatches Celery task
5. React Query invalidates `['dashboard', merchantId]` → refetch
6. Background worker processes payout (2-8s delay)
7. Frontend polls every 3s (or SSE pushes update) → status badge updates

---

## 9. Data Flow & Integration

### Happy Path: Payout Creation

```
┌─────────┐                ┌─────────┐                ┌──────────┐                ┌────────┐
│ Browser │                │  Django │                │   DB     │                │ Celery │
└────┬────┘                └────┬────┘                └────┬─────┘                └───┬────┘
     │                          │                          │                          │
     │ POST /api/v1/payouts/    │                          │                          │
     │ Idempotency-Key: abc123  │                          │                          │
     ├─────────────────────────>│                          │                          │
     │                          │ SELECT FOR UPDATE        │                          │
     │                          │ FROM merchants           │                          │
     │                          ├─────────────────────────>│                          │
     │                          │      (lock acquired)     │                          │
     │                          │<─────────────────────────┤                          │
     │                          │ SUM(ledger_entries)      │                          │
     │                          ├─────────────────────────>│                          │
     │                          │<─────────────────────────┤                          │
     │                          │ (balance=1,050,000)      │                          │
     │                          │                          │                          │
     │                          │ INSERT INTO payouts      │                          │
     │                          ├─────────────────────────>│                          │
     │                          │ INSERT INTO ledger       │                          │
     │                          │ (debit_held=-500,000)    │                          │
     │                          ├─────────────────────────>│                          │
     │                          │ COMMIT                   │                          │
     │                          ├─────────────────────────>│                          │
     │                          │                          │                          │
     │                          │ process_payout_task.delay(42)                       │
     │                          ├─────────────────────────────────────────────────────>│
     │                          │                          │                          │
     │<─────201 Created─────────┤                          │                          │
     │ {"id": 42, ...}          │                          │                          │
     │                          │                          │    [2-8s delay]          │
     │                          │                          │                          │
     │                          │                          │  UPDATE payouts          │
     │                          │                          │  status='processing'     │
     │                          │                          │<─────────────────────────┤
     │                          │                          │  [simulate bank API]     │
     │                          │                          │                          │
     │                          │                          │  UPDATE payouts          │
     │                          │                          │  status='completed'      │
     │                          │                          │<─────────────────────────┤
     │                          │                          │  INSERT ledger           │
     │                          │                          │  (debit_settled)         │
     │                          │                          │<─────────────────────────┤
     │                          │                          │                          │
     │ GET /dashboard/ (poll)   │                          │                          │
     ├─────────────────────────>│                          │                          │
     │<─────200 OK──────────────┤                          │                          │
     │ (balance=550,000)        │                          │                          │
```

### Race Condition Prevention

**Scenario:** Two requests (R1, R2) for 600,000 paise each, merchant has 1,000,000 paise.

**Without lock:** Both read balance=1,000,000 → both pass check → overdraft.

**With lock:**
```
Time  R1                                    R2
----  ----------------------------------    ----------------------------------
t0    SELECT FOR UPDATE merchant (lock)    
t1    SUM(ledger) = 1,000,000              
t2    CHECK: 600,000 <= 1,000,000 ✓        
t3    INSERT payout, INSERT debit_held     
t4    COMMIT (lock released)               SELECT FOR UPDATE merchant (blocked)
t5                                          (unblocked, acquires lock)
t6                                          SUM(ledger) = 400,000  (includes R1's hold)
t7                                          CHECK: 600,000 <= 400,000 ✗
t8                                          ROLLBACK, return 400 Insufficient
```

---

## 10. Setup & Deployment

### Local Development (SQLite)

```bash
# Backend
cd backend
python -m venv venv
venv\Scripts\activate  # Windows; source venv/bin/activate on Unix
pip install -r requirements.txt
cp .env.example .env  # Edit if needed
python manage.py migrate
python manage.py runserver 8000

# Frontend (new terminal)
cd frontend
npm install
cp .env.example .env  # Edit: VITE_API_BASE_URL=/api/v1
npm run dev  # Runs on :3000, proxies /api to :8000
```

Seed data runs automatically on first `migrate` (via migration `0003_seed_merchants.py`).

### Docker Compose (Full Stack)

```bash
docker-compose up --build
```

Services:
- **db** — PostgreSQL :5432
- **redis** — Redis :6379
- **web** — Django :8000
- **worker** — Celery worker (processes payouts)
- **beat** — Celery beat (retry handler, every 60s)

Frontend still runs locally (`npm run dev`) and proxies API calls to `localhost:8000`.

### Production Deployment

**Backend (Django + Celery):**
1. Set environment variables:
   - `DJANGO_SECRET_KEY` (random 50-char string)
   - `DATABASE_URL` (PostgreSQL connection string)
   - `REDIS_URL` (Redis connection string)
   - `DJANGO_SETTINGS_MODULE=config.settings.production`
2. Run migrations: `python manage.py migrate`
3. Start web server: `gunicorn config.wsgi:application --bind 0.0.0.0:8000`
4. Start Celery worker: `celery -A config.celery worker --loglevel=info`
5. Start Celery beat: `celery -A config.celery beat --loglevel=info`

**Frontend (React):**
1. Set build env: `VITE_API_BASE_URL=https://api.yourdomain.com/api/v1`
2. Build: `npm run build`
3. Deploy `dist/` to static host (Vercel, Netlify, S3+CloudFront)

**Recommended platforms:**
- Backend: Railway, Render, Fly.io (supports PostgreSQL + Redis + workers)
- Frontend: Vercel, Netlify (automatic builds from Git)

### Environment Variables Reference

**Backend:**
- `DJANGO_SECRET_KEY` — Django secret (required)
- `DATABASE_URL` — PostgreSQL URL (default: SQLite)
- `REDIS_URL` — Redis URL (default: `redis://localhost:6379/0`)
- `DJANGO_DEBUG` — `True` for dev, `False` for prod
- `CORS_ALLOW_ALL_ORIGINS` — `True` for local dev
- `IDEMPOTENCY_KEY_TTL_HOURS` — Default: 24
- `PAYOUT_PROCESSING_TIMEOUT_SECONDS` — Default: 30

**Frontend:**
- `VITE_API_BASE_URL` — Backend API base (e.g., `/api/v1` or `https://api.example.com/api/v1`)
- `VITE_POLLING_INTERVAL_MS` — Dashboard polling interval (0=disabled, 3000=3s)

---

## Testing

### Concurrency Test (`tests/test_concurrency.py`)

Simulates two simultaneous 600,000 paise payout requests from a merchant with
1,000,000 paise balance. Expects one 201 (success) and one 400 (insufficient balance).

```bash
pytest tests/test_concurrency.py -v
```

### Idempotency Test (`tests/test_idempotency.py`)

Sends the same payout request twice with identical `Idempotency-Key`. Expects
both to return 201 with the same payout ID.

```bash
pytest tests/test_idempotency.py -v
```

---

## Key Design Decisions

### 1. Ledger-based accounting (no balance column)

**Why:** Append-only immutability prevents drift. Every balance query is a
real-time `SUM()` from source-of-truth events. Easier to audit, debug, and
comply with financial regulations.

### 2. Negative amounts for debits

**Why:** Single `SUM(amount_paise)` formula works for all entry types. No need
for conditional logic ("add credits, subtract debits"). Includes holds in the
balance automatically — critical for concurrency correctness.

### 3. SELECT FOR UPDATE on merchant row

**Why:** PostgreSQL row-level lock is the industry-standard primitive for
preventing race conditions. Alternative approaches (optimistic locking,
distributed locks) are more complex and less reliable under high concurrency.

### 4. Idempotency via database UNIQUE constraint

**Why:** The constraint enforces "one key per merchant" at the database level,
making it impossible to accidentally create duplicates even under extreme
concurrency. Caching the response in the same transaction guarantees replay
returns the exact same JSON.

### 5. Celery for async processing

**Why:** Django is WSGI-synchronous; long-running bank API calls (2-8s) would
block request threads. Celery moves that work to dedicated workers. Celery Beat
handles retries on a schedule without manual cron setup.

### 6. State machine validation

**Why:** Prevents illegal transitions (e.g., `failed → completed`). Enforced in
code *before* database write, so invalid transitions are rejected atomically
with the ledger update in the same transaction.

### 7. Frontend polling (optional SSE)

**Why:** Polling is simpler and works everywhere (no WebSocket/SSE infra
required). 3-second interval is acceptable UX for payout status updates. SSE
is provided as an optional real-time enhancement for production.

---

## Future Enhancements

- **Webhooks:** POST payout status changes to merchant-provided URLs
- **Audit log:** Separate table for all state transitions (who, when, why)
- **Multi-currency:** Add `currency` field, FX rate table
- **Scheduled payouts:** `scheduled_at` timestamp, Celery beat picks up
- **Batch payouts:** Upload CSV, process 1000s of payouts
- **Admin dashboard:** Django Admin customization for ops team
- **Rate limiting:** Per-merchant payout request throttling
- **KYC integration:** Block payouts until merchant verified

---

## Conclusion

This system demonstrates production-grade patterns for payment infrastructure:

- **Data integrity** via ledger-based accounting and database-level locking
- **API reliability** via idempotency guarantees and state machine validation
- **Concurrency safety** via row-level locks and transactional consistency
- **Async processing** via Celery workers with retry logic
- **Real-time UX** via polling or SSE

Every design choice prioritises correctness over convenience — because in
payment systems, a single race condition or balance drift can cost millions.
