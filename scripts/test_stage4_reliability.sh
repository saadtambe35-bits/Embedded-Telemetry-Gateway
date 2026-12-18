#!/usr/bin/env bash
set -e

PROJECT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$PROJECT_DIR"

make
rm -rf logs

pgrep -x mosquitto >/dev/null || (mosquitto -d && sleep 1)

.venv/bin/python -m gateway.gateway --max-messages 7 > /tmp/gw_stage4.log 2>&1 &
GW_PID=$!
sleep 1

# Publish seq 1, 2, 4, 5 (drops 3 and 6) -> 4 valid messages with 1 gap
./build/sensor_node --count 6 --interval 120 --drop-every 3

# Inject 1 malformed JSON + 1 bad CRC + 1 duplicate seq=5 -> total 7 telemetry messages
printf '{bad_json\n' | mosquitto_pub -h 127.0.0.1 -t "devices/node_101/telemetry" -q 1 -l
printf '{"device_id":101,"seq_id":5,"uptime_ms":600,"temperature_c":40.0,"voltage_v":12.1,"rpm":1800,"status_flags":0,"crc16":12345}\n' | mosquitto_pub -h 127.0.0.1 -t "devices/node_101/telemetry" -q 1 -l
.venv/bin/python -c '
import json
from gateway.validator import compute_crc16_ccitt
d = {"device_id":101,"seq_id":5,"uptime_ms":600,"temperature_c":40.0,"voltage_v":12.1,"rpm":1800,"status_flags":0}
d["crc16"] = compute_crc16_ccitt(d)
print(json.dumps(d))
' | mosquitto_pub -h 127.0.0.1 -t "devices/node_101/telemetry" -q 1 -l

wait $GW_PID

echo "=== STAGE 4 GATEWAY OUTPUT ==="
cat /tmp/gw_stage4.log
