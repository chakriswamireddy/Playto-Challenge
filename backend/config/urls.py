from django.contrib import admin
from django.urls import path, include
from django.http import JsonResponse


def health(request):
    """
    Lightweight liveness probe — always returns 200 so Railway/load-balancers
    can confirm the process is up.
    """
    return JsonResponse({'status': 'ok'})


def health_ready(request):
    """
    Readiness probe — verifies DB and Redis connectivity.
    Returns 200 only when the service can actually handle traffic.
    """
    errors = {}

    try:
        from django.db import connection
        connection.ensure_connection()
    except Exception as exc:
        errors['db'] = str(exc)

    try:
        from django.core.cache import cache
        cache.set('_health', 1, timeout=5)
    except Exception as exc:
        errors['redis'] = str(exc)

    if errors:
        return JsonResponse({'status': 'degraded', 'errors': errors}, status=503)
    return JsonResponse({'status': 'ok', 'db': 'ok', 'redis': 'ok'})


urlpatterns = [
    path('admin/', admin.site.urls),
    path('health/', health),
    path('health/ready/', health_ready),
    path('api/v1/payouts/', include('apps.payouts.urls')),
    path('api/v1/merchants/', include('apps.merchants.urls')),
]
