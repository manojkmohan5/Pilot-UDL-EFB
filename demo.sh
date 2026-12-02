#!/usr/bin/env bash
# United Document Library + Pilot EFB on macOS (or Linux), as one system. The counterpart of demo.ps1 (Windows).
#
#   ./demo.sh bootstrap       From a fresh clone to a rehearsal-ready demo: setup + synthetic data + start + the Pilot EFB
#                             connection + the 12-revision demonstration state (about 2 to 5 minutes)
#   ./demo.sh setup           Checks tools, creates the state directory, own PostgreSQL cluster, generated credentials,
#                             Python environments, web packages and builds. Refuses if the state directory exists.
#   ./demo.sh start | stop [all] | status | verify | credentials
#   ./demo.sh reset --yes     Stops this demo and deletes ITS OWN state directory and runtime data (nothing else)
#
# State: $DEMO_HOME (default <repo>/.demo, git-ignored): PostgreSQL cluster, media, outbox, logs, pids, secrets.env.
# Secrets are generated at setup with a CSPRNG into $DEMO_HOME/secrets.env (mode 600); nothing secret is committed,
# printed or passed on a command line. Ports (override with DEMO_*_PORT): front page 5180, Pilot EFB 5183, UDL 5184,
# UDL API 8010, Pilot EFB API 8011, PostgreSQL 5436. It only ever signals the PIDs it recorded.
# Gitignored files outside $DEMO_HOME that the apps require in the checkout: efb/backend/db.sqlite3, udl_store/, auth_data/.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
STATE="${DEMO_HOME:-$ROOT/.demo}"
HOME_PORT="${DEMO_HOME_PORT:-5180}"
EFB_WEB_PORT="${DEMO_EFB_WEB_PORT:-5183}"
UDL_WEB_PORT="${DEMO_UDL_WEB_PORT:-5184}"
UDL_API_PORT="${DEMO_UDL_API_PORT:-8010}"
EFB_API_PORT="${DEMO_EFB_API_PORT:-8011}"
PG_PORT="${DEMO_PG_PORT:-5436}"
POLL_INTERVAL="${DEMO_POLL_INTERVAL:-30}"
PG_USER=udl; PG_DB=udl
SECRETS="$STATE/secrets.env"; PIDS="$STATE/pids"; LOGS="$STATE/logs"
UDL_PY="$ROOT/udl/backend/.venv/bin/python"; EFB_PY="$ROOT/efb/backend/.venv/bin/python"
SERVICES="udl-api efb-api efb-sync udl-web efb-web home"

say() { printf '%s\n' "$*"; }
die() { printf 'ERROR: %s\n' "$*" >&2; exit 1; }

# ---------- prerequisites: say exactly what is missing; never install anything ----------
find_python() {
  local c v
  for c in python3.11 python3.12 python3.13 python3; do
    command -v "$c" >/dev/null 2>&1 || continue
    v="$("$c" -c 'import sys; print("%d.%d" % sys.version_info[:2])')"
    case "$v" in 3.11|3.12|3.13) command -v "$c"; return 0;; esac
  done
  return 1
}
find_pg_bin() {
  local d p
  if command -v pg_ctl >/dev/null 2>&1 && command -v initdb >/dev/null 2>&1; then dirname "$(command -v pg_ctl)"; return 0; fi
  p="$(brew --prefix postgresql@17 2>/dev/null || true)"; [ -n "$p" ] && [ -x "$p/bin/pg_ctl" ] && { printf '%s\n' "$p/bin"; return 0; }
  for d in /opt/homebrew/opt/postgresql@17/bin /usr/local/opt/postgresql@17/bin /opt/homebrew/opt/postgresql@16/bin \
           /usr/local/opt/postgresql@16/bin /usr/lib/postgresql/17/bin /usr/lib/postgresql/16/bin; do
    [ -x "$d/pg_ctl" ] && [ -x "$d/initdb" ] && { printf '%s\n' "$d"; return 0; }
  done
  return 1
}
check_tools() {
  local missing=() major
  find_python >/dev/null || missing+=("Python 3.11, 3.12 or 3.13 (macOS: brew install python@3.11)")
  if command -v node >/dev/null 2>&1; then
    major="$(node -p 'process.versions.node.split(".")[0]')"; [ "$major" -ge 20 ] || missing+=("Node.js 20 or newer, found $(node --version) (macOS: brew install node@22)")
  else missing+=("Node.js 20 or newer (macOS: brew install node@22)"); fi
  command -v npm >/dev/null 2>&1 || missing+=("npm (comes with Node.js)")
  command -v curl >/dev/null 2>&1 || missing+=("curl")
  command -v lsof >/dev/null 2>&1 || missing+=("lsof")
  PGBIN="$(find_pg_bin)" || missing+=("PostgreSQL 16 or 17 (macOS: brew install postgresql@17)")
  if [ ${#missing[@]} -gt 0 ]; then
    printf 'Missing prerequisites (nothing was installed; install them, then run again):\n' >&2
    printf '  - %s\n' "${missing[@]}" >&2; exit 1
  fi
}

# ---------- helpers ----------
port_busy() { lsof -nP -iTCP:"$1" -sTCP:LISTEN >/dev/null 2>&1; }
secret() { LC_ALL=C tr -dc 'A-Za-z0-9' </dev/urandom | head -c "${1:-24}" || true; }
load_secrets() { [ -f "$SECRETS" ] || die "No credentials at $SECRETS. Run ./demo.sh setup (or bootstrap) first."; set -a; . "$SECRETS"; set +a; }
pg_running() { "$PGBIN/pg_isready" -q -h 127.0.0.1 -p "$PG_PORT"; }
psql_run() { PGPASSWORD="$PG_PASSWORD" "$PGBIN/psql" -h 127.0.0.1 -p "$PG_PORT" -U "$PG_USER" -X -q "$@"; }
http_code() { curl -s -o /dev/null -m 4 -w '%{http_code}' "$1" || true; }
running() { [ -f "$PIDS/$1.pid" ] && kill -0 "$(cat "$PIDS/$1.pid")" 2>/dev/null; }
any_running() { local n; for n in $SERVICES; do running "$n" && return 0; done; return 1; }
launch() { local name=$1 dir=$2; shift 2; ( cd "$dir" || exit 1; nohup "$@" >"$LOGS/$name.log" 2>&1 & echo $! >"$PIDS/$name.pid" ); }
phase() { PHASE_T=$SECONDS; printf -- '- %s\n' "$1"; }
phase_done() { printf '    (%ss)\n' "$((SECONDS - PHASE_T))"; }

udl_env() {
  export POSTGRES_DB=$PG_DB POSTGRES_USER=$PG_USER POSTGRES_PASSWORD="$PG_PASSWORD" POSTGRES_HOST=127.0.0.1 POSTGRES_PORT=$PG_PORT
  export MEDIA_ROOT="$STATE/udl-media" OUTBOX_ROOT="$STATE/outbox" DJANGO_ALLOWED_HOSTS=localhost,127.0.0.1 DJANGO_DEBUG=1
  export UDL_SAMPLE_PASSWORD UDL_DEMO_INVITE_CODE="$INVITE_CODE" UDL_SUPER_ADMIN_USERNAME=super.admin
  export UDL_SUPER_ADMIN_PASSWORD="$UDL_SUPER_PASSWORD" UDL_SSI_DOWNLOADS_OFF=1 PYTHONUNBUFFERED=1 UDL_EFB_HANDOFF_SECRET="$HANDOFF_SECRET"
}
efb_env() {
  export UDL_INTEGRATION_ENABLED=1 UDL_BASE_URL=http://127.0.0.1:$UDL_API_PORT UDL_POLL_INTERVAL=$POLL_INTERVAL
  export EFB_ANNOTATION_SYNC_ENABLED=1 EFB_DEVICE_AUDIT_ENABLED=1 PYTHONUNBUFFERED=1 UDL_EFB_HANDOFF_SECRET="$HANDOFF_SECRET"
}
start_pg() {
  pg_running && return 0
  port_busy "$PG_PORT" && die "Port $PG_PORT is in use by something that is not this demo's PostgreSQL. Set DEMO_PG_PORT to a free port."
  # TCP on 127.0.0.1 only: no unix socket, so a repository path with spaces or a long path cannot break it
  "$PGBIN/pg_ctl" -D "$STATE/pgdata" -o "-p $PG_PORT -c listen_addresses=127.0.0.1 -c unix_socket_directories=" \
    -l "$LOGS/postgres.log" start -w >/dev/null || die "PostgreSQL did not start. See $LOGS/postgres.log"
}
need_setup() {
  local f
  for f in "$UDL_PY" "$EFB_PY" "$SECRETS" "$STATE/pgdata/PG_VERSION" "$ROOT/efb/frontend/dist/index.html" "$ROOT/home/dist/index.html" \
           "$ROOT/efb/backend/auth_data/demo_accounts.json"; do
    [ -e "$f" ] || die "Setup is not finished (missing $f). Run ./demo.sh setup first."
  done
}
bootstrap_py() { "$UDL_PY" "$ROOT/scripts/demo_bootstrap.py" --root "$ROOT" --secrets "$SECRETS" --udl "http://127.0.0.1:$UDL_API_PORT" \
  --efb "http://127.0.0.1:$EFB_API_PORT" --efb-web "http://127.0.0.1:$EFB_WEB_PORT" --poll-interval "$POLL_INTERVAL" --expect-installed "${DEMO_EXPECT_INSTALLED:-12}" "$@"; }

# Never overwrite another run's runtime data: these three items live in the checkout (the apps require that), so
# a checkout that already has them but no state directory belongs to another run.
guard_existing_runtime_data() {
  local item found=()
  for item in efb/backend/db.sqlite3 efb/backend/udl_store efb/backend/auth_data; do [ -e "$ROOT/$item" ] && found+=("$item"); done
  if [ ${#found[@]} -gt 0 ]; then
    printf 'ERROR: this checkout already has runtime data from another run: %s\n' "${found[*]}" >&2
    printf '       They belong to something else (a demo started by hand or by another copy), and %s is not in use here.\n' "$STATE" >&2
    printf '       Nothing was changed. Use a fresh clone, or move or delete those items yourself.\n' >&2
    exit 1
  fi
}

# ---------- commands ----------
cmd_setup() {
  check_tools
  [ ! -e "$STATE" ] || die "$STATE already exists. Setup does not touch an existing state directory. Use ./demo.sh start, or ./demo.sh reset --yes to delete it and begin again."
  guard_existing_runtime_data
  local py; py="$(find_python)"
  say "Python: $py   Node: $(node --version)   PostgreSQL tools: $PGBIN"
  umask 077; mkdir -p "$STATE" "$PIDS" "$LOGS" "$STATE/udl-media" "$STATE/outbox"; chmod 700 "$STATE"
  phase "Generating credentials (CSPRNG) into $SECRETS"
  { printf 'PG_PASSWORD=%s\n' "$(secret 28)"; printf 'UDL_SAMPLE_PASSWORD=%s\n' "$(secret 20)"; printf 'UDL_SUPER_PASSWORD=%s\n' "$(secret 20)"
    printf 'EFB_DEMO_PASSWORD=%s\n' "$(secret 20)"; printf 'HANDOFF_SECRET=%s\n' "$(secret 40)"; printf 'INVITE_CODE=UDL-%s\n' "$(secret 10)"; } >"$SECRETS"
  chmod 600 "$SECRETS"; umask 022; phase_done
  load_secrets
  phase "Creating this demo's own PostgreSQL cluster (port $PG_PORT)"
  local pwf; pwf="$(mktemp "$STATE/.pw.XXXXXX")"; printf '%s' "$PG_PASSWORD" >"$pwf"
  "$PGBIN/initdb" -D "$STATE/pgdata" -U "$PG_USER" --pwfile="$pwf" -A scram-sha-256 -E UTF8 >"$LOGS/initdb.log" 2>&1 || { rm -f "$pwf"; die "initdb failed. See $LOGS/initdb.log"; }
  rm -f "$pwf"; phase_done
  local app
  for app in udl efb; do
    phase "$app: Python environment and packages"
    [ -x "$ROOT/$app/backend/.venv/bin/python" ] || "$py" -m venv "$ROOT/$app/backend/.venv"
    "$ROOT/$app/backend/.venv/bin/python" -m pip install -q --disable-pip-version-check -r "$ROOT/$app/backend/requirements.txt" >"$LOGS/pip-$app.log" 2>&1 \
      || die "pip failed for $app. See $LOGS/pip-$app.log"; phase_done
  done
  local d
  for d in udl/frontend efb/frontend home; do
    phase "$d: web packages (npm ci)"
    ( cd "$ROOT/$d" && npm ci --no-audit --no-fund --loglevel=error >"$LOGS/npm-${d//\//-}.log" 2>&1 ) || die "npm ci failed in $d. See $LOGS/npm-${d//\//-}.log"; phase_done
  done
  phase "Pilot EFB: its four demo accounts"
  ( cd "$ROOT/efb/backend" && rm -rf auth_data && "$EFB_PY" generate_demo_accounts.py >/dev/null ); phase_done
  phase "Pilot EFB: building the pilot app"
  ( cd "$ROOT/efb/frontend" && VITE_AUTH_MODE=api VITE_DATA_SOURCE=api npm run build >"$LOGS/build-efb.log" 2>&1 ) || die "EFB build failed. See $LOGS/build-efb.log"; phase_done
  phase "Front page: building it"
  ( cd "$ROOT/home" && npm run build >"$LOGS/build-home.log" 2>&1 ) || die "Front page build failed. See $LOGS/build-home.log"; phase_done
  say "Setup is done. Credentials: $SECRETS (mode 600; ./demo.sh credentials). Next: ./demo.sh bootstrap or start."
}

init_data() {
  need_setup; load_secrets; start_pg
  phase "Creating UDL's database"
  psql_run -d postgres -c "DROP DATABASE IF EXISTS $PG_DB WITH (FORCE);" -c "CREATE DATABASE $PG_DB;"; phase_done
  ( udl_env; cd "$ROOT/udl/backend"
    phase "UDL: tables";                "$UDL_PY" manage.py migrate --noinput >"$LOGS/udl-migrate.log" 2>&1; phase_done
    phase "UDL: sample manuals";        "$UDL_PY" manage.py load_samples >"$LOGS/udl-samples.log" 2>&1; phase_done
    phase "UDL: sample forms, super admin"; "$UDL_PY" manage.py seed_sample_forms >>"$LOGS/udl-samples.log" 2>&1
    "$UDL_PY" manage.py ensure_super_admin --set-password >>"$LOGS/udl-samples.log" 2>&1; phase_done )
  ( efb_env; cd "$ROOT/efb/backend"
    rm -f db.sqlite3 db.sqlite3-journal db.sqlite3-wal db.sqlite3-shm; rm -rf udl_store
    phase "Pilot EFB: empty library, no key yet"; "$EFB_PY" manage.py migrate --noinput >"$LOGS/efb-migrate.log" 2>&1; phase_done )
}

cmd_start() {
  need_setup; load_secrets
  any_running && die "Part of the demo is already running. ./demo.sh status shows it; ./demo.sh stop stops it."
  [ -f "$ROOT/efb/backend/db.sqlite3" ] || die "There is no demo data yet. Run ./demo.sh bootstrap."
  local p; for p in "$HOME_PORT" "$EFB_WEB_PORT" "$UDL_WEB_PORT" "$UDL_API_PORT" "$EFB_API_PORT"; do
    port_busy "$p" && die "Port $p is in use. Close that program, or choose other ports with the DEMO_*_PORT variables."; done
  start_pg; mkdir -p "$PIDS" "$LOGS"
  phase "Starting the six services"
  ( udl_env; launch udl-api "$ROOT/udl/backend" "$UDL_PY" manage.py runserver 127.0.0.1:$UDL_API_PORT --noreload )
  ( efb_env; launch efb-api "$ROOT/efb/backend" "$EFB_PY" manage.py runserver 127.0.0.1:$EFB_API_PORT --noreload
             launch efb-sync "$ROOT/efb/backend" "$EFB_PY" -u manage.py udl_sync --loop )
  ( export UDL_API_TARGET=http://127.0.0.1:$UDL_API_PORT
    launch udl-web "$ROOT/udl/frontend" node node_modules/vite/bin/vite.js --host 127.0.0.1 --port "$UDL_WEB_PORT" --strictPort )
  ( export API_PROXY_TARGET=http://127.0.0.1:$EFB_API_PORT
    launch efb-web "$ROOT/efb/frontend" node node_modules/vite/bin/vite.js preview --host 127.0.0.1 --port "$EFB_WEB_PORT" --strictPort )
  launch home "$ROOT/home/dist" "$EFB_PY" -m http.server "$HOME_PORT" --bind 127.0.0.1
  local entry deadline url
  for entry in "UDL back end|http://127.0.0.1:$UDL_API_PORT/api/auth/me/" "Pilot EFB back end|http://127.0.0.1:$EFB_API_PORT/api/health/" \
               "United Document Library|http://127.0.0.1:$UDL_WEB_PORT/" "Pilot EFB|http://127.0.0.1:$EFB_WEB_PORT/" "front page|http://127.0.0.1:$HOME_PORT/"; do
    url="${entry#*|}"; deadline=$((SECONDS + 60))
    until [ "$(http_code "$url")" != "000" ]; do [ $SECONDS -lt $deadline ] || die "The ${entry%%|*} did not start. Logs: $LOGS. Stop with ./demo.sh stop."; sleep 0.5; done
    say "  ok  ${entry%%|*}"
  done
  running efb-sync || die "Pilot EFB's polling stopped. See $LOGS/efb-sync.log"
  phase_done
  say "Front page: http://localhost:$HOME_PORT/?udl=$UDL_WEB_PORT&efb=$EFB_WEB_PORT"
}

cmd_bootstrap() {
  local t0=$SECONDS
  check_tools
  [ ! -e "$STATE" ] || die "$STATE already exists. Bootstrap does not touch an existing state directory. Use ./demo.sh start, or ./demo.sh reset --yes first."
  guard_existing_runtime_data
  cmd_setup; local t1=$SECONDS
  init_data; local t2=$SECONDS
  cmd_start; local t3=$SECONDS
  phase "Pilot EFB connection and the 12-revision demonstration state"
  bootstrap_py populate; phase_done; local t4=$SECONDS
  cmd_verify
  say ""; say "Timings: setup $((t1-t0))s, data $((t2-t1))s, start $((t3-t2))s, connection and scenario $((t4-t3))s, total $((SECONDS-t0))s."
  say "Front page: http://localhost:$HOME_PORT/?udl=$UDL_WEB_PORT&efb=$EFB_WEB_PORT      Credentials: ./demo.sh credentials"
}

cmd_status() {
  need_setup; local n
  for n in $SERVICES; do if running "$n"; then say "$(printf '%-9s' "$n") running (pid $(cat "$PIDS/$n.pid"))"; else say "$(printf '%-9s' "$n") stopped"; fi; done
  if pg_running; then say "postgres  accepting connections on $PG_PORT"; else say "postgres  stopped"; fi
  say "Logs: $LOGS"
  if running udl-api && running efb-api; then load_secrets; bootstrap_py status || true; fi
}

cmd_verify() {
  need_setup; load_secrets
  local bad=0 n code entry
  chk() { if [ "$2" = ok ]; then say "  ok    $1"; else say "  FAIL  $1 ($2)"; bad=1; fi; }
  for n in $SERVICES; do if running "$n"; then chk "$n process" ok; else chk "$n process" "not running"; fi; done
  if pg_running; then chk "PostgreSQL on $PG_PORT" ok; else chk "PostgreSQL on $PG_PORT" "not accepting connections"; fi
  for entry in "UDL API|http://127.0.0.1:$UDL_API_PORT/api/auth/me/" "Pilot EFB API|http://127.0.0.1:$EFB_API_PORT/api/health/" \
               "UDL web|http://127.0.0.1:$UDL_WEB_PORT/" "Pilot EFB web|http://127.0.0.1:$EFB_WEB_PORT/" "front page|http://127.0.0.1:$HOME_PORT/"; do
    code="$(http_code "${entry#*|}")"; if [ "$code" = 200 ]; then chk "${entry%%|*} answers 200" ok; else chk "${entry%%|*} answers 200" "got $code"; fi
  done
  local rows; rows="$(psql_run -d "$PG_DB" -Atc "select count(*) from core_revision r join core_document d on d.id=r.document_id where d.doc_id='WOM' and r.number=9" 2>/dev/null || echo '?')"
  if [ "$rows" = 0 ]; then chk "WOM Rev 9 absent from the database (0 rows)" ok; else chk "WOM Rev 9 absent from the database" "rows=$rows"; fi
  [ -f "$ROOT/udl/data/team-test/WOM_Rev9_compliance-test.xml" ] && chk "WOM_Rev9_compliance-test.xml present for the demo" ok || chk "WOM_Rev9_compliance-test.xml present" missing
  bootstrap_py verify || bad=1
  if [ "$bad" = 0 ]; then say "VERIFY: all good"; else say "VERIFY: problems found"; return 1; fi
}

cmd_stop() {
  local n pid
  for n in efb-web udl-web home efb-sync efb-api udl-api; do
    if running "$n"; then pid="$(cat "$PIDS/$n.pid")"; kill "$pid" 2>/dev/null && say "- Stopped $n ($pid)"; fi; rm -f "$PIDS/$n.pid" 2>/dev/null || true
  done
  if [ "${1:-}" = all ] && [ -d "$STATE/pgdata" ]; then
    PGBIN="${PGBIN:-$(find_pg_bin)}"; if pg_running; then "$PGBIN/pg_ctl" -D "$STATE/pgdata" stop -m fast >/dev/null && say "- Stopped this demo's PostgreSQL"; fi
  fi
  say "Stopped. The data stays."
}

cmd_reset() {
  [ "${1:-}" = "--yes" ] || die "This deletes the state directory $STATE and the runtime data of this checkout. Run: ./demo.sh reset --yes"
  [ -d "$STATE" ] || { say "Nothing to reset: $STATE does not exist."; return 0; }
  PGBIN="$(find_pg_bin)" || true
  cmd_stop all
  case "$STATE" in ""|"/"|"$HOME") die "Refusing to delete '$STATE'.";; esac
  rm -rf "$STATE"
  ( cd "$ROOT/efb/backend" && rm -f db.sqlite3 db.sqlite3-journal db.sqlite3-wal db.sqlite3-shm && rm -rf udl_store auth_data )
  say "Reset: $STATE and this checkout's runtime data are gone. Next: ./demo.sh bootstrap"
}

cmd_credentials() {
  [ -f "$SECRETS" ] || die "No credentials yet. Run ./demo.sh setup first."
  say "Generated secrets (CSPRNG) are in: $SECRETS   (directory mode 700, file mode 600). Print them yourself with: cat \"$SECRETS\""
  say "  UDL accounts dana.brooks, jordan.chen, sam.okafor, priya.nair, alex.rivera: UDL_SAMPLE_PASSWORD; invite code: INVITE_CODE"
  say "  UDL super.admin: UDL_SUPER_PASSWORD     Pilot EFB P-100, P-200, M-001, A-001: EFB_DEMO_PASSWORD"
}

main() {
  local c="${1:-status}"; [ $# -gt 0 ] && shift
  PGBIN=""
  case "$c" in
    setup) cmd_setup;; bootstrap) cmd_bootstrap;; start) check_tools; cmd_start;; status) check_tools; cmd_status;;
    verify) check_tools; cmd_verify;; stop) cmd_stop "$@";; reset) cmd_reset "$@";; credentials) cmd_credentials;;
    *) die "Unknown command '$c'. Use: bootstrap | setup | start | stop | status | verify | reset --yes | credentials";;
  esac
}
main "$@"
