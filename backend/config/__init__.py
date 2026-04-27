# Make the Celery app available when Django starts so that @shared_task
# decorators are bound to this app before any app module is imported.
from .celery import app as celery_app  # noqa: F401

__all__ = ('celery_app',)
