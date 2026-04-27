from .base import *  # noqa

DEBUG = True

# Relax CORS for local frontend dev
CORS_ALLOW_ALL_ORIGINS = True

# SQLite: wait up to 30 s before giving up on a table lock.
# Without this, two concurrent threads both trying to write immediately get
# OperationalError: database table is locked, causing the concurrency test to
# see two 500s instead of one 201 + one 400.
# On PostgreSQL this option is irrelevant — row-level locking is used instead.
# SQLite concurrency fix — applies to file-based databases only.
# pytest-django uses an in-memory cache=shared URI for TransactionTestCase
# tests, where the timeout option has no effect.  Switching to a named
# file on disk lets timeout=30 work, so concurrent threads wait for the
# write lock instead of immediately crashing with OperationalError.
if DATABASES['default'].get('ENGINE') == 'django.db.backends.sqlite3':  # noqa: F405
    DATABASES['default'].setdefault('OPTIONS', {})['timeout'] = 30  # noqa: F405
    # Point the TEST database at a real file so the timeout works.
    DATABASES['default']['TEST'] = {  # noqa: F405
        'NAME': BASE_DIR / 'test_db.sqlite3',  # noqa: F405
    }

# Celery: run tasks synchronously in tests / local shell if no Redis
CELERY_TASK_ALWAYS_EAGER = False   # set True to run tasks inline (no worker needed)
CELERY_TASK_EAGER_PROPAGATES = True

# Show SQL in console during local dev
LOGGING['loggers']['django.db.backends'] = {  # noqa: F405
    'handlers': ['console'],
    'level': 'DEBUG' if DEBUG else 'WARNING',
    'propagate': False,
}
