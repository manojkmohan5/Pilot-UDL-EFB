#!/bin/sh
# Start the API for the signed-in browser tests (frontend/e2e-auth): a fresh
# database with every sample manual, throwaway demo accounts, sign-in
# required, annotation sync and device audit on, on port 8102.
#
# The accounts and their password exist only in a temporary folder. Set
# E2E_PYTHON to the backend virtual environment's interpreter if needed.
set -e
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
PY="${E2E_PYTHON:-python3}"
TMP="$(mktemp -d)"
export DJANGO_SETTINGS_MODULE=config.settings_e2e_auth
export EFB_E2E_DB="$TMP/e2e-auth.sqlite3"
export EFB_ACCOUNTS_FILE="$TMP/accounts.json"
export E2E_PASSWORD="${E2E_PASSWORD:-e2e-only-not-a-secret}"
cd "$ROOT"
(cd backend && "$PY" -c '
import django, json, os
django.setup()
from django.contrib.auth.hashers import make_password
accounts = [("P-100", "pilot", "fleet_1"), ("P-200", "pilot", "fleet_2"), ("M-001", "management", None), ("A-001", "admin", None)]
digest = make_password(os.environ["E2E_PASSWORD"])
users = [{"id": i, "role": r, "fleet": f, "password_hash": digest} for i, r, f in accounts]
with open(os.environ["EFB_ACCOUNTS_FILE"], "w") as out:
    json.dump({"users": users}, out)
')
"$PY" backend/manage.py migrate --noinput >/dev/null
for xml in sample-data/xml/*.xml; do
  "$PY" backend/manage.py ingest_xml "$xml" >/dev/null
done
for pdf in sample-data/pdf-only/*.pdf; do
  "$PY" backend/manage.py ingest_pdf "$pdf" >/dev/null
done
exec "$PY" backend/manage.py runserver 127.0.0.1:8102 --noreload
