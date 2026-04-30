import ssl
from .base import *  # noqa
from decouple import config

DEBUG = False

# ── Security ──────────────────────────────────────────────────────────────────
SECURE_PROXY_SSL_HEADER = ('HTTP_X_FORWARDED_PROTO', 'https')
SECURE_SSL_REDIRECT = True
SESSION_COOKIE_SECURE = True
CSRF_COOKIE_SECURE = True

CSRF_TRUSTED_ORIGINS = config(
    'CSRF_TRUSTED_ORIGINS',
    default='https://*.fly.dev,https://*.vercel.app',
    cast=lambda v: [s.strip() for s in v.split(',')],
)

# ── External PostgreSQL ───────────────────────────────────────────────────────
# Enforce SSL on the Postgres connection unless the URL already includes
# ?sslmode=disable (useful for VPC-internal connections where TLS is handled
# at the network layer).
_db = DATABASES['default']  # noqa: F405
if _db.get('ENGINE') == 'django.db.backends.postgresql':
    _db.setdefault('OPTIONS', {}).setdefault('sslmode', 'require')
    # Increase max connections for production traffic
    _db['CONN_MAX_AGE'] = 600
    _db['CONN_HEALTH_CHECKS'] = True

# ── External Redis ────────────────────────────────────────────────────────────
# rediss:// (double-s) = TLS.  Many managed providers (Upstash, Redis Cloud,
# Fly Redis) require TLS and self-signed certs, so we disable cert verification
# while still encrypting the connection.
_redis_url = REDIS_URL  # noqa: F405

if _redis_url.startswith('rediss://'):
    _ssl_opts = {'ssl_cert_reqs': ssl.CERT_NONE}

    CACHES['default']['OPTIONS']['CONNECTION_POOL_KWARGS'].update(  # noqa: F405
        {'ssl_cert_reqs': ssl.CERT_NONE}
    )

    CELERY_BROKER_USE_SSL = _ssl_opts  # noqa: F405
    CELERY_REDIS_BACKEND_USE_SSL = _ssl_opts  # noqa: F405

# Celery: brief window so tasks don't pile up on cold starts
CELERY_BROKER_TRANSPORT_OPTIONS = {
    'visibility_timeout': 3600,
    'max_retries': 3,
}
