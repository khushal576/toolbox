#!/usr/bin/env bash
# =============================================================================
# Toolbox — one-command setup and start for Linux and macOS (Windows: start.bat)
#
#   ./start.sh           set up everything that is missing, build, start, wait until it answers
#   ./start.sh stop      stop Toolbox (your data is kept)
#   ./start.sh status    show the containers
#   ./start.sh logs      follow the gateway log (Ctrl+C to leave)
#   ./start.sh wheels    download the Python packages again, then start
#
# Needs only Docker (with Compose). It never deletes your data and never replaces an existing .env.
# =============================================================================
set -euo pipefail
cd "$(dirname "$0")"

PY_IMAGE="python:3.11-slim"        # must match the Dockerfile's base image, so the wheels fit the build
CMD="${1:-start}"

say()  { printf '\n\033[1m==> %s\033[0m\n' "$*"; }
note() { printf '    %s\n' "$*"; }
die()  { printf '\n\033[31mERROR:\033[0m %s\n' "$*" >&2; exit 1; }
env_get() { [ -f .env ] && grep -E "^$1=" .env | tail -1 | cut -d= -f2- || true; }

# --- 1. Docker ---------------------------------------------------------------------------------------------
command -v docker >/dev/null 2>&1 || die "Docker is not installed. Get it from https://docs.docker.com/get-docker/ and run ./start.sh again."
docker info >/dev/null 2>&1 || die "Docker is installed but not running, or your user may not use it.
       Linux: sudo systemctl start docker   (and once: sudo usermod -aG docker \$USER, then log out and in)
       macOS: start Docker Desktop and wait until it says it is running."
if docker compose version >/dev/null 2>&1; then DC=(docker compose)
elif command -v docker-compose >/dev/null 2>&1; then DC=(docker-compose)
else die "Docker Compose is missing. Install the Docker Compose plugin: https://docs.docker.com/compose/install/"; fi

case "$CMD" in
  stop)   "${DC[@]}" down; exit 0 ;;
  status) "${DC[@]}" ps; exit 0 ;;
  logs)   exec "${DC[@]}" logs -f --tail 100 toolbox ;;
  start|wheels) ;;
  *) die "Unknown command '$CMD'. Use: ./start.sh [start|stop|status|logs|wheels]" ;;
esac

# --- 2. .env: the Vault key and passwords (created ONCE, never replaced) -----------------------------------
if [ ! -f .env ]; then
  say "Creating .env (Vault key + random passwords)"
  secrets="$(docker run --rm "$PY_IMAGE" python -c \
    'import base64,os,secrets;print(base64.urlsafe_b64encode(os.urandom(32)).decode());print(secrets.token_urlsafe(24));print(secrets.token_urlsafe(24))')" \
    || die "Could not run a small Python container to create the keys (no internet to pull $PY_IMAGE?)."
  { read -r VAULT_KEY; read -r DB_PASSWORD; read -r S3_SECRET; } <<<"$secrets"
  umask 077
  cat > .env <<EOF
# Toolbox settings — created by start.sh on $(date +%Y-%m-%d). Git ignores this file. BACK IT UP.
# TOOLBOX_VAULT_KEY decrypts everything saved in the Vault: lose it and those secrets are gone; never change it later.
TOOLBOX_VAULT_KEY=$VAULT_KEY
# Passwords of Toolbox's own Postgres and object storage (used inside Docker only). Fixed once the data exists.
TOOLBOX_DB_PASSWORD=$DB_PASSWORD
TOOLBOX_S3_SECRET_KEY=$S3_SECRET
# Folder on this computer that Toolbox may read files from (Vault Data → Load files). Mounted read-only.
TOOLBOX_DATA_DIR=./toolbox-data
# Web page port (http://localhost:8000). Other settings: docs/runbook.md, "Settings you can change".
TOOLBOX_HOST_PORT=8000
EOF
  umask 022
  note ".env created. Keep a copy somewhere safe — it holds the Vault key."
else
  say "Using the existing .env (never replaced)"
  [ -n "$(env_get TOOLBOX_VAULT_KEY)" ] || note "Note: .env has no TOOLBOX_VAULT_KEY — the Vault keeps a key file on its data volume instead."
fi

# --- 3. Folders the containers mount -------------------------------------------------------------------------
DATA_DIR="$(env_get TOOLBOX_DATA_DIR)"; DATA_DIR="${DATA_DIR:-~/toolbox-data}"; DATA_DIR="${DATA_DIR/#\~/$HOME}"
mkdir -p "$DATA_DIR" models plugins certs sql-practice-content

# --- 4. Python packages (wheelhouse/): the image build installs only from here ------------------------------
need=0
[ "$CMD" = wheels ] && need=1
ls wheelhouse/*.whl >/dev/null 2>&1 || need=1
if [ "$need" = 0 ] && [ ! -f wheelhouse/.requirements.txt ]; then
  cp requirements.txt wheelhouse/.requirements.txt
  note "Keeping the existing wheelhouse/ (run ./start.sh wheels to download it again)."
fi
[ "$need" = 0 ] && ! cmp -s requirements.txt wheelhouse/.requirements.txt && need=1
if [ "$need" = 1 ]; then
  say "Downloading Python packages into wheelhouse/ (first time: a few minutes)"
  rm -rf wheelhouse.new
  docker run --rm --user "$(id -u):$(id -g)" -e HOME=/tmp -e PIP_DISABLE_PIP_VERSION_CHECK=1 \
    -v "$PWD":/src -w /src "$PY_IMAGE" \
    pip wheel --prefer-binary --progress-bar off -r requirements.txt -w wheelhouse.new --timeout 120 --retries 15 \
    || die "Downloading the Python packages failed (internet connection?). Run ./start.sh again — it starts over safely."
  rm -rf wheelhouse
  mv wheelhouse.new wheelhouse
  cp requirements.txt wheelhouse/.requirements.txt
  note "$(ls wheelhouse/*.whl | wc -l | tr -d ' ') packages ready."
fi

# --- 5. Build and start -----------------------------------------------------------------------------------
say "Building and starting Toolbox (first time: 10–30 minutes, later runs are quick)"
"${DC[@]}" up -d --build || die "Build or start failed — the messages above say why. Fix it and run ./start.sh again."

# --- 6. Wait until the web page answers ---------------------------------------------------------------------
PORT="$(env_get TOOLBOX_HOST_PORT)"; PORT="${PORT:-8000}"
say "Waiting for http://localhost:$PORT"
for _ in $(seq 1 100); do
  if curl -fs -o /dev/null "http://127.0.0.1:$PORT/healthz" 2>/dev/null; then
    say "Toolbox is running: http://localhost:$PORT"
    note "Stop: ./start.sh stop     Logs: ./start.sh logs     Update after git pull: ./start.sh"
    exit 0
  fi
  sleep 3
done
die "Toolbox did not answer within 5 minutes. Look at: ./start.sh logs   and   ./start.sh status"
