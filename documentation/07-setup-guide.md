# 7. Development Environment Setup

## Requirements

- Python 3.11 or newer (developed and tested on Python 3.13).
- PostgreSQL 14 or newer for production and recommended for development.
  SQLite works for a first local run without any setup.

## 1. Install

```bash
cd nexalix_saas
python -m venv .venv
source .venv/bin/activate            # Windows: .venv\Scripts\activate
pip install -r requirements.txt
```

## 2. Configure

```bash
cp .env.example .env                 # Windows: copy .env.example .env
```

Generate a secret key and paste it into `.env` as `DJANGO_SECRET_KEY`:

```bash
python -c "from django.core.management.utils import get_random_secret_key as k; print(k())"
```

With `DJANGO_DEBUG=True` and an empty `DATABASE_URL`, the project uses
`db.sqlite3` in the project folder.

## 3. PostgreSQL (recommended)

```sql
CREATE USER nexalix WITH PASSWORD 'choose-a-strong-password';
CREATE DATABASE nexalix OWNER nexalix;
```

Then in `.env`:

```text
DATABASE_URL=postgres://nexalix:choose-a-strong-password@localhost:5432/nexalix
```

## 4. Create the database tables and an administrator

```bash
python manage.py migrate
python manage.py createsuperuser
```

## 5. Run

```bash
python manage.py runserver
```

- Website: http://127.0.0.1:8000/
- Platform admin: http://127.0.0.1:8000/admin/

## 6. Test

```bash
python manage.py test                # all tests
python manage.py test apps.accounts  # one app
python manage.py check               # configuration check
```

## 7. After changing a model

```bash
python manage.py makemigrations
python manage.py migrate
```

## Production checklist

Set these environment variables on the server:

| Variable | Value |
| --- | --- |
| `DJANGO_DEBUG` | `False` |
| `DJANGO_SECRET_KEY` | A long random value, unique to production |
| `DJANGO_ALLOWED_HOSTS` | Your domain names |
| `DJANGO_CSRF_TRUSTED_ORIGINS` | `https://your-domain` |
| `DATABASE_URL` | PostgreSQL connection |

Then:

```bash
python manage.py check --deploy
python manage.py migrate
python manage.py collectstatic --noinput
```

With `DJANGO_DEBUG=False` the project enables HTTPS redirect, secure
cookies and HSTS. It expects to run behind a proxy that sets
`X-Forwarded-Proto`. Serve `staticfiles/` and `media/` from the web server
or object storage, run the app with Gunicorn or uWSGI, and schedule
PostgreSQL backups (`pg_dump`) with tested restores.
