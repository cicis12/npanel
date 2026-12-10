#!/usr/bin/env bash
set -euo pipefail

PROJECT_ROOT="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
PYTHON="$PROJECT_ROOT/.venv/bin/python"

if [[ ! -x "$PYTHON" ]]; then
    echo "Missing .venv. Follow the development setup in README.md first." >&2
    exit 1
fi
if ! command -v yarn >/dev/null 2>&1 || [[ ! -x "$PROJECT_ROOT/frontend/node_modules/.bin/next" ]]; then
    echo "Install Yarn and run 'yarn install --frozen-lockfile' in frontend first." >&2
    exit 1
fi

# Use the existing local configuration; never generate or replace authentication keys.
if [[ -f "$PROJECT_ROOT/backend/.env" ]]; then
    set -a
    source "$PROJECT_ROOT/backend/.env"
    set +a
fi
: "${DATABASE_URL:?Configure DATABASE_URL in backend/.env or the environment}"
: "${APP_ORIGIN:?Configure APP_ORIGIN in backend/.env or the environment}"
: "${AUTH_ENCRYPTION_KEY:?Configure AUTH_ENCRYPTION_KEY in backend/.env or the environment}"
: "${AUTH_TOKEN_PEPPER:?Configure AUTH_TOKEN_PEPPER in backend/.env or the environment}"
export DATABASE_URL APP_ORIGIN AUTH_ENCRYPTION_KEY AUTH_TOKEN_PEPPER

cd "$PROJECT_ROOT/backend"
"$PYTHON" - <<'PY'
import socket
import sys

from app.auth.security import Settings

settings = Settings.from_env()
if settings.origin not in {"http://localhost:3000", "http://127.0.0.1:3000"}:
    sys.exit("devrun.sh requires APP_ORIGIN=http://localhost:3000 (or http://127.0.0.1:3000).")
for port in (8000, 3000):
    with socket.socket() as listener:
        listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            listener.bind(("127.0.0.1", port))
        except OSError:
            sys.exit(f"Port {port} is unavailable. Stop the existing server before running devrun.sh.")
PY

echo "Applying database migrations (PostgreSQL must already be running)..."
"$PYTHON" -m alembic upgrade head

# Separate process groups let Ctrl+C stop reloaders and their children as well.
set -m
backend_pid=""
frontend_pid=""
cleanup() {
    trap - EXIT INT TERM
    for server_pid in "$backend_pid" "$frontend_pid"; do
        if [[ -n "$server_pid" ]]; then
            kill -TERM -- "-$server_pid" 2>/dev/null || true
        fi
    done
    wait 2>/dev/null || true
}
trap cleanup EXIT
trap 'exit 130' INT
trap 'exit 143' TERM

"$PYTHON" -m uvicorn app.main:create_app --factory --reload --host 127.0.0.1 --port 8000 --no-proxy-headers &
backend_pid=$!
(
    cd "$PROJECT_ROOT/frontend"
    export BACKEND_URL="http://127.0.0.1:8000"
    exec yarn dev --port 3000
) &
frontend_pid=$!

echo "Starting NPanel at $APP_ORIGIN — press Ctrl+C to stop both servers."
status=0
wait -n "$backend_pid" "$frontend_pid" || status=$?
echo "A development server exited; stopping the other server."
exit "$status"
