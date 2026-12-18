"""Live web dashboard for Embedded Telemetry Gateway (zero external web dependencies)."""

from __future__ import annotations

import argparse
from collections import deque
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import signal
import sys
import threading
from typing import Any

import paho.mqtt.client as mqtt

VALIDATED_TOPIC = "gateway/telemetry/validated"
ERROR_TOPIC = "gateway/telemetry/errors"
HEALTH_TOPIC = "gateway/health"
CMD_TOPIC = "devices/node_101/cmd"
RAW_INJECT_TOPIC = "devices/node_101/telemetry"

HTML_PAGE = """<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8" />
<meta name="viewport" content="width=device-width, initial-scale=1.0" />
<title>Embedded Telemetry Gateway</title>
<style>
  :root {
    --bg: #0f172a; --card: #1e293b; --text: #e2e8f0;
    --muted: #94a3b8; --ok: #22c55e; --warn: #f59e0b; --bad: #ef4444; --accent: #38bdf8;
  }
  * { box-sizing: border-box; font-family: system-ui, -apple-system, sans-serif; }
  body { margin: 0; padding: 20px; background: var(--bg); color: var(--text); }
  h1 { margin: 0 0 4px 0; font-size: 1.5rem; }
  .sub { color: var(--muted); font-size: 0.9rem; margin-bottom: 18px; }
  .grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(210px, 1fr)); gap: 14px; margin-bottom: 18px; }
  .card { background: var(--card); border-radius: 10px; padding: 16px; border: 1px solid #334155; }
  .label { color: var(--muted); font-size: 0.8rem; text-transform: uppercase; letter-spacing: 0.05em; }
  .val { font-size: 1.8rem; font-weight: 700; margin-top: 6px; }
  .badge { display: inline-block; padding: 4px 10px; border-radius: 999px; font-size: 0.8rem; font-weight: 600; }
  .online { background: rgba(34,197,94,0.18); color: var(--ok); }
  .offline { background: rgba(239,68,68,0.18); color: var(--bad); }
  .warn { background: rgba(245,158,11,0.18); color: var(--warn); }
  .charts { display: grid; grid-template-columns: repeat(auto-fit, minmax(300px, 1fr)); gap: 14px; margin-bottom: 18px; }
  svg { width: 100%; height: 140px; background: #0b1220; border-radius: 8px; margin-top: 8px; }
  table { width: 100%; border-collapse: collapse; font-size: 0.85rem; }
  th, td { padding: 8px 10px; border-bottom: 1px solid #334155; text-align: left; }
  th { color: var(--muted); font-weight: 600; }
  .btn { background: #334155; color: var(--text); border: 1px solid #475569; border-radius: 6px; padding: 6px 10px; cursor: pointer; font-size: 0.8rem; margin: 4px 4px 0 0; }
  .btn:hover { background: #475569; }
</style>
</head>
<body>
  <h1>Embedded Telemetry Gateway</h1>
  <div class="sub">Pipeline: C Nodes (JSON + 25B Binary) &rarr; Mosquitto (:1883) &rarr; Python Validator &amp; CRC-16 &rarr; Live Console</div>

  <div class="grid">
    <div class="card">
      <div class="label">Node Status</div>
      <div class="val" id="node-status"><span class="badge offline">waiting</span></div>
    </div>
    <div class="card">
      <div class="label">Temperature</div>
      <div class="val" id="temp-val">-- &deg;C</div>
      <div style="font-size:0.75rem;color:var(--muted);margin-top:4px;" id="temp-stats">min -- | max -- | avg --</div>
    </div>
    <div class="card">
      <div class="label">Bus Voltage</div>
      <div class="val" id="volt-val">-- V</div>
      <div style="font-size:0.75rem;color:var(--muted);margin-top:4px;" id="volt-stats">min -- | max -- | avg --</div>
    </div>
    <div class="card">
      <div class="label">Motor Speed</div>
      <div class="val" id="rpm-val">-- RPM</div>
      <div style="font-size:0.75rem;color:var(--muted);margin-top:4px;" id="rpm-stats">min -- | max -- | avg --</div>
    </div>
    <div class="card">
      <div class="label">Gateway Health</div>
      <div style="margin-top:6px;" id="health-badge"><span class="badge online">HEALTHY</span></div>
      <div style="margin-top:8px;font-size:0.9rem;" id="health-val">valid: 0 | invalid: 0 | dropped: 0 | dupes: 0</div>
    </div>
    <div class="card">
      <div class="label">Fault Flags</div>
      <div class="val" id="flags-val"><span class="badge online">OK</span></div>
    </div>
    <div class="card">
      <div class="label">Transfer Rate &amp; Bandwidth</div>
      <div class="val" id="rate-val" style="font-size:1.3rem;">-- Hz | -- B/s</div>
    </div>
    <div class="card">
      <div class="label">Remote Node Control (MQTT)</div>
      <div style="margin-top:6px;">
        <button class="btn" onclick="sendCmd({interval_ms:1000})">1 Hz</button>
        <button class="btn" onclick="sendCmd({interval_ms:500})">2 Hz</button>
        <button class="btn" onclick="sendCmd({interval_ms:200})">5 Hz</button>
        <button class="btn" onclick="sendCmd({interval_ms:100})">10 Hz</button>
        <button class="btn" onclick="sendCmd({pause:true})">Pause</button>
        <button class="btn" onclick="sendCmd({pause:false})">Resume</button>
      </div>
    </div>
  </div>

  <div class="charts">
    <div class="card">
      <div class="label">Temperature (&deg;C)</div>
      <svg id="chart-temp" viewBox="0 0 300 100" preserveAspectRatio="none"></svg>
    </div>
    <div class="card">
      <div class="label">Bus Voltage (V)</div>
      <svg id="chart-volt" viewBox="0 0 300 100" preserveAspectRatio="none"></svg>
    </div>
    <div class="card">
      <div class="label">Motor RPM</div>
      <svg id="chart-rpm" viewBox="0 0 300 100" preserveAspectRatio="none"></svg>
    </div>
  </div>

  <div class="card" style="margin-bottom:14px;">
    <div class="label" style="margin-bottom:8px;">Recent Validated Packets</div>
    <table>
      <thead>
        <tr><th>Seq</th><th>Device</th><th>Encoding</th><th>Temp (&deg;C)</th><th>Voltage (V)</th><th>RPM</th><th>CRC-16</th><th>Seq Status</th><th>Received At (UTC)</th></tr>
      </thead>
      <tbody id="log-body"></tbody>
    </table>
  </div>

  <div class="card">
    <div class="label" style="margin-bottom:8px;">Rejected &amp; Error Audit Log</div>
    <table>
      <thead>
        <tr><th>Received At (UTC)</th><th>Topic</th><th>Rejection Reason</th><th>Raw Payload</th></tr>
      </thead>
      <tbody id="err-body"></tbody>
    </table>
  </div>

<script>
function drawSparkline(svgId, values, color, minPad) {
  const svg = document.getElementById(svgId);
  if (!values.length) { svg.innerHTML = ''; return; }
  const min = Math.min(...values) - minPad;
  const max = Math.max(...values) + minPad;
  const span = (max - min) || 1;
  const pts = values.map((v, i) => {
    const x = values.length === 1 ? 150 : (i / (values.length - 1)) * 290 + 5;
    const y = 92 - ((v - min) / span) * 84;
    return `${x.toFixed(1)},${y.toFixed(1)}`;
  }).join(' ');
  svg.innerHTML = `<polyline fill="none" stroke="${color}" stroke-width="2.5" points="${pts}" />`;
}

async function refresh() {
  try {
    const res = await fetch('/api/state');
    const data = await res.json();
    const samples = data.samples || [];
    const health = data.health || {};

    const devs = health.devices || {};
    const statuses = Object.entries(devs);
    const statusEl = document.getElementById('node-status');
    if (statuses.length) {
      statusEl.innerHTML = statuses.map(([topic, st]) => {
        const name = topic.split('/')[1] || topic;
        const cls = st === 'online' ? 'online' : 'offline';
        return `<span class="badge ${cls}" style="margin:2px;">${name}: ${st}</span>`;
      }).join(' ');
    }

    const inv = health.invalid ?? 0;
    const drp = health.dropped ?? 0;
    const dup = health.duplicates ?? 0;
    const hb = document.getElementById('health-badge');
    if (inv > 0) {
      hb.innerHTML = '<span class="badge offline">ALERT (INVALID DATA)</span>';
    } else if (drp > 0 || dup > 0) {
      hb.innerHTML = '<span class="badge warn">DEGRADED (LOSS/DUPES)</span>';
    } else {
      hb.innerHTML = '<span class="badge online">HEALTHY</span>';
    }
    document.getElementById('health-val').textContent =
      `valid: ${health.valid ?? 0} | invalid: ${inv} | dropped: ${drp} | dupes: ${dup}`;

    if (samples.length) {
      const latest = samples[samples.length - 1];
      document.getElementById('temp-val').textContent = `${latest.temperature_c.toFixed(2)} °C`;
      document.getElementById('volt-val').textContent = `${latest.voltage_v.toFixed(2)} V`;
      document.getElementById('rpm-val').textContent = `${latest.rpm} RPM`;

      const f = latest.status_flags || 0;
      const flags = [];
      if (f & 1) flags.push('<span class="badge warn">OVER_TEMP</span>');
      if (f & 2) flags.push('<span class="badge warn">LOW_VOLT</span>');
      document.getElementById('flags-val').innerHTML = flags.length ? flags.join(' ') : '<span class="badge online">OK</span>';

      drawSparkline('chart-temp', samples.map(s => s.temperature_c), '#f97316', 1);
      drawSparkline('chart-volt', samples.map(s => s.voltage_v), '#38bdf8', 0.2);
      drawSparkline('chart-rpm', samples.map(s => s.rpm), '#22c55e', 50);

      if (samples.length >= 2) {
        const recent = samples.slice(-10);
        const t0 = Date.parse(recent[0].received_at);
        const t1 = Date.parse(recent[recent.length - 1].received_at);
        const dtSec = (t1 - t0) / 1000;
        if (dtSec > 0) {
          const hz = (recent.length - 1) / dtSec;
          const avgBytes = recent.reduce((acc, s) => acc + (s.frame_bytes || 130), 0) / recent.length;
          const bps = hz * avgBytes;
          const enc = (latest.encoding || 'json').toUpperCase();
          document.getElementById('rate-val').textContent = `${hz.toFixed(1)} Hz | ${bps.toFixed(0)} B/s (${enc} ${avgBytes.toFixed(0)}B)`;
        }
      }

      const rows = samples.slice(-8).reverse().map(s => `
        <tr>
          <td>${s.seq_id}</td>
          <td>node_${s.device_id}</td>
          <td>${(s.encoding || 'json').toUpperCase()} (${s.frame_bytes || '--'}B)</td>
          <td>${s.temperature_c.toFixed(2)}</td>
          <td>${s.voltage_v.toFixed(2)}</td>
          <td>${s.rpm}</td>
          <td>0x${(s.crc16 ?? 0).toString(16).toUpperCase().padStart(4, '0')}</td>
          <td>${s.seq_status}</td>
          <td>${s.received_at}</td>
        </tr>`).join('');
      document.getElementById('log-body').innerHTML = rows;

      const temps = samples.map(s => s.temperature_c);
      const volts = samples.map(s => s.voltage_v);
      const rpms = samples.map(s => s.rpm);
      const stats = (arr, d) => {
        const mn = Math.min(...arr).toFixed(d);
        const mx = Math.max(...arr).toFixed(d);
        const av = (arr.reduce((a, b) => a + b, 0) / arr.length).toFixed(d);
        return `min ${mn} | max ${mx} | avg ${av}`;
      };
      document.getElementById('temp-stats').textContent = stats(temps, 1);
      document.getElementById('volt-stats').textContent = stats(volts, 2);
      document.getElementById('rpm-stats').textContent = stats(rpms, 0);
    }

    const errors = data.errors || [];
    document.getElementById('err-body').innerHTML = errors.length
      ? errors.slice(-6).reverse().map(e => `
        <tr>
          <td>${e.received_at}</td>
          <td>${e.topic}</td>
          <td><span class="badge offline">${e.error}</span></td>
          <td style="font-family:monospace;font-size:0.75rem;max-width:340px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;">${e.raw}</td>
        </tr>`).join('')
      : '<tr><td colspan="4" style="color:var(--muted);">No rejected packets yet</td></tr>';
  } catch (e) {
    console.error(e);
  }
}
async function sendCmd(cmd) {
  await fetch('/api/cmd', {
    method: 'POST',
    headers: {'Content-Type': 'application/json'},
    body: JSON.stringify(cmd)
  });
}
async function runScenario(name) {
  await fetch('/api/scenario', {
    method: 'POST',
    headers: {'Content-Type': 'application/json'},
    body: JSON.stringify({scenario: name})
  });
}

const AUTO_SEQUENCE = ['normal', 'fault_on', 'normal', 'drop_on', 'bad_crc', 'duplicate', 'normal'];
let autoIdx = 0;

setInterval(() => {
  autoIdx = (autoIdx + 1) % AUTO_SEQUENCE.length;
  runScenario(AUTO_SEQUENCE[autoIdx]);
}, 6000);

setInterval(refresh, 500);
refresh();
</script>
</body>
</html>
"""


class DashboardState:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._samples: deque[dict[str, Any]] = deque(maxlen=60)
        self._errors: deque[dict[str, Any]] = deque(maxlen=20)
        self._health: dict[str, Any] = {
            "valid": 0,
            "invalid": 0,
            "dropped": 0,
            "duplicates": 0,
            "devices": {},
        }

    def add_sample(self, sample: dict[str, Any]) -> None:
        with self._lock:
            self._samples.append(sample)

    def add_error(self, err: dict[str, Any]) -> None:
        with self._lock:
            self._errors.append(err)

    def set_health(self, health: dict[str, Any]) -> None:
        with self._lock:
            self._health = health

    def snapshot(self) -> dict[str, Any]:
        with self._lock:
            return {
                "samples": list(self._samples),
                "errors": list(self._errors),
                "health": dict(self._health),
            }


def make_handler(state: DashboardState, mqtt_client: mqtt.Client) -> type[BaseHTTPRequestHandler]:
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:  # noqa: N802
            if self.path == "/api/state":
                body = json.dumps(state.snapshot()).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
            elif self.path == "/" or self.path == "/index.html":
                body = HTML_PAGE.encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
            else:
                self.send_error(404)

        def do_POST(self) -> None:  # noqa: N802
            if self.path == "/api/cmd":
                length = int(self.headers.get("Content-Length", "0"))
                raw = self.rfile.read(length) if length > 0 else b"{}"
                mqtt_client.publish(CMD_TOPIC, raw, qos=1)
                resp = b'{"status":"sent"}'
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(resp)))
                self.end_headers()
                self.wfile.write(resp)
            elif self.path == "/api/scenario":
                length = int(self.headers.get("Content-Length", "0"))
                raw = self.rfile.read(length) if length > 0 else b"{}"
                try:
                    req = json.loads(raw.decode("utf-8"))
                except (UnicodeDecodeError, json.JSONDecodeError):
                    req = {}
                sc = req.get("scenario", "")
                if sc == "normal":
                    mqtt_client.publish(CMD_TOPIC, json.dumps({"drop_every": 0, "fault": False, "pause": False}), qos=1)
                elif sc == "drop_on":
                    mqtt_client.publish(CMD_TOPIC, json.dumps({"drop_every": 3}), qos=1)
                elif sc == "fault_on":
                    mqtt_client.publish(CMD_TOPIC, json.dumps({"fault": True}), qos=1)
                elif sc == "bad_crc":
                    bad = {"device_id": 101, "seq_id": 99999, "uptime_ms": 100, "temperature_c": 42.0, "voltage_v": 12.1, "rpm": 1500, "status_flags": 0, "crc16": 12345}
                    mqtt_client.publish(RAW_INJECT_TOPIC, json.dumps(bad), qos=1)
                elif sc == "bad_bounds":
                    bad = {"device_id": 101, "seq_id": 99999, "uptime_ms": 100, "temperature_c": 999.0, "voltage_v": 12.1, "rpm": 1500, "status_flags": 0, "crc16": 0}
                    mqtt_client.publish(RAW_INJECT_TOPIC, json.dumps(bad), qos=1)
                elif sc == "duplicate":
                    snap = state.snapshot()["samples"]
                    if snap:
                        last = snap[-1]
                        dup = {k: last[k] for k in ("device_id", "seq_id", "uptime_ms", "temperature_c", "voltage_v", "rpm", "status_flags", "crc16") if k in last}
                        mqtt_client.publish(RAW_INJECT_TOPIC, json.dumps(dup), qos=1)
                resp = b'{"status":"ok"}'
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(resp)))
                self.end_headers()
                self.wfile.write(resp)
            else:
                self.send_error(404)

        def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
            return  # Suppress per-request HTTP noise

    return Handler


def main() -> None:
    parser = argparse.ArgumentParser(description="Telemetry Web Dashboard")
    parser.add_argument("--mqtt-host", default="127.0.0.1")
    parser.add_argument("--mqtt-port", type=int, default=1883)
    parser.add_argument("--http-host", default="0.0.0.0")
    parser.add_argument("--http-port", type=int, default=8080)
    args = parser.parse_args()

    state = DashboardState()

    def on_connect(client: mqtt.Client, userdata: Any, flags: Any, rc: Any, props: Any) -> None:
        if rc == 0:
            client.subscribe([(VALIDATED_TOPIC, 1), (ERROR_TOPIC, 1), (HEALTH_TOPIC, 1)])
            print(f"[DASH] Subscribed to {VALIDATED_TOPIC}, {ERROR_TOPIC}, {HEALTH_TOPIC}", flush=True)

    def on_message(client: mqtt.Client, userdata: Any, msg: mqtt.MQTTMessage) -> None:
        try:
            payload = json.loads(msg.payload.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError):
            return
        if msg.topic == VALIDATED_TOPIC:
            state.add_sample(payload)
        elif msg.topic == ERROR_TOPIC:
            state.add_error(payload)
        elif msg.topic == HEALTH_TOPIC:
            state.set_health(payload)

    mqtt_client = mqtt.Client(
        callback_api_version=mqtt.CallbackAPIVersion.VERSION2,
        client_id="telemetry_dashboard",
    )
    mqtt_client.on_connect = on_connect
    mqtt_client.on_message = on_message
    mqtt_client.connect(args.mqtt_host, args.mqtt_port, keepalive=60)
    mqtt_client.loop_start()

    server = ThreadingHTTPServer((args.http_host, args.http_port), make_handler(state, mqtt_client))
    print(f"[DASH] Serving live dashboard at http://127.0.0.1:{args.http_port}", flush=True)

    def _shutdown(signum: int, frame: Any) -> None:
        threading.Thread(target=server.shutdown, daemon=True).start()

    signal.signal(signal.SIGINT, _shutdown)
    signal.signal(signal.SIGTERM, _shutdown)

    try:
        server.serve_forever()
    finally:
        mqtt_client.loop_stop()
        mqtt_client.disconnect()
        server.server_close()


if __name__ == "__main__":
    main()
