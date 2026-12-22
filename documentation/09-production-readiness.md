# Production readiness

The app now has a Gunicorn WSGI target, a Docker image, WhiteNoise static-file
serving, database readiness endpoints, console logging, and production cookie,
HTTPS, and HSTS controls. Deployment still needs a managed PostgreSQL database,
durable media storage, real email credentials, and an operator-managed secret.

## Required environment

Set these values in the hosting provider's secret/environment settings. Do not
copy a development `.env` into production.

```text
DJANGO_DEBUG=False
DJANGO_SECRET_KEY=<unique high-entropy value>
DJANGO_ALLOWED_HOSTS=app.example.com
DJANGO_CSRF_TRUSTED_ORIGINS=https://app.example.com
DATABASE_URL=<managed PostgreSQL connection URL>
EMAIL_BACKEND=django.core.mail.backends.smtp.EmailBackend
EMAIL_HOST=<provider SMTP host>
EMAIL_PORT=587
EMAIL_HOST_USER=<provider user>
EMAIL_HOST_PASSWORD=<provider secret>
EMAIL_USE_TLS=True
DEFAULT_FROM_EMAIL=<verified sender address>
```

Generate a secret key with:

```bash
python -c "from django.core.management.utils import get_random_secret_key as key; print(key())"
```

`SECRET_KEY` is also accepted for hosting guides that use that conventional
variable name. On Render, the service's `RENDER_EXTERNAL_HOSTNAME` is added to
`ALLOWED_HOSTS` and `CSRF_TRUSTED_ORIGINS` automatically. Add any custom domain
to `DJANGO_ALLOWED_HOSTS` and `DJANGO_CSRF_TRUSTED_ORIGINS` yourself.

The app assumes TLS terminates at a trusted reverse proxy and reads
`X-Forwarded-Proto`. Restrict direct access to the app server so clients cannot
forge that header. `DJANGO_SECURE_SSL_REDIRECT` defaults to `True` in
production. Only set `DJANGO_HSTS_INCLUDE_SUBDOMAINS=True` after every
subdomain is HTTPS-only. Leave `DJANGO_HSTS_PRELOAD=False` unless the domain is
ready for browser preload requirements.

## Build and release

The included Docker image runs as an unprivileged user. Its entrypoint applies
migrations, collects static assets, and then starts Gunicorn. This supports the
current single-instance Render deployment. When scaling to multiple instances,
move migrations to a platform pre-deploy/release command so only one process
applies them per release.

```bash
docker build -t nexalix-saas .
docker run --rm -p 8000:8000 --env-file .env.production nexalix-saas
```

The `Procfile` provides a `release` command for platforms that support release
phases. For another platform, run:

```bash
python manage.py migrate
python manage.py collectstatic --noinput
gunicorn config.wsgi:application --bind 0.0.0.0:8000 --workers 3 --timeout 60
```

Before release, run:

```bash
python manage.py check --deploy
python manage.py makemigrations --check --dry-run
```

`/health/live` reports process liveness. `/health/ready` also checks the
database connection and returns HTTP 503 when the database is unavailable.
Neither endpoint returns exception details or tenant data.

## Backups, monitoring, and uploaded files

- Enable automated PostgreSQL backups and point-in-time recovery with the
  database provider. Define a retention window, then periodically restore a
  backup to a separate database and verify migrations and representative
  records.
- Send application stdout and stderr to the hosting log service. Alert on
  sustained HTTP 5xx responses, database readiness failures, and worker
  restarts. Keep log retention and access limited to operations staff.
- The default media directory is local `media/`. Mount a durable volume and
  set `MEDIA_ROOT`, or configure an object-storage backend before production
  use. The container filesystem is not durable across replacements.
- Static assets use WhiteNoise's compressed manifest storage. Build and release
  with `collectstatic`; missing static references fail during collection.
- Do not run the public app with SQLite, `DEBUG=True`, a development secret,
  console email, or an empty `DJANGO_ALLOWED_HOSTS` value in production.
