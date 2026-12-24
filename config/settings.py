"""Settings come from environment variables or the .env file. See .env.example."""
import os
import secrets
import sys
from pathlib import Path

import dj_database_url
from django.core.exceptions import ImproperlyConfigured
from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent
load_dotenv(BASE_DIR / ".env")


def env(name, default=""):
    return os.environ.get(name) or default


def number(name, default):
    try:
        value = int(env(name, default))
    except ValueError:
        value = -1
    if value < 0:
        raise ImproperlyConfigured(f"{name} must be a whole number, 0 or more.")
    return value


TESTING = "test" in sys.argv
PRODUCTION = env("DJANGO_ENV") == "production"
DEBUG = env("DEBUG") == "true" and not PRODUCTION
BASE_URL = env("BASE_URL", "http://localhost:8000").rstrip("/")
TRUST_PROXY = number("TRUST_PROXY", 0)
DATA_DIR = (BASE_DIR / env("DATA_DIR", "data")).resolve()
DATA_DIR.mkdir(parents=True, exist_ok=True)

SECRET_KEY = env("SECRET_KEY")
if not SECRET_KEY:
    if PRODUCTION:
        raise ImproperlyConfigured("Set SECRET_KEY to a long random value.")
    key_file = DATA_DIR / "dev-secret-key"
    if not key_file.exists():
        key_file.write_text(secrets.token_urlsafe(50))
    SECRET_KEY = key_file.read_text()

# ---------- The store ----------
STORE_NAME = env("STORE_NAME", "TJ Publisher Ltd")
PAYSTACK_SECRET_KEY = "" if TESTING else env("PAYSTACK_SECRET_KEY").strip()
PUBLISHER_PERCENT = number("PUBLISHER_PERCENT", 30)
MIN_WITHDRAWAL = number("MIN_WITHDRAWAL", 1000) * 100  # money is kept in cents
DELIVERY_FEE = number("DELIVERY_FEE", 300) * 100
HOLD_DAYS = number("HOLD_DAYS", 7)
FEE_PAID_BY = env("FEE_PAID_BY", "publisher")
DAILY_PAYOUT_LIMIT = number("DAILY_PAYOUT_LIMIT", 300_000) * 100
PAYOUT_CHANGE_HOURS = number("PAYOUT_CHANGE_HOURS", 24)
TWO_PERSON_PAYOUTS = env("TWO_PERSON_PAYOUTS") == "true"
REQUIRE_STAFF_TWO_STEP = env("REQUIRE_STAFF_TWO_STEP", "true" if PRODUCTION else "false") == "true"
POLICIES_APPROVED = env("POLICIES_APPROVED") == "true"
COMPANY = {"reg": env("COMPANY_REG"), "address": env("COMPANY_ADDRESS"), "phone": env("CONTACT_PHONE"), "email": env("CONTACT_EMAIL")}

if PUBLISHER_PERCENT > 100:
    raise ImproperlyConfigured("PUBLISHER_PERCENT cannot be more than 100.")
if FEE_PAID_BY not in ("publisher", "shared"):
    raise ImproperlyConfigured("FEE_PAID_BY must be publisher or shared.")
if PAYSTACK_SECRET_KEY and not PAYSTACK_SECRET_KEY.startswith(("sk_test_", "sk_live_")):
    raise ImproperlyConfigured("PAYSTACK_SECRET_KEY must be the secret key: it starts with sk_test_ or sk_live_.")
if PAYSTACK_SECRET_KEY.startswith("sk_live_") and not PRODUCTION:
    raise ImproperlyConfigured("This is a live Paystack key. Use your sk_test_ key here, or set DJANGO_ENV=production on the real server.")
if PRODUCTION and not PAYSTACK_SECRET_KEY and "collectstatic" not in sys.argv:
    raise ImproperlyConfigured("PAYSTACK_SECRET_KEY is required in production: simulated payments give books away.")
if PRODUCTION and not BASE_URL.startswith("https://"):
    raise ImproperlyConfigured("BASE_URL must start with https:// in production.")

HOST = BASE_URL.split("://", 1)[-1].split("/")[0].split(":")[0]
if not PRODUCTION and HOST not in ("localhost", "127.0.0.1") and not HOST.endswith((".localhost", ".test")):
    raise ImproperlyConfigured("A public address needs DJANGO_ENV=production. Test mode gives books away and has weaker protection.")
if PRODUCTION and len(SECRET_KEY) < 40:
    raise ImproperlyConfigured("SECRET_KEY is too short. Make one with: python -c \"import secrets; print(secrets.token_urlsafe(50))\"")

# ---------- Django ----------
ALLOWED_HOSTS = [HOST] if PRODUCTION else [HOST, "localhost", "127.0.0.1", "testserver"]
CSRF_TRUSTED_ORIGINS = [BASE_URL]
CSRF_FAILURE_VIEW = "store.views.accounts.csrf_failure"
ROOT_URLCONF = "config.urls"
WSGI_APPLICATION = "config.wsgi.application"
APPEND_SLASH = False
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"
AUTH_USER_MODEL = "store.User"
LOGIN_URL = "/login"
INSTALLED_APPS = [
    "django.contrib.auth", "django.contrib.contenttypes", "django.contrib.sessions",
    "django.contrib.messages", "whitenoise.runserver_nostatic", "django.contrib.staticfiles", "django.contrib.humanize", "store",
]
MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "store.middleware.SizeLimitMiddleware",
    "whitenoise.middleware.WhiteNoiseMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
    "store.middleware.StoreMiddleware",
]
TEMPLATES = [{
    "BACKEND": "django.template.backends.django.DjangoTemplates", "APP_DIRS": True,
    "OPTIONS": {"context_processors": [
        "django.template.context_processors.request", "django.contrib.auth.context_processors.auth",
        "django.contrib.messages.context_processors.messages", "store.context.store",
    ], "builtins": ["store.templatetags.store"]},
}]

DATABASES = {"default": dj_database_url.parse(env("DATABASE_URL"), conn_max_age=60) if env("DATABASE_URL") else {
    "ENGINE": "django.db.backends.sqlite3", "NAME": DATA_DIR / "store.sqlite3",
    # IMMEDIATE makes money changes queue up instead of running at the same moment.
    "OPTIONS": {"transaction_mode": "IMMEDIATE", "timeout": 20, "init_command": "PRAGMA journal_mode=WAL; PRAGMA synchronous=NORMAL;"},
}}
AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator", "OPTIONS": {"min_length": 10}},
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator", "OPTIONS": {"user_attributes": ("email", "name")}},
]

LANGUAGE_CODE = "en-gb"
TIME_ZONE = "Africa/Nairobi"
USE_TZ = True

STATIC_URL = "/static/"
STATIC_ROOT = BASE_DIR / "staticfiles"
STORAGES = {
    "default": {"BACKEND": "django.core.files.storage.FileSystemStorage", "OPTIONS": {"location": DATA_DIR}},
    "staticfiles": {"BACKEND": "whitenoise.storage.CompressedManifestStaticFilesStorage" if PRODUCTION else "django.contrib.staticfiles.storage.StaticFilesStorage"},
}
WHITENOISE_USE_FINDERS = not PRODUCTION
WHITENOISE_AUTOREFRESH = not PRODUCTION

SESSION_COOKIE_AGE = 14 * 24 * 3600
SESSION_COOKIE_SECURE = CSRF_COOKIE_SECURE = PRODUCTION
SESSION_COOKIE_HTTPONLY = CSRF_COOKIE_HTTPONLY = True
if PRODUCTION:  # the prefix stops other subdomains from planting their own cookies
    SESSION_COOKIE_NAME, CSRF_COOKIE_NAME = "__Host-session", "__Host-csrf"
STAFF_SESSION_AGE = 8 * 3600
SECURE_REFERRER_POLICY = "same-origin"
X_FRAME_OPTIONS = "DENY"
if PRODUCTION:
    SECURE_HSTS_SECONDS = 31536000
if TRUST_PROXY:
    SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
    SECURE_SSL_REDIRECT = PRODUCTION

# Email settings are read from the environment. Emails are saved first, then sent: see store/mail.py.
EMAIL_HOST = "" if TESTING else env("EMAIL_HOST")
EMAIL_PORT = number("EMAIL_PORT", 465)
EMAIL_HOST_USER = env("EMAIL_HOST_USER")
EMAIL_HOST_PASSWORD = env("EMAIL_HOST_PASSWORD")
EMAIL_USE_SSL = env("EMAIL_SECURITY", "ssl") == "ssl"
EMAIL_USE_TLS = env("EMAIL_SECURITY", "ssl") == "tls"
EMAIL_TIMEOUT = 20
DEFAULT_FROM_EMAIL = env("MAIL_FROM")
if EMAIL_HOST and not DEFAULT_FROM_EMAIL:
    raise ImproperlyConfigured("Set MAIL_FROM to the address emails come from.")

LOGGING = {
    "version": 1, "disable_existing_loggers": False,
    "handlers": {"console": {"class": "logging.StreamHandler"}},
    "loggers": {"store": {"handlers": ["console"], "level": "INFO"}, "django.request": {"handlers": ["console"], "level": "ERROR", "propagate": False}},
}
