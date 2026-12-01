import json
import os
from pathlib import Path

from config.database import database_settings


BASE_DIR = Path(__file__).resolve().parent.parent

SECRET_KEY = "django-insecure-local-development-only"
DEBUG = True
ALLOWED_HOSTS = ["127.0.0.1", "localhost", "testserver"]

INSTALLED_APPS = [
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "rest_framework",
    "rest_framework.authtoken",
    "documents",
    "udl_integration",
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "documents.api_errors.ApiNotFoundMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]

ROOT_URLCONF = "config.urls"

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

WSGI_APPLICATION = "config.wsgi.application"
ASGI_APPLICATION = "config.asgi.application"

# SQLite unless DATABASE_URL or the POSTGRES_* variables select PostgreSQL.
DATABASES = {"default": database_settings(os.environ, BASE_DIR)}

AUTH_PASSWORD_VALIDATORS = [
    {
        "NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator",
    },
    {
        "NAME": "django.contrib.auth.password_validation.MinimumLengthValidator",
    },
    {
        "NAME": "django.contrib.auth.password_validation.CommonPasswordValidator",
    },
    {
        "NAME": "django.contrib.auth.password_validation.NumericPasswordValidator",
    },
]

LANGUAGE_CODE = "en-us"
TIME_ZONE = "UTC"
USE_I18N = True
USE_TZ = True

STATIC_URL = "static/"
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

#EFB Authentication Settings
EFB_SESSION_DAYS = int(os.environ.get("EFB_SESSION_DAYS", "30"))

# Read access (documents/access.py). Enforced on the server for every read
# endpoint; the frontend never decides who sees what.
#
# Unsigned reads are always refused here. There is deliberately no environment
# variable to turn this off: only the browser-test settings module
# (config/settings_e2e.py) and the test runner open reading.
EFB_READING_REQUIRES_SIGN_IN = True
# The sign-in accounts (generate_demo_accounts.py writes this file).
EFB_ACCOUNTS_FILE = os.environ.get(
    "EFB_ACCOUNTS_FILE", str(BASE_DIR / "auth_data" / "demo_accounts.json")
)
# Account fleet -> XML <applicability> value. Documents marked ALL are for
# every fleet. Override with JSON, e.g. '{"fleet_1": "SAMPLE-100"}'.
EFB_FLEET_APPLICABILITY = json.loads(
    os.environ.get(
        "EFB_FLEET_APPLICABILITY",
        '{"fleet_1": "SAMPLE-100", "fleet_2": "SAMPLE-200"}',
    )
)
# Roles that may open superseded revisions. Comma-separated.
EFB_HISTORY_ROLES = tuple(
    role.strip()
    for role in os.environ.get("EFB_HISTORY_ROLES", "admin").split(",")
    if role.strip()
)
# While a released revision is not yet effective: "show-upcoming" lists it as
# upcoming next to the current one (Team A specification v1.0); "current-only"
# hides it from readers without history access until its effective date.
EFB_OVERLAP_POLICY = os.environ.get("EFB_OVERLAP_POLICY", "show-upcoming").strip()
if EFB_OVERLAP_POLICY not in {"show-upcoming", "current-only"}:
    raise ValueError("EFB_OVERLAP_POLICY must be show-upcoming or current-only.")

REST_FRAMEWORK = {
    "DEFAULT_RENDERER_CLASSES": ["rest_framework.renderers.JSONRenderer"],
    "DEFAULT_PARSER_CLASSES": ["rest_framework.parsers.JSONParser"],
    "DEFAULT_AUTHENTICATION_CLASSES": [],
    # Each endpoint sets its own authentication: read views check access in
    # documents/access.py, writes use documents/permissions.py.
    "DEFAULT_PERMISSION_CLASSES": ["rest_framework.permissions.AllowAny"],
    "EXCEPTION_HANDLER": "documents.api_errors.api_exception_handler",
}

# Endpoints that write data are off unless switched on, and then need a token
# (see documents/permissions.py). Set to "1" to enable.
def _flag(name: str) -> bool:
    return os.environ.get(name, "").strip().lower() in {"1", "true", "yes", "on"}


EFB_AUTHORING_ENABLED = _flag("EFB_AUTHORING_ENABLED")
EFB_ANNOTATION_SYNC_ENABLED = _flag("EFB_ANNOTATION_SYNC_ENABLED")
EFB_DEVICE_AUDIT_ENABLED = _flag("EFB_DEVICE_AUDIT_ENABLED")


# Admin portal (Team A) integration: see docs/team-a-integration.md.
# The consumer token is a server-side secret: never commit it, never send it
# to the browser, never log it.
UDL_INTEGRATION_ENABLED = _flag("UDL_INTEGRATION_ENABLED")
UDL_BASE_URL = os.environ.get("UDL_BASE_URL", "").strip().rstrip("/")
UDL_EFB_TOKEN = os.environ.get("UDL_EFB_TOKEN", "").strip()
# The pairing secret shared with United Document Library (udl_integration/handoff.py). With it set, this
# server collects the consumer key UDL's administrator sends it, so UDL_EFB_TOKEN can stay unset.
UDL_EFB_HANDOFF_SECRET = os.environ.get("UDL_EFB_HANDOFF_SECRET", "").strip()
UDL_REQUEST_TIMEOUT = float(os.environ.get("UDL_REQUEST_TIMEOUT", "30"))
UDL_DOWNLOAD_TIMEOUT = float(os.environ.get("UDL_DOWNLOAD_TIMEOUT", "300"))
UDL_POLL_INTERVAL = int(os.environ.get("UDL_POLL_INTERVAL", "45"))
UDL_MAX_RETRIES = int(os.environ.get("UDL_MAX_RETRIES", "3"))
UDL_MAX_PACKAGE_BYTES = int(os.environ.get("UDL_MAX_PACKAGE_BYTES", str(64 * 1024 * 1024)))
UDL_MAX_UNCOMPRESSED_BYTES = int(os.environ.get("UDL_MAX_UNCOMPRESSED_BYTES", str(256 * 1024 * 1024)))
UDL_MAX_INSTALL_ATTEMPTS = int(os.environ.get("UDL_MAX_INSTALL_ATTEMPTS", "5"))
# Seconds before an abandoned synchronization lease (crashed process) can be taken over.
UDL_SYNC_LOCK_SECONDS = int(os.environ.get("UDL_SYNC_LOCK_SECONDS", "900"))
# Installed package files. Must be inside the project folder (the PDF reader
# only serves files from known folders under it).
UDL_STORE_DIR = os.environ.get("UDL_STORE_DIR", str(BASE_DIR / "udl_store"))
# Effective dates change at midnight in this zone (integration spec 5.2, 6).
EFB_REVISION_TIME_ZONE = os.environ.get("EFB_REVISION_TIME_ZONE", "America/Chicago")

# Content tests run with open reading; access tests switch sign-in back on.
TEST_RUNNER = "config.test_runner.EfbTestRunner"
