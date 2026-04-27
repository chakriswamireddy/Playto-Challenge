# Playto Payout Engine — Backend

Django + DRF payout engine with Celery background workers, idempotent APIs, and
a ledger-based accounting model.

---

## Quick Start (Local, SQLite)

```bash
# 1. Create virtual environment
py -m venv venv
venv\Scripts\activate           # Windows
# source venv/bin/activate      # Mac / Linux

# 2. Install dependencies
pip install -r requirements.txt

# 3. Copy env file
copy .env.example .env          # Windows
# cp .env.example .env          # Mac / Linux
# Edit .env — the defaults work for local SQLite dev

# 4. Apply migrations
python manage.py migrate

# 5. Seed merchants
python scripts/seed.py

# 6. Start server
python manage.py runserver 8000
```

Open `http://localhost:8000/health/` — should return `{"status": "ok"}`.

---

## Full Stack (Docker Compose, PostgreSQL + Redis)

```bash
docker-compose up --build
```

This starts:
- `db` — PostgreSQL 15
- `redis` — Redis 7
- `web` — Django dev server on :8000
- `worker` — Celery worker (processes payouts)
- `beat` — Celery beat (retry handler every 60s)

After startup:
```bash
docker-compose exec web python manage.py migrate
docker-compose exec web python scripts/seed.py
```

---

## Production (Neon PostgreSQL + Upstash Redis)

1. Create a project at [neon.tech](https://neon.tech) → copy the connection string
2. Create a Redis instance at [upstash.com](https://upstash.com) → copy the URL
3. Set env vars on Railway / Render:

```
DJANGO_SETTINGS_MODULE=config.settings.production
DATABASE_URL=postgresql://...    # Neon URL
REDIS_URL=rediss://...           # Upstash URL (note rediss:// for TLS)
DJANGO_SECRET_KEY=<strong-random>
DJANGO_DEBUG=False
DJANGO_ALLOWED_HOSTS=your-app.railway.app
CORS_ALLOWED_ORIGINS=https://your-frontend.vercel.app
```

Build command: `pip install -r requirements.txt && python manage.py migrate`
Start command:  `gunicorn config.wsgi:application --bind 0.0.0.0:$PORT`

Add a separate **worker** service with the same env vars and start command:
```
celery -A config.celery worker --loglevel=info --concurrency=2
```

And a **beat** service:
```
celery -A config.celery beat --loglevel=info --scheduler django_celery_beat.schedulers:DatabaseScheduler
```

---

## Running Tests

```bash
# All tests
pytest tests/ -v

# Concurrency test (two simultaneous 60-rupee requests)
pytest tests/test_concurrency.py -v -s

# Idempotency tests (state machine, processor, idempotency)
pytest tests/test_idempotency.py -v -s
```

**Note on concurrency tests:** The concurrent-request test is designed for
PostgreSQL (row-level locking). It also passes on SQLite via a 30-second lock
timeout + retry back-off in the idempotency function. For true row-level
concurrency guarantees, point `DATABASE_URL` at a PostgreSQL instance.

---

## API Reference

### POST /api/v1/payouts/

Create a payout. Requires `Idempotency-Key` header.

```
POST /api/v1/payouts/
Idempotency-Key: <uuid>
Content-Type: application/json

{
  "merchant_id": 1,
  "amount_paise": 100000,
  "bank_account_id": "HDFC0001234"
}
```

Returns `201` on success (or the same `201` if the key was seen before).
Returns `400` for insufficient balance or bad input.

### GET /api/v1/payouts/<uuid>/

Get payout status.

### GET /api/v1/payouts/list/?merchant_id=1&status=pending&page=1

List payouts with optional filtering.

### GET /api/v1/merchants/

List all merchants with balances.

### GET /api/v1/merchants/<id>/dashboard/

Balance snapshot + last 20 ledger entries + last 20 payouts.

### GET /api/v1/merchants/<id>/payouts/?status=pending&page=1

Paginated payout history for a merchant.

### GET /api/v1/merchants/<id>/ledger/?entry_type=credit&page=1

Paginated ledger history for a merchant.

---

## Project Structure

```
backend/
├── config/
│   ├── settings/
│   │   ├── base.py          # all shared settings
│   │   ├── local.py         # SQLite, CORS open, debug SQL
│   │   └── production.py    # SSL, no debug
│   ├── celery.py            # Celery app config
│   └── urls.py
├── apps/
│   ├── merchants/
│   │   ├── models.py        # Merchant, LedgerEntry
│   │   ├── serializers.py
│   │   └── views.py         # dashboard, ledger, payouts list
│   └── payouts/
│       ├── models.py        # Payout, IdempotencyKey
│       ├── state_machine.py # transition() enforcer
│       ├── idempotency.py   # get_or_create_idempotency_record()
│       ├── tasks.py         # process_payout_task, retry_stuck_payouts
│       └── views.py         # PayoutCreateView, PayoutDetailView
├── scripts/seed.py          # seed 3 merchants with credit history
├── tests/
│   ├── test_concurrency.py  # two simultaneous requests, only one wins
│   └── test_idempotency.py  # idempotency, state machine, processor unit tests
├── EXPLAINER.md             # architecture + AI audit answers
├── docker-compose.yml
└── Dockerfile
```

---

## Design Decisions

**Ledger model:** append-only, never update amounts. Balance is always
recomputed from `SUM(amount_paise)`. No cached balance field that can drift.

**Balance formula:** `SUM` of **all** entry types including `debit_held`. This
is the only formula that prevents overdraft under concurrent requests. See
EXPLAINER.md §1 for the full reasoning.

**Idempotency:** `UNIQUE(key, merchant_id)` + `SELECT FOR UPDATE` ensures no
duplicate payouts even under concurrent first-call races. Keys expire after 24
hours (configurable).

**State machine:** `VALID_TRANSITIONS` dict enforces forward-only transitions.
Any illegal move raises `ValidationError` before a single row is written.

**Fund return atomicity:** `_finalize_failure()` transitions the payout status
and creates the `debit_returned` ledger entry in a single `transaction.atomic()`
call. There is no window where funds are lost.
