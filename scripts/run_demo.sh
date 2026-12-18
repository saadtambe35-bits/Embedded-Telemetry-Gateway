#!/usr/bin/env bash
set -e

PROJECT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$PROJECT_DIR"

make
pgrep -x mosquitto >/dev/null || (mosquitto -d && sleep 1)

.venv/bin/python -m gateway.gateway &
GW_PID=$!

.venv/bin/python -m dashboard.app &
DASH_PID=$!

cleanup() {
    echo "Stopping demo processes..."
    kill "$GW_PID" "$DASH_PID" 2>/dev/null || true
}
trap cleanup EXIT INT TERM

sleep 1
echo "Open http://localhost:8080 in your browser. Press Ctrl+C to stop."
./build/sensor_node --interval 500
