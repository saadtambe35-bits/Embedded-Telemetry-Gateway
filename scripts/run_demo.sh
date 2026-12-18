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

sleep 1

# Launch Node 102 in compact 25-byte binary mode in background
./build/sensor_node --id 102 --binary --interval 350 &
NODE2_PID=$!

cleanup() {
    echo "Stopping demo processes..."
    kill "$NODE2_PID" "$GW_PID" "$DASH_PID" 2>/dev/null || true
}
trap cleanup EXIT INT TERM

echo "Multi-node demo running (node_101=JSON, node_102=25B Binary)."
echo "Open http://localhost:8080 in your browser. Press Ctrl+C to stop."
./build/sensor_node --id 101 --interval 500
