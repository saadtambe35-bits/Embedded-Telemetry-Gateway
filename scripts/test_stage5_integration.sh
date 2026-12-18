#!/usr/bin/env bash
set -e

PROJECT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$PROJECT_DIR"

make
rm -rf logs
pgrep -x mosquitto >/dev/null || (mosquitto -d && sleep 1)

.venv/bin/python -m gateway.gateway --max-messages 5 > /tmp/gw_int.log 2>&1 &
GW_PID=$!

.venv/bin/python -m dashboard.app --http-port 8081 > /tmp/dash_int.log 2>&1 &
DASH_PID=$!

cleanup() {
    kill "$GW_PID" "$DASH_PID" 2>/dev/null || true
}
trap cleanup EXIT INT TERM

sleep 1
./build/sensor_node --count 5 --interval 150
wait "$GW_PID"
sleep 0.5

.venv/bin/python -c '
import json, urllib.request
with urllib.request.urlopen("http://127.0.0.1:8081/api/state") as r:
    assert r.status == 200
    state = json.loads(r.read().decode("utf-8"))
print("Dashboard samples:", len(state["samples"]))
print("Dashboard health:", state["health"])
assert len(state["samples"]) == 5, f"Expected 5 samples, got {len(state['samples'])}"
assert state["health"]["valid"] == 5, f"Expected valid=5, got {state['health']}"
print("STAGE 5 INTEGRATION TEST PASSED")
'
