"""Settings for the browser regression tests (frontend/e2e).

Same as the normal settings, but the database is a throwaway file named by
EFB_E2E_DB so the tests never touch backend/db.sqlite3. The write features stay
off, as in a default install.
"""

import os

from .settings import *  # noqa: F401,F403

DATABASES = {
    "default": {
        "ENGINE": "django.db.backends.sqlite3",
        "NAME": os.environ["EFB_E2E_DB"],
        "OPTIONS": {"timeout": 20, "transaction_mode": "IMMEDIATE"},
    }
}

# The browser regression tests read without signing in.
EFB_READING_REQUIRES_SIGN_IN = False
# A fixed day, so FM-S100 Rev 2 stays current and Rev 3 upcoming (Rev 3 takes
# effect on 2026-12-01) and the tests do not change with the calendar.
EFB_FIXED_TODAY = os.environ.get("EFB_FIXED_TODAY", "2026-11-29")
