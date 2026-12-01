"""Django settings for United Document Library.

Everything environment-specific comes from environment variables (or backend/.env in
development). See backend/.env.example for the full list.
"""
import os
from pathlib import Path

from django.core.exceptions import ImproperlyConfigured
from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent  # backend/
REPO_DIR = BASE_DIR.parent
load_dotenv(BASE_DIR / ".env")

DEBUG = os.environ.get("DJANGO_DEBUG", "1") == "1"
SECRET_KEY = os.environ.get("DJANGO_SECRET_KEY", "")
if not SECRET_KEY:
    if not DEBUG:
        raise ImproperlyConfigured("DJANGO_SECRET_KEY must be set when DJANGO_DEBUG=0")
    SECRET_KEY = "dev-only-insecure-key"  # never used outside DEBUG

ALLOWED_HOSTS = [h for h in os.environ.get("DJANGO_ALLOWED_HOSTS", "localhost,127.0.0.1").split(",") if h]
CSRF_TRUSTED_ORIGINS = [o for o in os.environ.get("DJANGO_CSRF_TRUSTED_ORIGINS", "").split(",") if o]

INSTALLED_APPS = [
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "django.contrib.postgres",
    "rest_framework",
    "drf_spectacular",
    # United Document Library
    "core",      # shared: users, documents, revisions, nodes, blocks, audit (TL)
    "ingest",    # WS1 upload and checks
    "library",   # WS2 library, reader, organize, search
    "review",    # WS3 compare and review
    "release",   # WS4 publishing, public API, deep links, distribution, audit
    "forms",     # fillable forms sent to named recipients (TL)
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "core.input.RejectUnstorableInput",  # NUL in a path or query is a 400, not a database error
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]

ROOT_URLCONF = "config.urls"
WSGI_APPLICATION = "config.wsgi.application"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
            ],
        },
    },
]

DATABASES = {
    "default": {
        "ENGINE": "django.db.backends.postgresql",
        "NAME": os.environ.get("POSTGRES_DB", "udl"),
        "USER": os.environ.get("POSTGRES_USER", "udl"),
        "PASSWORD": os.environ.get("POSTGRES_PASSWORD", "udl"),
        "HOST": os.environ.get("POSTGRES_HOST", "localhost"),
        "PORT": os.environ.get("POSTGRES_PORT", "5432"),
        "CONN_MAX_AGE": 60,
    }
}
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

AUTH_USER_MODEL = "core.User"
AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"},
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator", "OPTIONS": {"min_length": 12}},
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
]

LANGUAGE_CODE = "en-us"
TIME_ZONE = "America/Chicago"  # effective dates switch at local midnight
USE_I18N = True
USE_TZ = True

STATIC_URL = "/static/"
STATIC_ROOT = BASE_DIR / "staticfiles"
MEDIA_URL = "/media/"
MEDIA_ROOT = Path(os.environ.get("MEDIA_ROOT") or BASE_DIR / "media")
# Each EFB consumer's outbox: the release packages picked up for it on the EFB pickup page, one
# folder per consumer, for a file-based handoff to the pilot app's team.
OUTBOX_ROOT = Path(os.environ.get("OUTBOX_ROOT") or MEDIA_ROOT / "outbox")

# A manual revision is about 5.5 MB of XML; PDF renditions are about 3.5 MB.
DATA_UPLOAD_MAX_MEMORY_SIZE = 64 * 1024 * 1024
FILE_UPLOAD_MAX_MEMORY_SIZE = 8 * 1024 * 1024

# The pairing secret this server shares with the Pilot EFB that runs with it (release/handoff.py). With it
# set, an administrator who adds a pilot app can send its new key straight to that Pilot EFB, whose back
# end collects it over the public API. Empty: off.
EFB_HANDOFF_SECRET = os.environ.get("UDL_EFB_HANDOFF_SECRET", "")

# The invitation code that unlocks the demo accounts on the sign-in page, once per device (core/demo.py).
# Empty: no device gets demo access.
DEMO_INVITE_CODE = os.environ.get("UDL_DEMO_INVITE_CODE", "")

# How a revision is named: by its effective date, in this strftime format, upper-cased (core.models).
# %b is always the English month (JAN, FEB, ...). "%d %b %Y" gives 15 JUL 2026; "%d%b%y" gives 15JUL26.
REVISION_LABEL_FORMAT = os.environ.get("UDL_REVISION_LABEL_FORMAT") or "%d %b %Y"

# Manuals marked SSI (core.ssi): only people cleared for SSI open them, every view is recorded, and
# their PDF carries a watermark. Downloads of their XML and packages are off unless this is "0".
SSI_DOWNLOADS_OFF = os.environ.get("UDL_SSI_DOWNLOADS_OFF", "1") != "0"

# The client's synthetic sample set, loaded by `manage.py load_samples`.
SAMPLE_DATA_DIR = Path(os.environ.get("SAMPLE_DATA_DIR") or REPO_DIR / "data")

REST_FRAMEWORK = {
    "DEFAULT_AUTHENTICATION_CLASSES": ["rest_framework.authentication.SessionAuthentication"],
    "DEFAULT_PERMISSION_CLASSES": ["rest_framework.permissions.IsAuthenticated"],
    "DEFAULT_SCHEMA_CLASS": "drf_spectacular.openapi.AutoSchema",
    "DEFAULT_PARSER_CLASSES": [
        "core.input.StrictJSONParser",  # NUL or an unpaired surrogate in JSON is a 400
        "rest_framework.parsers.FormParser",
        "rest_framework.parsers.MultiPartParser",
    ],
    "DEFAULT_RENDERER_CLASSES": ["rest_framework.renderers.JSONRenderer"]
    + (["rest_framework.renderers.BrowsableAPIRenderer"] if DEBUG else []),
    "DEFAULT_THROTTLE_RATES": {"login": "10/min", "invite": "10/min"},
    "EXCEPTION_HANDLER": "rest_framework.views.exception_handler",
}

SPECTACULAR_SETTINGS = {
    "TITLE": "United Document Library API",
    "DESCRIPTION": "Document owner system for pilot manuals: upload, compare, review, publish and distribute revisions.",
    "VERSION": "0.1.0",
    "SERVE_INCLUDE_SCHEMA": False,
}

# Cookies and headers
SESSION_COOKIE_HTTPONLY = True
SESSION_COOKIE_SAMESITE = "Lax"
CSRF_COOKIE_SAMESITE = "Lax"
CSRF_COOKIE_HTTPONLY = False  # the SPA reads it to send X-CSRFToken
SESSION_COOKIE_SECURE = not DEBUG
CSRF_COOKIE_SECURE = not DEBUG
SECURE_CONTENT_TYPE_NOSNIFF = True
SECURE_REFERRER_POLICY = "same-origin"
X_FRAME_OPTIONS = "DENY"
if not DEBUG:
    SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
    SECURE_HSTS_SECONDS = 60 * 60 * 24 * 30

LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "handlers": {"console": {"class": "logging.StreamHandler"}},
    "root": {"handlers": ["console"], "level": os.environ.get("DJANGO_LOG_LEVEL", "INFO")},
}
