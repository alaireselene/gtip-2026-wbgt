#!/usr/bin/env bash

set -Eeuo pipefail

PROJECT_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
ENV_FILE="$PROJECT_ROOT/."env
PYTHON_BIN="$PROJECT_ROOT/.venv/bin/python"
UVICORN_BIN="$PROJECT_ROOT/.venv/bin/uvicorn"
VITE_BIN="$PROJECT_ROOT/apps/web/node_modules/.bin/vite"

API_PID=""
WEB_PID=""
WORKER_PID=""
STARTED_MEDIAMTX=false

fail() {
  echo "error: $*" >&2
  exit 1
}

cleanup() {
  status=$?
  trap - EXIT INT TERM

  for pid in "$WORKER_PID" "$WEB_PID" "$API_PID"; do
    if [[ -n "$pid" ]] && kill -0 "$pid" 2>/dev/null; then
      kill -TERM "$pid" 2>/dev/null || true
    fi
  done
  for pid in "$WORKER_PID" "$WEB_PID" "$API_PID"; do
    if [[ -n "$pid" ]]; then
      wait "$pid" 2>/dev/null || true
    fi
  done

  if [[ "$STARTED_MEDIAMTX" == true ]]; then
    docker compose --project-directory "$PROJECT_ROOT" stop mediamtx >/dev/null || true
  fi

  exit "$status"
}

trap cleanup EXIT
trap 'exit 130' INT
trap 'exit 143' TERM

wait_for_url() {
  name=$1
  url=$2
  pid=$3

  for _ in {1..40}; do
    if curl --fail --silent --show-error "$url" >/dev/null 2>&1; then
      return 0
    fi
    if ! kill -0 "$pid" 2>/dev/null; then
      wait "$pid" || true
      fail "$name exited during startup"
    fi
    sleep 0.25
  done

  fail "$name did not become ready at $url"
}

assert_port_free() {
  port=$1
  if lsof -nP -iTCP:"$port" -sTCP:LISTEN >/dev/null 2>&1; then
    lsof -nP -iTCP:"$port" -sTCP:LISTEN >&2
    fail "port $port is already in use; stop or reuse its owner"
  fi
}

[[ -f "$ENV_FILE" ]] || fail "missing local environment file; copy the supplied example"

set -a
# shellcheck disable=SC1090
source "$ENV_FILE"
set +a

FALL_MODEL_PATH="${FALL_MODEL_PATH:-$HOME/Downloads/source_code/weights/fall_detection_best.pt}"
FALL_CLASS_ID="${FALL_CLASS_ID:-0}"
CAMERA_PATH="${CAMERA_PATH:-camera-01}"

if [[ "$FALL_MODEL_PATH" != /* ]]; then
  FALL_MODEL_PATH="$PROJECT_ROOT/$FALL_MODEL_PATH"
fi

[[ -f "$FALL_MODEL_PATH" ]] || fail "fall model file not found"
[[ -x "$PYTHON_BIN" ]] || fail "missing project virtual environment; run uv sync --group dev"
[[ -x "$UVICORN_BIN" ]] || fail "uvicorn is not installed in the project virtual environment"
[[ -x "$VITE_BIN" ]] || fail "web dependencies are missing; run pnpm install in apps/web"

for command_name in curl docker lsof; do
  command -v "$command_name" >/dev/null || fail "required command not found: $command_name"
done

assert_port_free 8000
assert_port_free 5173

if ! docker info >/dev/null 2>&1; then
  fail "Docker is unavailable; start OrbStack or Docker Desktop"
fi

if ! docker compose --project-directory "$PROJECT_ROOT" ps --status running --services \
  | grep -qx mediamtx; then
  docker compose --project-directory "$PROJECT_ROOT" up -d mediamtx
  STARTED_MEDIAMTX=true
fi

# Bind all interfaces so LAN devices (e.g. the ESP32-S3 env sensor) can POST telemetry.
"$UVICORN_BIN" wbgt_pilot.app:app --app-dir "$PROJECT_ROOT/apps/api/src" --host 0.0.0.0 &
API_PID=$!
wait_for_url "FastAPI" "http://127.0.0.1:8000/health" "$API_PID"

(
  cd "$PROJECT_ROOT/apps/web"
  exec "$VITE_BIN"
) &
WEB_PID=$!
wait_for_url "Vite" "http://localhost:5173/" "$WEB_PID"

echo "Development stack ready: http://localhost:5173"
echo "Fall detection worker starting; press Ctrl+C to stop this stack."

PYTHONPATH="$PROJECT_ROOT/apps/api/src:$PROJECT_ROOT/apps/worker" \
  "$PYTHON_BIN" "$PROJECT_ROOT/apps/worker/run_fall_worker.py" \
  --model "$FALL_MODEL_PATH" \
  --fall-class-id "$FALL_CLASS_ID" \
  --stream-url "rtsp://${MTX_READER_USER}:${MTX_READER_PASSWORD}@127.0.0.1:8554/${CAMERA_PATH}" &
WORKER_PID=$!
wait "$WORKER_PID"
