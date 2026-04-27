# Playto Payout Engine — Backend Implementation Plan

> Stack: Django + DRF · PostgreSQL (Neon) · Amazon SQS + Lambda (background workers) · Python 3.11+

---

## Project Structure

```
playto-backend/
├── config/
│   ├── __init__.py
│   ├── settings/
│   │   ├── base.py
│   │   ├── local.py
│   │   └── production.py
│   ├── urls.py
│   └── wsgi.py
├── apps/
│   ├── merchants/
│   │   ├── models.py        # Merchant, LedgerEntry
│   │   ├── serializers.py
│   │   ├── views.py
│   │   └── urls.py
│   ├── payouts/
│   │   ├── models.py        # Payout, IdempotencyKey
│   │   ├── serializers.py
│   │   ├── views.py
│   │   ├── state_machine.py
│   │   └── urls.py
│   └── workers/
│       ├── sqs_consumer.py  # Lambda handler
│       ├── payout_processor.py
│       └── retry_handler.py
├── scripts/
│   └── seed.py
├── tests/
│   ├── test_concurrency.py
│   └── test_idempotency.py
├── lambda/
│   └── handler.py           # AWS Lambda entry point
├── requirements.txt
├── requirements-dev.txt
├── .env.example
├── Makefile
└── README.md
```

---

## Environment Setup

### 1. Prerequisites

```bash
python --version   # 3.11+
pip --version
aws --version      # AWS CLI v2
```

### 2. Clone & Virtual Environment

```bash
git clone https://github.com/YOUR_USERNAME/playto-payout-engine.git
cd playto-payout-engine

python -m venv venv
source venv/bin/activate        # Linux/Mac
# venv\Scripts\activate         # Windows
```

### 3. Install Dependencies

```bash
pip install -r requirements.txt
```

**requirements.txt**
```
django==4.2.11
djangorestframework==3.15.1
psycopg2-binary==2.9.9
boto3==1.34.0
python-decouple==3.8
django-cors-headers==4.3.1
gunicorn==21.2.0
dj-database-url==2.1.0
```

**requirements-dev.txt**
```
pytest==8.1.0
pytest-django==4.8.0
pytest-xdist==3.5.0          # parallel test runner for concurrency tests
factory-boy==3.3.0
coverage==7.4.0
black==24.3.0
```

### 4. Environment Variables

Create `.env` from `.env.example`:

```bash
cp .env.example .env
```

**.env**
```
# Django
DJANGO_SECRET_KEY=your-secret-key-here
DJANGO_DEBUG=True
DJANGO_ALLOWED_HOSTS=localhost,127.0.0.1

# Neon PostgreSQL
DATABASE_URL=postgresql://username:password@ep-xxx.us-east-2.aws.neon.tech/playto?sslmode=require

# AWS SQS
AWS_ACCESS_KEY_ID=your-access-key
AWS_SECRET_ACCESS_KEY=your-secret-key
AWS_DEFAULT_REGION=ap-south-1
SQS_PAYOUT_QUEUE_URL=https://sqs.ap-south-1.amazonaws.com/YOUR_ACCOUNT_ID/playto-payouts
SQS_RETRY_QUEUE_URL=https://sqs.ap-south-1.amazonaws.com/YOUR_ACCOUNT_ID/playto-payout-retries

# Idempotency
IDEMPOTENCY_KEY_TTL_HOURS=24

# Payout Simulation
PAYOUT_SUCCESS_RATE=70
PAYOUT_FAILURE_RATE=20
# 10% hang (implied)

# Processing Timeout (seconds before retry)
PAYOUT_PROCESSING_TIMEOUT_SECONDS=30
PAYOUT_MAX_RETRY_ATTEMPTS=3
```

### 5. Neon DB Setup

1. Go to [neon.tech](https://neon.tech) → Create project `playto-payout`
2. Copy the connection string → paste as `DATABASE_URL` in `.env`
3. Neon gives you a **free serverless Postgres** instance — no local Postgres needed

```bash
# Apply migrations
python manage.py migrate

# Seed merchants
python manage.py runscript seed   # or: python scripts/seed.py
```

### 6. AWS SQS Setup

```bash
# Create main payout queue
aws sqs create-queue \
  --queue-name playto-payouts \
  --attributes VisibilityTimeout=60,MessageRetentionPeriod=86400

# Create retry/dead-letter queue
aws sqs create-queue \
  --queue-name playto-payout-retries \
  --attributes VisibilityTimeout=120

# Note the queue URLs — paste into .env
```

### 7. Run Development Server

```bash
python manage.py runserver 8000
```

---

## Phase 1 — Data Models & Migrations

**Goal:** Correct money-safe schema before any API code.

### 1.1 Merchant & LedgerEntry

```python
# apps/merchants/models.py
from django.db import models

class Merchant(models.Model):
    name = models.CharField(max_length=255)
    email = models.EmailField(unique=True)
    created_at = models.DateTimeField(auto_now_add=True)

    def available_balance_paise(self):
        """
        DB-level aggregation — never Python arithmetic on fetched rows.
        Credits minus debits, excluding held (pending) amounts.
        """
        from django.db.models import Sum, Q
        result = self.ledger_entries.aggregate(
            total=Sum(
                'amount_paise',
                filter=Q(entry_type__in=['credit', 'debit_settled', 'debit_returned'])
            )
        )
        return result['total'] or 0

    def held_balance_paise(self):
        """Funds locked in pending payouts."""
        from django.db.models import Sum
        result = self.ledger_entries.filter(
            entry_type='debit_held'
        ).aggregate(total=Sum('amount_paise'))
        return abs(result['total'] or 0)

    def __str__(self):
        return self.name


class LedgerEntry(models.Model):
    ENTRY_TYPES = [
        ('credit', 'Credit'),            # customer payment in
        ('debit_held', 'Debit Held'),    # funds locked on payout request
        ('debit_settled', 'Debit Settled'),  # payout succeeded (negative)
        ('debit_returned', 'Debit Returned'), # payout failed, funds back (positive)
    ]

    merchant = models.ForeignKey(
        Merchant, on_delete=models.PROTECT, related_name='ledger_entries'
    )
    payout = models.ForeignKey(
        'payouts.Payout', null=True, blank=True,
        on_delete=models.PROTECT, related_name='ledger_entries'
    )
    amount_paise = models.BigIntegerField()   # positive=credit, negative=debit
    entry_type = models.CharField(max_length=20, choices=ENTRY_TYPES)
    description = models.CharField(max_length=500)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-created_at']
        indexes = [
            models.Index(fields=['merchant', 'entry_type']),
        ]
```

**Key design decisions:**
- `amount_paise` is always a `BigIntegerField` — not Float, not Decimal
- Positive = money in (credits, returned funds), Negative = money out (debits)
- Balance is **always derived** from ledger entries at query time — no cached balance field that can drift
- `debit_held` represents funds locked for a pending payout (reduces available balance)
- `debit_returned` reverses a `debit_held` on failure (adds back to available)

---

### 1.2 Payout & IdempotencyKey

```python
# apps/payouts/models.py
import uuid
from django.db import models
from django.utils import timezone


class Payout(models.Model):
    class Status(models.TextChoices):
        PENDING = 'pending', 'Pending'
        PROCESSING = 'processing', 'Processing'
        COMPLETED = 'completed', 'Completed'
        FAILED = 'failed', 'Failed'

    # Valid state transitions — enforced in state_machine.py
    VALID_TRANSITIONS = {
        Status.PENDING: [Status.PROCESSING],
        Status.PROCESSING: [Status.COMPLETED, Status.FAILED],
        Status.COMPLETED: [],   # terminal
        Status.FAILED: [],      # terminal
    }

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    merchant = models.ForeignKey(
        'merchants.Merchant', on_delete=models.PROTECT, related_name='payouts'
    )
    amount_paise = models.BigIntegerField()
    bank_account_id = models.CharField(max_length=255)
    status = models.CharField(
        max_length=20, choices=Status.choices, default=Status.PENDING
    )
    attempt_count = models.PositiveSmallIntegerField(default=0)
    processing_started_at = models.DateTimeField(null=True, blank=True)
    completed_at = models.DateTimeField(null=True, blank=True)
    failure_reason = models.CharField(max_length=500, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        indexes = [
            models.Index(fields=['merchant', 'status']),
            models.Index(fields=['status', 'processing_started_at']),
        ]

    def __str__(self):
        return f"Payout {self.id} | {self.merchant.name} | {self.amount_paise}p | {self.status}"


class IdempotencyKey(models.Model):
    key = models.CharField(max_length=255)
    merchant = models.ForeignKey(
        'merchants.Merchant', on_delete=models.CASCADE
    )
    payout = models.ForeignKey(
        Payout, null=True, blank=True, on_delete=models.SET_NULL
    )
    request_hash = models.CharField(max_length=64)   # SHA-256 of request body
    response_body = models.JSONField()
    response_status = models.PositiveSmallIntegerField()
    created_at = models.DateTimeField(auto_now_add=True)
    expires_at = models.DateTimeField()

    class Meta:
        unique_together = [('key', 'merchant')]
        indexes = [
            models.Index(fields=['key', 'merchant']),
            models.Index(fields=['expires_at']),
        ]
```

### 1.3 Run Migrations

```bash
python manage.py makemigrations merchants payouts
python manage.py migrate
```

---

## Phase 2 — Payout Request API

**Goal:** Idempotent, concurrency-safe POST endpoint.

### 2.1 State Machine

```python
# apps/payouts/state_machine.py
from django.core.exceptions import ValidationError
from .models import Payout


def transition(payout: Payout, new_status: str) -> Payout:
    """
    Enforce valid transitions. Raises ValidationError on illegal moves.
    Must be called inside a database transaction.
    """
    allowed = Payout.VALID_TRANSITIONS.get(payout.status, [])
    if new_status not in allowed:
        raise ValidationError(
            f"Illegal transition: {payout.status} → {new_status}"
        )
    payout.status = new_status
    return payout
```

### 2.2 Idempotency Middleware Logic

```python
# apps/payouts/idempotency.py
import hashlib, json
from datetime import timedelta
from django.utils import timezone
from django.db import transaction
from .models import IdempotencyKey


def get_or_create_idempotency_record(key: str, merchant, request_body: dict):
    """
    Returns (idempotency_record, is_new).
    Uses select_for_update to handle concurrent first-calls.
    """
    request_hash = hashlib.sha256(
        json.dumps(request_body, sort_keys=True).encode()
    ).hexdigest()

    with transaction.atomic():
        try:
            record = (
                IdempotencyKey.objects
                .select_for_update()
                .get(key=key, merchant=merchant)
            )
            # Key exists — check expiry
            if record.expires_at < timezone.now():
                record.delete()
                raise IdempotencyKey.DoesNotExist
            return record, False
        except IdempotencyKey.DoesNotExist:
            record = IdempotencyKey.objects.create(
                key=key,
                merchant=merchant,
                request_hash=request_hash,
                response_body={},       # populated after payout creation
                response_status=0,
                expires_at=timezone.now() + timedelta(hours=24),
            )
            return record, True
```

### 2.3 Payout View (the critical part)

```python
# apps/payouts/views.py
import uuid, boto3, json
from django.db import transaction
from django.db.models import Sum, Q
from django.conf import settings
from rest_framework.views import APIView
from rest_framework.response import Response
from rest_framework import status

from apps.merchants.models import Merchant, LedgerEntry
from .models import Payout, IdempotencyKey
from .serializers import PayoutSerializer
from .idempotency import get_or_create_idempotency_record


class PayoutCreateView(APIView):

    def post(self, request):
        idempotency_key = request.headers.get('Idempotency-Key')
        if not idempotency_key:
            return Response(
                {'error': 'Idempotency-Key header is required'},
                status=status.HTTP_400_BAD_REQUEST
            )

        merchant_id = request.data.get('merchant_id')
        amount_paise = request.data.get('amount_paise')
        bank_account_id = request.data.get('bank_account_id')

        try:
            merchant = Merchant.objects.get(id=merchant_id)
        except Merchant.DoesNotExist:
            return Response({'error': 'Merchant not found'}, status=404)

        request_body = {
            'amount_paise': amount_paise,
            'bank_account_id': bank_account_id,
        }

        idem_record, is_new = get_or_create_idempotency_record(
            idempotency_key, merchant, request_body
        )

        # Duplicate request — return cached response
        if not is_new:
            return Response(
                idem_record.response_body,
                status=idem_record.response_status
            )

        # First-time request — create payout atomically
        try:
            with transaction.atomic():
                # SELECT FOR UPDATE locks this merchant's row
                # preventing concurrent balance reads on same merchant
                locked_merchant = (
                    Merchant.objects.select_for_update().get(id=merchant.id)
                )

                # Balance calculation at DB level
                balance_data = LedgerEntry.objects.filter(
                    merchant=locked_merchant
                ).aggregate(
                    available=Sum(
                        'amount_paise',
                        filter=Q(entry_type__in=[
                            'credit', 'debit_settled', 'debit_returned'
                        ])
                    )
                )
                available = balance_data['available'] or 0

                if amount_paise > available:
                    resp_body = {'error': 'Insufficient balance'}
                    idem_record.response_body = resp_body
                    idem_record.response_status = 400
                    idem_record.save()
                    return Response(resp_body, status=400)

                # Create payout
                payout = Payout.objects.create(
                    merchant=locked_merchant,
                    amount_paise=amount_paise,
                    bank_account_id=bank_account_id,
                    status=Payout.Status.PENDING,
                )

                # Hold funds in ledger
                LedgerEntry.objects.create(
                    merchant=locked_merchant,
                    payout=payout,
                    amount_paise=-amount_paise,    # negative = debit
                    entry_type='debit_held',
                    description=f'Funds held for payout {payout.id}',
                )

                # Enqueue to SQS
                _enqueue_payout(str(payout.id))

                resp_body = PayoutSerializer(payout).data
                idem_record.payout = payout
                idem_record.response_body = resp_body
                idem_record.response_status = 201
                idem_record.save()

                return Response(resp_body, status=201)

        except Exception as e:
            # Clean up idempotency record so the client can retry
            idem_record.delete()
            return Response({'error': str(e)}, status=500)


def _enqueue_payout(payout_id: str):
    sqs = boto3.client('sqs', region_name=settings.AWS_DEFAULT_REGION)
    sqs.send_message(
        QueueUrl=settings.SQS_PAYOUT_QUEUE_URL,
        MessageBody=json.dumps({'payout_id': payout_id, 'attempt': 1}),
        MessageGroupId='payouts',       # if using FIFO queue
    )
```

### 2.4 URLs

```python
# apps/payouts/urls.py
from django.urls import path
from .views import PayoutCreateView, PayoutDetailView, PayoutListView

urlpatterns = [
    path('', PayoutCreateView.as_view(), name='payout-create'),
    path('<uuid:pk>/', PayoutDetailView.as_view(), name='payout-detail'),
]

# config/urls.py
from django.urls import path, include

urlpatterns = [
    path('api/v1/payouts/', include('apps.payouts.urls')),
    path('api/v1/merchants/', include('apps.merchants.urls')),
]
```

---

## Phase 3 — Background Worker (SQS + Lambda)

**Goal:** Process payouts asynchronously via AWS Lambda polling SQS.

### 3.1 Architecture

```
POST /api/v1/payouts
        │
        ▼
   Django API → enqueue message → [SQS Queue: playto-payouts]
                                          │
                              AWS Lambda polls every 30s
                                          │
                              Lambda processes payout
                              (70% success / 20% fail / 10% hang)
                                          │
                         ┌────────────────┴───────────────┐
                    completed                           failed
                  (ledger finalized)           (held funds returned)
                                                         │
                                              [SQS Retry Queue]
                                           (exponential backoff)
```

### 3.2 Lambda Handler

```python
# lambda/handler.py
import json, os, random, django
from datetime import timedelta

# Bootstrap Django inside Lambda
os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'config.settings.production')
django.setup()

from django.db import transaction
from django.utils import timezone
from apps.payouts.models import Payout
from apps.merchants.models import LedgerEntry
from apps.payouts.state_machine import transition


def handler(event, context):
    """
    AWS Lambda entry point. Triggered by SQS event source mapping.
    Each record = one payout message.
    """
    for record in event.get('Records', []):
        body = json.loads(record['body'])
        payout_id = body['payout_id']
        attempt = body.get('attempt', 1)

        try:
            process_payout(payout_id, attempt)
        except Exception as e:
            print(f"[ERROR] Payout {payout_id} attempt {attempt} failed: {e}")
            # Raising re-queues message in SQS (visibility timeout)
            raise

    return {'statusCode': 200}


def process_payout(payout_id: str, attempt: int):
    with transaction.atomic():
        try:
            payout = Payout.objects.select_for_update().get(id=payout_id)
        except Payout.DoesNotExist:
            print(f"[WARN] Payout {payout_id} not found, skipping")
            return

        # Skip if already terminal
        if payout.status in [Payout.Status.COMPLETED, Payout.Status.FAILED]:
            print(f"[INFO] Payout {payout_id} already terminal: {payout.status}")
            return

        # Transition to processing
        transition(payout, Payout.Status.PROCESSING)
        payout.attempt_count = attempt
        payout.processing_started_at = timezone.now()
        payout.save(update_fields=['status', 'attempt_count', 'processing_started_at'])

    # --- Simulate bank settlement (outside transaction) ---
    outcome = simulate_bank_settlement()

    if outcome == 'hang':
        # Do nothing — retry handler will pick this up after timeout
        print(f"[HANG] Payout {payout_id} hung in processing")
        return

    with transaction.atomic():
        payout = Payout.objects.select_for_update().get(id=payout_id)

        if outcome == 'success':
            transition(payout, Payout.Status.COMPLETED)
            payout.completed_at = timezone.now()
            payout.save(update_fields=['status', 'completed_at'])

            # Finalize ledger: convert held → settled
            LedgerEntry.objects.filter(
                payout=payout,
                entry_type='debit_held'
            ).update(entry_type='debit_settled')

            print(f"[SUCCESS] Payout {payout_id} completed")

        elif outcome == 'failure':
            _fail_and_return_funds(payout, reason='Bank settlement declined')
            print(f"[FAIL] Payout {payout_id} failed")


def _fail_and_return_funds(payout: Payout, reason: str):
    """
    Atomically:
    1. Transition payout to failed
    2. Return held funds to merchant balance
    Must be called inside transaction.atomic()
    """
    transition(payout, Payout.Status.FAILED)
    payout.failure_reason = reason
    payout.save(update_fields=['status', 'failure_reason'])

    # Create return entry (positive amount = funds back)
    LedgerEntry.objects.create(
        merchant=payout.merchant,
        payout=payout,
        amount_paise=payout.amount_paise,
        entry_type='debit_returned',
        description=f'Funds returned for failed payout {payout.id}',
    )


def simulate_bank_settlement() -> str:
    roll = random.randint(1, 100)
    if roll <= 70:
        return 'success'
    elif roll <= 90:
        return 'failure'
    else:
        return 'hang'
```

### 3.3 Retry Handler (Stuck Payouts)

```python
# apps/workers/retry_handler.py
"""
Separate Lambda or scheduled EventBridge rule (every 60 seconds).
Finds payouts stuck in 'processing' and retries or fails them.
"""
import boto3, json, os, django
from datetime import timedelta

os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'config.settings.production')
django.setup()

from django.db import transaction
from django.utils import timezone
from django.conf import settings
from apps.payouts.models import Payout
from lambda.handler import _fail_and_return_funds


def handler(event, context):
    timeout_threshold = timezone.now() - timedelta(
        seconds=settings.PAYOUT_PROCESSING_TIMEOUT_SECONDS  # 30s
    )
    max_attempts = settings.PAYOUT_MAX_RETRY_ATTEMPTS        # 3

    stuck_payouts = Payout.objects.filter(
        status=Payout.Status.PROCESSING,
        processing_started_at__lt=timeout_threshold,
    )

    sqs = boto3.client('sqs', region_name=settings.AWS_DEFAULT_REGION)

    for payout in stuck_payouts:
        with transaction.atomic():
            locked = Payout.objects.select_for_update().get(id=payout.id)

            # Double-check still stuck (might have completed between query and lock)
            if locked.status != Payout.Status.PROCESSING:
                continue

            if locked.attempt_count >= max_attempts:
                _fail_and_return_funds(locked, reason='Max retry attempts exceeded')
                print(f"[TIMEOUT] Payout {locked.id} failed after {max_attempts} attempts")
            else:
                # Re-enqueue with incremented attempt and exponential delay
                next_attempt = locked.attempt_count + 1
                delay_seconds = min(2 ** next_attempt, 900)  # max 15 min SQS delay
                sqs.send_message(
                    QueueUrl=settings.SQS_PAYOUT_QUEUE_URL,
                    MessageBody=json.dumps({
                        'payout_id': str(locked.id),
                        'attempt': next_attempt,
                    }),
                    DelaySeconds=delay_seconds,
                )
                # Reset to pending so Lambda picks it fresh
                locked.status = Payout.Status.PENDING
                locked.save(update_fields=['status'])
                print(f"[RETRY] Payout {locked.id} re-queued (attempt {next_attempt})")
```

### 3.4 Deploy Lambda

```bash
# Package Lambda with dependencies
pip install -r requirements.txt -t lambda_package/
cp -r apps config lambda/ lambda_package/
cd lambda_package && zip -r ../lambda.zip .

# Deploy
aws lambda create-function \
  --function-name playto-payout-processor \
  --runtime python3.11 \
  --handler handler.handler \
  --zip-file fileb://lambda.zip \
  --role arn:aws:iam::YOUR_ACCOUNT:role/playto-lambda-role \
  --environment Variables="{
    DATABASE_URL=postgresql://...,
    DJANGO_SETTINGS_MODULE=config.settings.production
  }" \
  --timeout 30

# Attach SQS as event source
aws lambda create-event-source-mapping \
  --function-name playto-payout-processor \
  --event-source-arn arn:aws:sqs:ap-south-1:YOUR_ACCOUNT:playto-payouts \
  --batch-size 5

# Deploy retry handler as second Lambda
aws lambda create-function \
  --function-name playto-payout-retry-handler \
  --handler retry_handler.handler \
  ...

# Schedule retry handler every 60 seconds via EventBridge
aws events put-rule \
  --name playto-retry-rule \
  --schedule-expression "rate(1 minute)"
```

---

## Phase 4 — Merchant API

```python
# apps/merchants/views.py
from rest_framework.views import APIView
from rest_framework.response import Response
from .models import Merchant, LedgerEntry
from apps.payouts.models import Payout
from .serializers import MerchantSerializer, LedgerEntrySerializer
from apps.payouts.serializers import PayoutSerializer


class MerchantDashboardView(APIView):
    def get(self, request, merchant_id):
        try:
            merchant = Merchant.objects.get(id=merchant_id)
        except Merchant.DoesNotExist:
            return Response({'error': 'Not found'}, status=404)

        recent_entries = merchant.ledger_entries.select_related('payout')[:20]
        recent_payouts = merchant.payouts.order_by('-created_at')[:20]

        return Response({
            'merchant': MerchantSerializer(merchant).data,
            'available_balance_paise': merchant.available_balance_paise(),
            'held_balance_paise': merchant.held_balance_paise(),
            'recent_entries': LedgerEntrySerializer(recent_entries, many=True).data,
            'recent_payouts': PayoutSerializer(recent_payouts, many=True).data,
        })
```

---

## Phase 5 — Seed Script

```python
# scripts/seed.py
import os, django
os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'config.settings.local')
django.setup()

from apps.merchants.models import Merchant, LedgerEntry

MERCHANTS = [
    {'name': 'Riya Designs Studio', 'email': 'riya@riyadesigns.in'},
    {'name': 'CodeCraft Labs', 'email': 'hello@codecraftlabs.io'},
    {'name': 'Priya Content Co', 'email': 'priya@priyacontent.com'},
]

CREDITS = [
    # (merchant_email, amount_paise, description)
    ('riya@riyadesigns.in', 500_000, 'Client payment: Logo design USD 600'),
    ('riya@riyadesigns.in', 350_000, 'Client payment: Brand kit USD 420'),
    ('riya@riyadesigns.in', 200_000, 'Client payment: Banner set USD 240'),
    ('hello@codecraftlabs.io', 1_000_000, 'Client payment: API project USD 1200'),
    ('hello@codecraftlabs.io', 800_000, 'Client payment: React dashboard USD 960'),
    ('priya@priyacontent.com', 250_000, 'Client payment: Blog series USD 300'),
    ('priya@priyacontent.com', 175_000, 'Client payment: Newsletter USD 210'),
]

for data in MERCHANTS:
    merchant, created = Merchant.objects.get_or_create(
        email=data['email'], defaults={'name': data['name']}
    )
    if created:
        print(f"Created merchant: {merchant.name}")

for email, amount, desc in CREDITS:
    merchant = Merchant.objects.get(email=email)
    LedgerEntry.objects.create(
        merchant=merchant,
        amount_paise=amount,
        entry_type='credit',
        description=desc,
    )
    print(f"  Credited {amount}p to {merchant.name}")

print("\nSeed complete.")
```

---

## Phase 6 — Tests

### 6.1 Concurrency Test

```python
# tests/test_concurrency.py
import threading
import pytest
from django.test import TestCase
from apps.merchants.models import Merchant, LedgerEntry
from apps.payouts.models import Payout


@pytest.mark.django_db(transaction=True)
class TestConcurrentPayouts(TestCase):

    def setUp(self):
        self.merchant = Merchant.objects.create(
            name='Test Merchant', email='test@test.com'
        )
        # Give merchant 100 rupees = 10,000 paise
        LedgerEntry.objects.create(
            merchant=self.merchant,
            amount_paise=10_000,
            entry_type='credit',
            description='Test credit',
        )

    def test_two_concurrent_60_rupee_requests_only_one_succeeds(self):
        """
        Merchant has 10,000 paise. Two simultaneous 6,000 paise requests.
        Exactly 1 should succeed, 1 should fail with insufficient balance.
        """
        from django.test import Client
        results = []
        client = Client()

        def make_request(idempotency_key):
            response = client.post(
                '/api/v1/payouts/',
                data={
                    'merchant_id': self.merchant.id,
                    'amount_paise': 6_000,
                    'bank_account_id': 'HDFC0001234',
                },
                content_type='application/json',
                headers={'Idempotency-Key': idempotency_key},
            )
            results.append(response.status_code)

        t1 = threading.Thread(target=make_request, args=('key-001',))
        t2 = threading.Thread(target=make_request, args=('key-002',))
        t1.start(); t2.start()
        t1.join(); t2.join()

        successes = results.count(201)
        failures = results.count(400)

        assert successes == 1, f"Expected 1 success, got {successes}"
        assert failures == 1, f"Expected 1 failure, got {failures}"
        assert Payout.objects.filter(merchant=self.merchant).count() == 1
```

### 6.2 Idempotency Test

```python
# tests/test_idempotency.py
import pytest
from django.test import TestCase, Client
from apps.merchants.models import Merchant, LedgerEntry
from apps.payouts.models import Payout


@pytest.mark.django_db(transaction=True)
class TestIdempotency(TestCase):

    def setUp(self):
        self.merchant = Merchant.objects.create(
            name='Idem Merchant', email='idem@test.com'
        )
        LedgerEntry.objects.create(
            merchant=self.merchant,
            amount_paise=50_000,
            entry_type='credit',
            description='Test credit',
        )
        self.client = Client()

    def _make_payout_request(self, key):
        return self.client.post(
            '/api/v1/payouts/',
            data={
                'merchant_id': self.merchant.id,
                'amount_paise': 10_000,
                'bank_account_id': 'SBI0001234',
            },
            content_type='application/json',
            headers={'Idempotency-Key': key},
        )

    def test_same_idempotency_key_returns_same_response(self):
        r1 = self._make_payout_request('same-key-123')
        r2 = self._make_payout_request('same-key-123')

        assert r1.status_code == 201
        assert r2.status_code == 201
        assert r1.json()['id'] == r2.json()['id']
        assert Payout.objects.filter(merchant=self.merchant).count() == 1

    def test_different_keys_create_different_payouts(self):
        r1 = self._make_payout_request('key-aaa')
        r2 = self._make_payout_request('key-bbb')

        assert r1.status_code == 201
        assert r2.status_code == 201
        assert r1.json()['id'] != r2.json()['id']
        assert Payout.objects.filter(merchant=self.merchant).count() == 2

    def test_idempotency_key_scoped_per_merchant(self):
        merchant2 = Merchant.objects.create(
            name='Other Merchant', email='other@test.com'
        )
        LedgerEntry.objects.create(
            merchant=merchant2, amount_paise=50_000,
            entry_type='credit', description='Credit'
        )
        r1 = self._make_payout_request('shared-key')
        r2 = self.client.post(
            '/api/v1/payouts/',
            data={
                'merchant_id': merchant2.id,
                'amount_paise': 10_000,
                'bank_account_id': 'SBI0001234',
            },
            content_type='application/json',
            headers={'Idempotency-Key': 'shared-key'},
        )
        # Same key, different merchants = different payouts
        assert r1.json()['id'] != r2.json()['id']

    def test_missing_idempotency_key_returns_400(self):
        r = self.client.post(
            '/api/v1/payouts/',
            data={'merchant_id': self.merchant.id, 'amount_paise': 5000},
            content_type='application/json',
        )
        assert r.status_code == 400
```

---

## Phase 7 — EXPLAINER.md Answers

Document these as you code — this is where you get filtered in/out.

```markdown
# EXPLAINER.md

## 1. The Ledger

Balance query:
LedgerEntry.objects.filter(merchant=merchant).aggregate(
    available=Sum('amount_paise', filter=Q(entry_type__in=['credit', 'debit_settled', 'debit_returned']))
)

Why this model: Credits and debits are immutable events, never updated.
Balance is always derived — never stored as a mutable field that can drift.
amount_paise is BigIntegerField (paise integer) with positive = in, negative = out.

## 2. The Lock

Code that prevents overdraw:
    locked_merchant = Merchant.objects.select_for_update().get(id=merchant.id)
    balance_data = LedgerEntry.objects.filter(merchant=locked_merchant).aggregate(...)

Relies on: PostgreSQL row-level lock (SELECT FOR UPDATE).
The merchant row is locked for the duration of the transaction.
A second concurrent request blocks at select_for_update() until the first commits.
This makes check-then-deduct atomic at the database level, not Python level.

## 3. The Idempotency

get_or_create_idempotency_record() uses select_for_update() on the IdempotencyKey table.
If a key exists and is not expired, returns the cached response immediately.
If a first request is in-flight when the second arrives: the second blocks on the
select_for_update lock. When the first commits, the second sees the record and returns
the same response. The response is stored on the record before the outer transaction commits.

## 4. The State Machine

VALID_TRANSITIONS dict in Payout model defines allowed transitions.
transition() raises ValidationError for any move not in the allowed list.
completed → pending: not in VALID_TRANSITIONS[completed] (empty list) → rejected.
failed → completed: not in VALID_TRANSITIONS[failed] (empty list) → rejected.
Called inside transaction.atomic() so rejection rolls back any partial changes.

## 5. The AI Audit

AI wrote this balance check:
    merchant = Merchant.objects.get(id=merchant_id)
    balance = sum(e.amount_paise for e in merchant.ledger_entries.all())
    if amount > balance: ...

What is wrong: fetches all ledger rows into Python, sums in memory.
Race condition: two requests both fetch the same balance before either deducts.
Also not using select_for_update so no lock is held during the check.

Replaced with:
    with transaction.atomic():
        locked_merchant = Merchant.objects.select_for_update().get(id=merchant_id)
        result = LedgerEntry.objects.filter(merchant=locked_merchant).aggregate(
            available=Sum('amount_paise', filter=Q(entry_type__in=[...]))
        )
```

---

## Makefile (convenience)

```makefile
.PHONY: dev migrate seed test lint

dev:
	python manage.py runserver 8000

migrate:
	python manage.py makemigrations && python manage.py migrate

seed:
	python scripts/seed.py

test:
	pytest tests/ -v

test-concurrent:
	pytest tests/test_concurrency.py -v -s

lint:
	black . && flake8 .

deploy-lambda:
	pip install -r requirements.txt -t lambda_package/
	cp -r apps config lambda lambda_package/
	cd lambda_package && zip -r ../lambda.zip . && cd ..
	aws lambda update-function-code --function-name playto-payout-processor --zip-file fileb://lambda.zip
```

---

## Deployment (Render/Railway)

```yaml
# render.yaml
services:
  - type: web
    name: playto-backend
    env: python
    buildCommand: pip install -r requirements.txt && python manage.py migrate
    startCommand: gunicorn config.wsgi:application --bind 0.0.0.0:$PORT
    envVars:
      - key: DATABASE_URL
        value: postgresql://...   # Neon URL
      - key: DJANGO_SECRET_KEY
        generateValue: true
      - key: AWS_ACCESS_KEY_ID
        value: ...
      - key: AWS_SECRET_ACCESS_KEY
        value: ...
      - key: SQS_PAYOUT_QUEUE_URL
        value: https://sqs.ap-south-1.amazonaws.com/...
```
