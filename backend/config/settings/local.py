from .base import *  # noqa

DEBUG = True

# Relax CORS for local frontend dev
CORS_ALLOW_ALL_ORIGINS = True

# SQLite-only tweaks: when DATABASE_URL points to an external Postgres these
# blocks are skipped automatically because the ENGINE won't match sqlite3.
if DATABASES['default'].get('ENGINE') == 'django.db.backends.sqlite3':  # noqa: F405
    # Wait up to 30 s on table locks so concurrent test threads don't crash.
    DATABASES['default'].setdefault('OPTIONS', {})['timeout'] = 30  # noqa: F405
    DATABASES['default']['TEST'] = {  # noqa: F405
        'NAME': BASE_DIR / 'test_db.sqlite3',  # noqa: F405
    }

CELERY_TASK_ALWAYS_EAGER = False
CELERY_TASK_EAGER_PROPAGATES = True

LOGGING['loggers']['django.db.backends'] = {  # noqa: F405
    'handlers': ['console'],
    'level': 'DEBUG' if DEBUG else 'WARNING',
    'propagate': False,
}
