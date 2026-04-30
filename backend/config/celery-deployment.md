# Railway Deployment Guide

## Architecture

Three Railway services share the same Docker image. Only the `PROCESS_TYPE`
environment variable differs between them.

```
Railway Project
├── web     (PROCESS_TYPE=web)     — Gunicorn + Django, exposed on $PORT
├── worker  (PROCESS_TYPE=worker)  — Celery worker, processes background tasks
├── beat    (PROCESS_TYPE=beat)    — Celery beat, fires periodic tasks
├── Postgres plugin                — DATABASE_URL injected automatically
└── Redis plugin                   — REDIS_URL injected automatically
```

---

## Step 1 — Add plugins

In your Railway project, click **New** → **Database**:

1. Add **PostgreSQL** → Railway sets `DATABASE_URL` on every service automatically
2. Add **Redis**      → Railway sets `REDIS_URL` on every service automatically

---

## Step 2 — Create the web service

1. **New** → **GitHub Repo** → select this repo
2. Set **Root Directory** to `backend`
3. Railway detects `railway.toml` and uses the Dockerfile automatically
4. Set these environment variables:

```
DJANGO_SETTINGS_MODULE  = config.settings.production
DJANGO_SECRET_KEY       = <long random string>
DJANGO_ALLOWED_HOSTS    = your-app.up.railway.app
CSRF_TRUSTED_ORIGINS    = https://your-app.up.railway.app
PROCESS_TYPE            = web
```

5. Deploy → Railway runs `bash entrypoint.sh`, which:
   - Waits for the DB to be ready
   - Runs `python manage.py migrate`
   - Runs `python manage.py collectstatic`
   - Starts Gunicorn on `$PORT`

---

## Step 3 — Create the worker service

1. **New** → **GitHub Repo** → same repo
2. **Root Directory** = `backend`
3. Environment variables — use **Reference Variables** to share from the web service:

```
DJANGO_SETTINGS_MODULE  = ${{web.DJANGO_SETTINGS_MODULE}}
DJANGO_SECRET_KEY       = ${{web.DJANGO_SECRET_KEY}}
DJANGO_ALLOWED_HOSTS    = ${{web.DJANGO_ALLOWED_HOSTS}}
DATABASE_URL            = ${{Postgres.DATABASE_URL}}
REDIS_URL               = ${{Redis.REDIS_URL}}
PROCESS_TYPE            = worker
```

4. **No public port** needed — workers don't serve HTTP
5. Deploy → entrypoint starts `celery worker`

---

## Step 4 — Create the beat service

Same as worker, except:

```
PROCESS_TYPE = beat
```

Beat runs one instance only. In Railway, set **Replicas = 1** to prevent
duplicate periodic tasks.

---

## Step 5 — Validate

After all three services are green:

**Check worker is connected:**
```
# In Railway worker service logs, you should see:
[INFO/MainProcess] Connected to redis://...
[INFO/MainProcess] celery@... ready.
```

**Send a test task from Django shell:**
```bash
# Railway web service → Connect → Shell
python manage.py shell
>>> from apps.payouts.tasks import retry_stuck_payouts
>>> retry_stuck_payouts.delay()
```
Then check worker logs for `Task received` and `Task succeeded`.

**Check health endpoints:**
```
GET https://your-app.up.railway.app/health/        → {"status": "ok"}
GET https://your-app.up.railway.app/health/ready/  → {"status": "ok", "db": "ok", "redis": "ok"}
```

---

## Environment variable reference

| Variable | Where to set | Example value |
|---|---|---|
| `DJANGO_SETTINGS_MODULE` | all services | `config.settings.production` |
| `DJANGO_SECRET_KEY` | all services | 50-char random string |
| `DJANGO_ALLOWED_HOSTS` | web | `your-app.up.railway.app` |
| `CSRF_TRUSTED_ORIGINS` | web | `https://your-app.up.railway.app` |
| `DATABASE_URL` | auto (Postgres plugin) | `postgresql://...` |
| `REDIS_URL` | auto (Redis plugin) | `redis://...` or `rediss://...` |
| `PROCESS_TYPE` | per service | `web` / `worker` / `beat` |
| `WEB_CONCURRENCY` | web (optional) | `2` |
| `PORT` | auto (Railway) | `8000` |

---

## TLS notes

- **Postgres**: append `?sslmode=require` to `DATABASE_URL` if your provider
  requires it. The production settings enforce this automatically.
- **Redis TLS**: use `rediss://` (double-s). The production settings
  automatically configure `ssl_cert_reqs=CERT_NONE` for managed providers
  that use self-signed certificates.
