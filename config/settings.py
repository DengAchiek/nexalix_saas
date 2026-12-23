"""
Django settings for the Nexalix Technologies SaaS platform.

All environment-specific and secret values are read from environment
variables (see ".env.example"). Nothing secret belongs in this file.
"""
import os
from pathlib import Path

import dj_database_url
from django.core.exceptions import ImproperlyConfigured
from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent
load_dotenv(BASE_DIR / ".env")


def env_bool(name, default=False):
    return os.environ.get(name, str(default)).strip().lower() in {"1", "true", "yes", "on"}


def env_list(name, default=""):
    return [item.strip() for item in os.environ.get(name, default).split(",") if item.strip()]


# ---------------------------------------------------------------------------
# Core
# ---------------------------------------------------------------------------
DEBUG = env_bool("DJANGO_DEBUG", False)
DATABASE_URL = os.environ.get("DATABASE_URL", "").strip()

# Keep the project-specific name while also accepting the conventional name
# used by several Django hosting guides, including Render's.
SECRET_KEY = (
    os.environ.get("DJANGO_SECRET_KEY", "").strip()
    or os.environ.get("SECRET_KEY", "").strip()
)
if not SECRET_KEY:
    if DEBUG:
        # Development-only fallback so a fresh checkout runs. Never used when
        # DEBUG is False.
        SECRET_KEY = "dev-only-insecure-key-do-not-use-in-production"
    else:
        raise ImproperlyConfigured("DJANGO_SECRET_KEY must be set when DJANGO_DEBUG is False.")

ALLOWED_HOSTS = env_list("DJANGO_ALLOWED_HOSTS", "localhost,127.0.0.1" if DEBUG else "")
RENDER_EXTERNAL_HOSTNAME = os.environ.get("RENDER_EXTERNAL_HOSTNAME", "").strip()
if RENDER_EXTERNAL_HOSTNAME and RENDER_EXTERNAL_HOSTNAME not in ALLOWED_HOSTS:
    ALLOWED_HOSTS.append(RENDER_EXTERNAL_HOSTNAME)

CSRF_TRUSTED_ORIGINS = env_list("DJANGO_CSRF_TRUSTED_ORIGINS")
if RENDER_EXTERNAL_HOSTNAME:
    render_origin = f"https://{RENDER_EXTERNAL_HOSTNAME}"
    if render_origin not in CSRF_TRUSTED_ORIGINS:
        CSRF_TRUSTED_ORIGINS.append(render_origin)
if not DEBUG and not DATABASE_URL:
    raise ImproperlyConfigured("DATABASE_URL must point to the managed production PostgreSQL database.")
if not DEBUG and not ALLOWED_HOSTS:
    raise ImproperlyConfigured("DJANGO_ALLOWED_HOSTS must include the production host names.")

# ---------------------------------------------------------------------------
# Applications
# ---------------------------------------------------------------------------
DJANGO_APPS = [
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
]

SHARED_APPS = [
    "apps.core",
    "apps.accounts",
    "apps.organizations",
    "apps.memberships",
    "apps.subscriptions",
    "apps.permissions",
    "apps.notifications",
    "apps.audit",
    "apps.website",
]

BUSINESS_APPS = [
    "apps.business.dashboard",
    "apps.business.finance",
    "apps.business.invoicing",
    "apps.business.customers",
    "apps.business.suppliers",
    "apps.business.inventory",
    "apps.business.analytics",
]

IMPACT_APPS = [
    "apps.impact.dashboard",
    "apps.impact.projects",
    "apps.impact.activities",
    "apps.impact.monitoring",
    "apps.impact.beneficiaries",
    "apps.impact.reporting",
    "apps.impact.grants",
    "apps.impact.gis",
]

INSTALLED_APPS = DJANGO_APPS + SHARED_APPS + BUSINESS_APPS + IMPACT_APPS

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "apps.core.middleware.ActiveOrganizationMiddleware",
    "apps.subscriptions.middleware.SubscriptionAccessMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]
if not DEBUG:
    MIDDLEWARE.insert(1, "whitenoise.middleware.WhiteNoiseMiddleware")

ROOT_URLCONF = "config.urls"
WSGI_APPLICATION = "config.wsgi.application"
ASGI_APPLICATION = "config.asgi.application"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [BASE_DIR / "templates"],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
                "apps.core.context_processors.branding",
            ],
        },
    },
]

# ---------------------------------------------------------------------------
# Database: PostgreSQL through DATABASE_URL, SQLite for first local runs
# ---------------------------------------------------------------------------
DATABASES = {
    "default": dj_database_url.parse(
        # An empty DATABASE_URL (as in a fresh ".env") also falls back to SQLite.
        DATABASE_URL or f"sqlite:///{BASE_DIR / 'db.sqlite3'}",
        conn_max_age=600,
        conn_health_checks=True,
    )
}
if not DEBUG and DATABASES["default"]["ENGINE"] != "django.db.backends.postgresql":
    raise ImproperlyConfigured("Production requires PostgreSQL; SQLite is only for local development.")
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

# ---------------------------------------------------------------------------
# Authentication
# ---------------------------------------------------------------------------
AUTH_USER_MODEL = "accounts.User"
LOGIN_URL = "accounts:login"
LOGIN_REDIRECT_URL = "accounts:workspace"
LOGOUT_REDIRECT_URL = "website:home"

AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"},
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator", "OPTIONS": {"min_length": 10}},
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
]
PASSWORD_RESET_TIMEOUT = int(os.environ.get("PASSWORD_RESET_TIMEOUT", 60 * 60 * 24 * 3))

# ---------------------------------------------------------------------------
# Internationalisation
# ---------------------------------------------------------------------------
LANGUAGE_CODE = "en-gb"
TIME_ZONE = os.environ.get("DJANGO_TIME_ZONE") or "UTC"
USE_I18N = True
USE_TZ = True

# ---------------------------------------------------------------------------
# Static and media files
# ---------------------------------------------------------------------------
STATIC_URL = "/static/"
STATICFILES_DIRS = [BASE_DIR / "static"]
STATIC_ROOT = BASE_DIR / "staticfiles"
STORAGES = {
    "default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
    "staticfiles": {
        "BACKEND": (
            "whitenoise.storage.CompressedManifestStaticFilesStorage"
            if not DEBUG else "django.contrib.staticfiles.storage.StaticFilesStorage"
        ),
    },
}

MEDIA_URL = "/media/"
MEDIA_ROOT = Path(os.environ.get("MEDIA_ROOT", BASE_DIR / "media"))

# ---------------------------------------------------------------------------
# Email (console by default; a real provider is configured in Phase 5)
# ---------------------------------------------------------------------------
EMAIL_BACKEND = os.environ.get("EMAIL_BACKEND") or (
    "django.core.mail.backends.console.EmailBackend" if DEBUG
    else "django.core.mail.backends.smtp.EmailBackend"
)
DEFAULT_FROM_EMAIL = os.environ.get("DEFAULT_FROM_EMAIL") or "webmaster@localhost"
EMAIL_HOST = os.environ.get("EMAIL_HOST", "")
EMAIL_PORT = int(os.environ.get("EMAIL_PORT", "587"))
EMAIL_HOST_USER = os.environ.get("EMAIL_HOST_USER", "")
EMAIL_HOST_PASSWORD = os.environ.get("EMAIL_HOST_PASSWORD", "")
EMAIL_USE_TLS = env_bool("EMAIL_USE_TLS", not DEBUG)
EMAIL_USE_SSL = env_bool("EMAIL_USE_SSL", False)
EMAIL_TIMEOUT = int(os.environ.get("EMAIL_TIMEOUT", "20"))
if EMAIL_USE_TLS and EMAIL_USE_SSL:
    raise ImproperlyConfigured("Configure either EMAIL_USE_TLS or EMAIL_USE_SSL, not both.")

# ---------------------------------------------------------------------------
# Subscription billing
# ---------------------------------------------------------------------------
STRIPE_SECRET_KEY = os.environ.get("STRIPE_SECRET_KEY", "").strip()
STRIPE_WEBHOOK_SECRET = os.environ.get("STRIPE_WEBHOOK_SECRET", "").strip()
PAYPAL_CLIENT_ID = os.environ.get("PAYPAL_CLIENT_ID", "").strip()
PAYPAL_CLIENT_SECRET = os.environ.get("PAYPAL_CLIENT_SECRET", "").strip()
PAYPAL_WEBHOOK_ID = os.environ.get("PAYPAL_WEBHOOK_ID", "").strip()
PAYPAL_ENVIRONMENT = os.environ.get("PAYPAL_ENVIRONMENT", "sandbox").strip().lower()
PAYPAL_PLAN_IDS = {
    "starter": os.environ.get("PAYPAL_PLAN_ID_STARTER_USD", "").strip(),
    "professional": os.environ.get("PAYPAL_PLAN_ID_PROFESSIONAL_USD", "").strip(),
    "business": os.environ.get("PAYPAL_PLAN_ID_BUSINESS_USD", "").strip(),
    "enterprise": os.environ.get("PAYPAL_PLAN_ID_ENTERPRISE_USD", "").strip(),
}
SUBSCRIPTION_TRIAL_DAYS = 10

# Mobile-money collection settings. Credentials are configured per merchant
# market in the deployment environment, never in source control.
EXCHANGE_RATE_API_KEY = os.environ.get("EXCHANGE_RATE_API_KEY", "").strip()
MPESA_ENVIRONMENT = os.environ.get("MPESA_ENVIRONMENT", "sandbox").strip().lower()
MPESA_CONSUMER_KEY = os.environ.get("MPESA_CONSUMER_KEY", "").strip()
MPESA_CONSUMER_SECRET = os.environ.get("MPESA_CONSUMER_SECRET", "").strip()
MPESA_SHORTCODE = os.environ.get("MPESA_SHORTCODE", "").strip()
MPESA_PASSKEY = os.environ.get("MPESA_PASSKEY", "").strip()
MPESA_TRANSACTION_TYPE = os.environ.get("MPESA_TRANSACTION_TYPE", "CustomerPayBillOnline").strip()
MOBILE_MONEY_CALLBACK_BASE_URL = os.environ.get("MOBILE_MONEY_CALLBACK_BASE_URL", "").strip().rstrip("/")
AIRTEL_ENVIRONMENT = os.environ.get("AIRTEL_ENVIRONMENT", "sandbox").strip().lower()
AIRTEL_CREDENTIALS = {
    country: {
        "client_id": os.environ.get(f"AIRTEL_CLIENT_ID_{country}", "").strip(),
        "client_secret": os.environ.get(f"AIRTEL_CLIENT_SECRET_{country}", "").strip(),
    }
    for country in ("KE", "UG", "RW")
}
MTN_MOMO_BASE_URL = os.environ.get(
    "MTN_MOMO_BASE_URL", "https://momoapi.momo.africa"
).strip().rstrip("/")
MTN_MOMO_CREDENTIALS = {
    country: {
        "subscription_key": os.environ.get(f"MTN_MOMO_COLLECTION_KEY_{country}", "").strip(),
        "api_user": os.environ.get(f"MTN_MOMO_API_USER_{country}", "").strip(),
        "api_key": os.environ.get(f"MTN_MOMO_API_KEY_{country}", "").strip(),
    }
    for country in ("UG", "RW", "SS")
}
MTN_MOMO_TARGET_ENVIRONMENTS = {
    "UG": "mtnuganda",
    "RW": "mtnrwanda",
    "SS": "mtnsouthsudan",
}

# ---------------------------------------------------------------------------
# Security
# ---------------------------------------------------------------------------
SESSION_COOKIE_HTTPONLY = True
SESSION_COOKIE_SAMESITE = "Lax"
CSRF_COOKIE_SAMESITE = "Lax"
X_FRAME_OPTIONS = "DENY"
SECURE_CONTENT_TYPE_NOSNIFF = True
SECURE_REFERRER_POLICY = "same-origin"

if not DEBUG:
    SECURE_SSL_REDIRECT = env_bool("DJANGO_SECURE_SSL_REDIRECT", True)
    SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
    SESSION_COOKIE_SECURE = True
    CSRF_COOKIE_SECURE = True
    SECURE_HSTS_SECONDS = int(os.environ.get("DJANGO_HSTS_SECONDS", 31536000))
    SECURE_HSTS_INCLUDE_SUBDOMAINS = env_bool("DJANGO_HSTS_INCLUDE_SUBDOMAINS", False)
    SECURE_HSTS_PRELOAD = env_bool("DJANGO_HSTS_PRELOAD", False)

# ---------------------------------------------------------------------------
# Logging
# ---------------------------------------------------------------------------
LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "formatters": {
        "standard": {"format": "{asctime} {levelname} {name}: {message}", "style": "{"},
    },
    "handlers": {
        "console": {"class": "logging.StreamHandler", "formatter": "standard"},
    },
    "root": {"handlers": ["console"], "level": os.environ.get("DJANGO_LOG_LEVEL", "INFO")},
}

# ---------------------------------------------------------------------------
# Nexalix branding and public contact details
# ---------------------------------------------------------------------------
NEXALIX = {
    "COMPANY_NAME": "Nexalix Technologies",
    "TAGLINE": "Intelligent Solutions for a Digital Future.",
    "CONTACT_EMAIL": os.environ.get("NEXALIX_CONTACT_EMAIL", ""),
    "CONTACT_PHONE": os.environ.get("NEXALIX_CONTACT_PHONE", ""),
    "CONTACT_ADDRESS": os.environ.get("NEXALIX_CONTACT_ADDRESS", ""),
}
