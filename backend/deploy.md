1. Install and authenticate

Install CLI:

npm install -g @railway/cli

Login:

railway login

This opens a browser for auth.

2. Initialize or link your project

If this is a new project:

railway init

If you already created a project in the dashboard:

railway link

This connects your local repo to Railway.

3. Add services (important limitation)

Here’s the catch:

Railway CLI does not fully support creating multiple services in one command.

You still need to:

Either create services once in UI
Or use CLI repeatedly with service context switching
4. Deploy Web service via CLI

Set environment variables:

railway variables set PROCESS_TYPE=web
railway variables set DJANGO_SETTINGS_MODULE=config.settings.production
railway variables set DJANGO_SECRET_KEY=your_secret

Deploy:

railway up

This builds Docker and deploys your web container.

5. Create Worker and Beat services (practical approach)
Option A (recommended)

Create them once in UI, then use CLI to deploy.

After creation, switch service:

railway service

Select worker

Then:

railway variables set PROCESS_TYPE=worker
railway up

Repeat for beat:

railway variables set PROCESS_TYPE=beat
railway up

6. Plugins (Postgres + Redis)

CLI support exists but is not as smooth as UI.

You can try:

railway add

Then choose:

PostgreSQL
Redis

But most developers add these once via UI since:

It’s faster
Ensures correct env injection (DATABASE_URL, REDIS_URL)
7. Environment sharing across services

Instead of duplicating variables, use references like your doc :

DATABASE_URL=${{Postgres.DATABASE_URL}}
REDIS_URL=${{Redis.REDIS_URL}}

In CLI, you typically set these per service.

8. Logs and debugging

From terminal:

railway logs

Switch service first:

railway service

Then check logs for:

web → Gunicorn running
worker → “celery ready”
beat → scheduler started