#!/bin/bash
set -e

PROCESS_TYPE=${1:-${PROCESS_TYPE:-web}}
export DJANGO_SETTINGS_MODULE=${DJANGO_SETTINGS_MODULE:-config.settings.production}

echo "Starting process: $PROCESS_TYPE"

# ── Wait for external database ────────────────────────────────────────────────
echo "Waiting for database..."
python - <<'EOF'
import os, sys, time, django

os.environ.setdefault(
    'DJANGO_SETTINGS_MODULE',
    os.environ.get('DJANGO_SETTINGS_MODULE', 'config.settings.production')
)
django.setup()

from django.db import connections
from django.db.utils import OperationalError

for attempt in range(1, 31):
    try:
        connections['default'].ensure_connection()
        print("Database is ready.")
        sys.exit(0)
    except OperationalError:
        print(f"Database unavailable, retrying ({attempt}/30)...")
        time.sleep(2)

print("ERROR: could not connect to the database after 60 s.")
sys.exit(1)
EOF

# ── One-time setup (web only) ─────────────────────────────────────────────────
# Worker and beat must NOT run migrations — they start concurrently with web
# and a partially-applied migration would break running tasks.
if [ "$PROCESS_TYPE" = "web" ]; then
    echo "Running Django migrations..."
    python manage.py migrate --noinput

    echo "Collecting static files..."
    python manage.py collectstatic --noinput
fi

# ── Start the requested process ───────────────────────────────────────────────
case "$PROCESS_TYPE" in
  web)
    echo "Starting Gunicorn..."
    exec gunicorn config.wsgi:application \
        --bind "0.0.0.0:${PORT:-8000}" \
        --workers "${WEB_CONCURRENCY:-2}" \
        --log-level info \
        --access-logfile -
    ;;
  worker)
    echo "Starting Celery worker (with embedded beat)..."
    exec celery -A config.celery worker \
        --beat \
        --loglevel=info \
        --pool=solo \
        --scheduler django_celery_beat.schedulers:DatabaseScheduler
    ;;
  *)
    echo "Unknown PROCESS_TYPE: $PROCESS_TYPE  (expected: web | worker)"
    exit 1
    ;;
esac
