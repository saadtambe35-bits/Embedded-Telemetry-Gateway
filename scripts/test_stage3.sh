#!/usr/bin/env bash
set -e

PROJECT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$PROJECT_DIR"

if [ ! -d .venv ]; then
    python3 -m venv .venv || (apt-get update -qq && DEBIAN_FRONTEND=noninteractive apt-get install -y -qq python3-venv && python3 -m venv .venv)
fi

.venv/bin/pip install -q -r requirements.txt
rm -rf logs

pgrep -x mosquitto >/dev/null || (mosquitto -d && sleep 1)

.venv/bin/python -m gateway.gateway --max-messages 6 > /tmp/gw_test.log 2>&1 &
GW_PID=$!
sleep 1

./build/sensor_node --count 5 --interval 150
printf '{"device_id":101,"seq_id":6,"uptime_ms":999,"temperature_c":999.0,"voltage_v":12.0,"rpm":1000,"status_flags":0,"crc16":0}\n' | mosquitto_pub -h 127.0.0.1 -t "devices/node_101/telemetry" -q 1 -l

wait $GW_PID

echo "=== GATEWAY OUTPUT ==="
cat /tmp/gw_test.log
echo "=== VALIDATED LOG (tail 2) ==="
tail -n 2 logs/telemetry_validated.jsonl
echo "=== ERROR LOG ==="
cat logs/telemetry_errors.jsonl
