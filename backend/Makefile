.PHONY: dev migrate seed test test-concurrent lint docker-up docker-down

# ── Local dev (SQLite, no Docker) ─────────────────────────────────────────────
dev:
	venv/Scripts/python manage.py runserver 8000

migrate:
	venv/Scripts/python manage.py makemigrations && venv/Scripts/python manage.py migrate

seed:
	venv/Scripts/python scripts/seed.py

createsuperuser:
	venv/Scripts/python manage.py createsuperuser

# ── Tests ─────────────────────────────────────────────────────────────────────
test:
	venv/Scripts/pytest tests/ -v

test-concurrent:
	venv/Scripts/pytest tests/test_concurrency.py -v -s

test-idempotency:
	venv/Scripts/pytest tests/test_idempotency.py -v -s

coverage:
	venv/Scripts/coverage run -m pytest tests/ && venv/Scripts/coverage report -m

# ── Celery (requires Redis on localhost:6379) ─────────────────────────────────
worker:
	venv/Scripts/celery -A config.celery worker --loglevel=info --pool=solo

beat:
	venv/Scripts/celery -A config.celery beat --loglevel=info

# ── Docker Compose ────────────────────────────────────────────────────────────
docker-up:
	docker-compose up --build

docker-down:
	docker-compose down -v

# ── Code quality ──────────────────────────────────────────────────────────────
lint:
	venv/Scripts/black . && venv/Scripts/flake8 apps/ tests/
