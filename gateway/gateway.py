"""Python Telemetry Gateway: ingests, validates, timestamps, and forwards telemetry."""

from __future__ import annotations

import argparse
from datetime import datetime, timezone
import json
from pathlib import Path
import signal
import sys
from typing import Any

import paho.mqtt.client as mqtt

from gateway.validator import validate_payload

RAW_TOPIC = "devices/+/telemetry"
STATUS_TOPIC = "devices/+/status"
VALIDATED_TOPIC = "gateway/telemetry/validated"
ERROR_TOPIC = "gateway/telemetry/errors"
HEALTH_TOPIC = "gateway/health"


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


class SequenceTracker:
    """Tracks per-device sequence numbers to detect drops, duplicates, and resets."""

    def __init__(self) -> None:
        self._last_seq: dict[int, int] = {}
        self.total_received = 0
        self.total_dropped = 0
        self.total_duplicates = 0
        self.total_resets = 0

    def track(self, device_id: int, seq_id: int) -> tuple[str, int]:
        self.total_received += 1
        if device_id not in self._last_seq:
            self._last_seq[device_id] = seq_id
            return "ok", 0

        last = self._last_seq[device_id]
        if seq_id == last + 1:
            self._last_seq[device_id] = seq_id
            return "ok", 0
        if seq_id > last + 1:
            dropped = seq_id - last - 1
            self.total_dropped += dropped
            self._last_seq[device_id] = seq_id
            return "gap", dropped
        if seq_id == last:
            self.total_duplicates += 1
            return "duplicate", 0

        # seq_id < last: likely device reboot/reset
        self.total_resets += 1
        self._last_seq[device_id] = seq_id
        return "reset", 0


class TelemetryGateway:
    """MQTT-based telemetry gateway with validation, logging, and forwarding."""

    def __init__(
        self,
        host: str = "127.0.0.1",
        port: int = 1883,
        log_dir: Path = Path("logs"),
        max_messages: int = 0,
    ) -> None:
        self.host = host
        self.port = port
        self.log_dir = log_dir
        self.log_dir.mkdir(parents=True, exist_ok=True)
        self.valid_log_path = self.log_dir / "telemetry_validated.jsonl"
        self.error_log_path = self.log_dir / "telemetry_errors.jsonl"
        self.max_messages = max_messages

        self.tracker = SequenceTracker()
        self.device_status: dict[str, str] = {}
        self.valid_count = 0
        self.invalid_count = 0
        self._processed = 0
        self._stopping = False

        self.client = mqtt.Client(
            callback_api_version=mqtt.CallbackAPIVersion.VERSION2,
            client_id="telemetry_gateway",
        )
        self.client.on_connect = self._on_connect
        self.client.on_disconnect = self._on_disconnect
        self.client.on_message = self._on_message
        self.client.reconnect_delay_set(min_delay=1, max_delay=10)

    def _on_connect(
        self,
        client: mqtt.Client,
        userdata: Any,
        flags: Any,
        reason_code: Any,
        properties: Any,
    ) -> None:
        if reason_code == 0:
            print(f"[GW] Connected to {self.host}:{self.port}; subscribing to {RAW_TOPIC}, {STATUS_TOPIC}", flush=True)
            client.subscribe([(RAW_TOPIC, 1), (STATUS_TOPIC, 1)])
        else:
            print(f"[GW] Connection failed: {reason_code}", file=sys.stderr, flush=True)

    def _on_disconnect(
        self,
        client: mqtt.Client,
        userdata: Any,
        disconnect_flags: Any,
        reason_code: Any,
        properties: Any,
    ) -> None:
        if not self._stopping:
            print(f"[GW] Unexpected disconnect ({reason_code}); will reconnect", file=sys.stderr, flush=True)

    def _append_jsonl(self, path: Path, record: dict[str, Any]) -> None:
        with path.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(record) + "\n")

    def _publish_health(self, client: mqtt.Client) -> None:
        health = {
            "timestamp": utc_now_iso(),
            "valid": self.valid_count,
            "invalid": self.invalid_count,
            "dropped": self.tracker.total_dropped,
            "duplicates": self.tracker.total_duplicates,
            "resets": self.tracker.total_resets,
            "devices": self.device_status,
        }
        client.publish(HEALTH_TOPIC, json.dumps(health), qos=1, retain=True)

    def _on_message(
        self,
        client: mqtt.Client,
        userdata: Any,
        msg: mqtt.MQTTMessage,
    ) -> None:
        if msg.topic.endswith("/status"):
            status_val = msg.payload.decode("utf-8", errors="replace").strip()
            self.device_status[msg.topic] = status_val
            print(f"[GW][STATUS] {msg.topic} -> {status_val}", flush=True)
            self._publish_health(client)
            return

        now_iso = utc_now_iso()
        ok, data, err = validate_payload(msg.payload)

        if not ok or data is None:
            self.invalid_count += 1
            err_record = {
                "received_at": now_iso,
                "topic": msg.topic,
                "error": err,
                "raw": msg.payload.decode("utf-8", errors="replace"),
            }
            self._append_jsonl(self.error_log_path, err_record)
            client.publish(ERROR_TOPIC, json.dumps(err_record), qos=1)
            print(f"[GW][REJECT] topic={msg.topic} reason={err}", file=sys.stderr, flush=True)
        else:
            seq_status, dropped = self.tracker.track(data["device_id"], data["seq_id"])
            encoding = data.pop("_encoding", "json")
            frame_bytes = data.pop("_frame_bytes", len(msg.payload))
            self.valid_count += 1
            enriched = {
                **data,
                "received_at": now_iso,
                "source_topic": msg.topic,
                "seq_status": seq_status,
                "dropped_since_last": dropped,
                "encoding": encoding,
                "frame_bytes": frame_bytes,
            }
            self._append_jsonl(self.valid_log_path, enriched)
            client.publish(VALIDATED_TOPIC, json.dumps(enriched), qos=1)
            print(
                f"[GW][OK][{encoding.upper()}:{frame_bytes}B] dev={data['device_id']} seq={data['seq_id']} ({seq_status}) "
                f"T={data['temperature_c']:.2f}C V={data['voltage_v']:.2f}V RPM={data['rpm']}",
                flush=True,
            )

        self._publish_health(client)
        self._processed += 1
        if self.max_messages > 0 and self._processed >= self.max_messages:
            self.stop()

    def run(self) -> None:
        self.client.connect(self.host, self.port, keepalive=60)
        self.client.loop_forever()

    def stop(self) -> None:
        if not self._stopping:
            self._stopping = True
            self.client.disconnect()


def main() -> None:
    parser = argparse.ArgumentParser(description="Embedded Telemetry Gateway")
    parser.add_argument("--host", default="127.0.0.1", help="MQTT broker host")
    parser.add_argument("--port", type=int, default=1883, help="MQTT broker port")
    parser.add_argument("--log-dir", default="logs", help="Directory for JSONL logs")
    parser.add_argument("--max-messages", type=int, default=0, help="Exit after N messages (0=forever)")
    args = parser.parse_args()

    gw = TelemetryGateway(
        host=args.host,
        port=args.port,
        log_dir=Path(args.log_dir),
        max_messages=args.max_messages,
    )

    def _sig_handler(signum: int, frame: Any) -> None:
        print("\n[GW] Shutting down...", flush=True)
        gw.stop()

    signal.signal(signal.SIGINT, _sig_handler)
    signal.signal(signal.SIGTERM, _sig_handler)
    gw.run()
    print(
        f"[GW] Summary: valid={gw.valid_count} invalid={gw.invalid_count} "
        f"dropped={gw.tracker.total_dropped} dupes={gw.tracker.total_duplicates}",
        flush=True,
    )


if __name__ == "__main__":
    main()
