# Embedded Telemetry Gateway

A modular, software-simulated **Embedded Telemetry Gateway** demonstrating deterministic C firmware design, **MQTT (QoS 1)** pub/sub messaging via **Eclipse Mosquitto**, **Python** payload validation and sequence tracking, fault-injection testing, and a real-time web dashboard.

Designed with a clean hardware/transport abstraction so the simulated C sensor node can be ported directly to **ESP32 / ESP-IDF / FreeRTOS**.

---

## System Architecture

```text
+-----------------------------------+       MQTT QoS 1        +----------------------+
|   Simulated Embedded Node (C11)   | ----------------------> |   Mosquitto Broker   |
|  - Static structs (no malloc)     |  devices/node_101/      |   (localhost:1883)   |
|  - 16-slot TelemetryRingBuffer    |    telemetry & status   +----------+-----------+
|  - Physics model + status bitmask |                                    |
+-----------------------------------+                                    v
                                                              +----------------------+
+-----------------------------------+       MQTT QoS 1        |   Python Gateway     |
|     Live Web Dashboard (HTTP)     | <---------------------- |  - Schema & bounds   |
|  - http://localhost:8080          |  gateway/telemetry/     |  - UTC timestamping  |
|  - Temp, Voltage, RPM sparklines  |    validated & health   |  - Sequence tracker  |
|  - Node online/offline & faults   |                         |  - JSONL audit logs  |
+-----------------------------------+                         +----------------------+
```

---

## Repository Layout

| Path | Responsibility |
| :--- | :--- |
| `firmware/telemetry.h` | `TelemetryPacket` (24-byte aligned struct), `TelemetryRingBuffer`, status bitmask flags (`STATUS_OVER_TEMP`, `STATUS_LOW_VOLT`). |
| `firmware/ring_buffer.c` | Fixed-capacity circular buffer with overflow counting and zero dynamic memory allocation. |
| `firmware/sensor_sim.c` | Smooth thermal, voltage-sag, and RPM physics emulation + bounded `snprintf()` JSON & 25-byte packed little-endian binary serializer + CRC-16-CCITT. |
| `firmware/mqtt_client.h`, `firmware/mqtt_client.c` | `libmosquitto` wrapper with `atomic_bool` connection state, exponential reconnect backoff, and MQTT Last Will & Testament (LWT). |
| `firmware/main.c` | Deterministic sampling loop with `--id`, `--binary`, `--count`, `--interval`, and `--drop-every` fault-injection flags. |
| `gateway/validator.py` | Auto-detects 25-byte binary frames (`0xAA 0x55`) or JSON; enforces schema, bounds, and CRC-16-CCITT integrity. |
| `gateway/gateway.py` | `SequenceTracker` (`ok`, `gap`, `duplicate`, `reset`), UTC timestamping, JSONL logging (`logs/`), LWT monitoring, and `gateway/health` publishing. |
| `dashboard/app.py` | Zero-dependency Python `ThreadingHTTPServer` + live SVG sparkline dashboard. |
| `scripts/` | Automated test suites (`test_stage3.sh`, `test_stage4_reliability.sh`, `test_stage5_integration.sh`) and `run_demo.sh`. |
| `Makefile` | Strict C11 build (`-Wall -Wextra -Werror -std=c11 -O2 -lmosquitto`). |

---

## Packet & Topic Specification

### 1. MQTT Topics
| Topic | Direction | QoS | Retain | Purpose |
| :--- | :--- | :---: | :---: | :--- |
| `devices/node_101/telemetry` | Node → Gateway | 1 | No | Raw JSON sensor telemetry + `crc16` |
| `devices/node_101/status` | Node → Gateway | 1 | Yes | `"online"` on connect, `"offline"` via LWT / clean exit |
| `devices/node_101/cmd` | Dashboard → Node | 1 | No | Downlink remote commands (`interval_ms`, `pause`) |
| `gateway/telemetry/validated` | Gateway → Dashboard | 1 | No | Enriched & validated JSON telemetry |
| `gateway/health` | Gateway → Dashboard | 1 | Yes | Gateway counters (`valid`, `invalid`, `dropped`, `duplicates`, `devices`) |

### 2. JSON Payload Schema
```json
{
  "device_id": 101,
  "seq_id": 42,
  "uptime_ms": 21000,
  "temperature_c": 54.12,
  "voltage_v": 12.08,
  "rpm": 2410,
  "status_flags": 0,
  "crc16": 49825
}
```
* `status_flags` bitmask: `0x01` = `STATUS_OVER_TEMP` (`> 70.0 °C`), `0x02` = `STATUS_LOW_VOLT` (`< 11.8 V`).
* `crc16`: **CRC-16-CCITT** (`0x1021`, init `0xFFFF`) computed in C and verified by `gateway/validator.py` to detect payload corruption.

---

## Prerequisites (Linux / WSL Ubuntu)

```bash
sudo apt-get update
sudo apt-get install -y gcc make mosquitto mosquitto-clients libmosquitto-dev python3 python3-venv
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
```

---

## Build & Run

### Build the C Sensor Node
```bash
make
```

### Run the Full Live Demo
```bash
bash scripts/run_demo.sh
```
Open **http://localhost:8080** in your browser to view live telemetry, sparklines, fault badges, and gateway health counters. Press `Ctrl+C` to stop all processes cleanly.

### Run in Binary Wire Mode & Multi-Node Fleet
```bash
# Node 101 in default JSON mode (~130B/frame)
./build/sensor_node --id 101 --interval 500

# Node 102 in compact 25-byte binary mode (~5x less bandwidth)
./build/sensor_node --id 102 --binary --interval 200
```

---

## Verification & Reliability Tests

| Script | What It Verifies |
| :--- | :--- |
| `bash scripts/test_stage3.sh` | End-to-end C node → Mosquitto → Python gateway; confirms valid packets logged and out-of-bounds payload (`temperature_c=999.0`) rejected. |
| `bash scripts/test_stage4_reliability.sh` | Fault injection (`--drop-every 3`), malformed JSON rejection, duplicate `seq_id` detection, and MQTT LWT `online`/`offline` transitions. |
| `bash scripts/test_stage5_integration.sh` | Full pipeline integration check asserting live `/api/state` JSON on the dashboard matches published samples and health counters. |

---

## Documentation

- [01 — Technology Stack & Rationale](docs/01_TECH_STACK.md)
- [02 — System Architecture & Topic Map](docs/02_ARCHITECTURE.md)
- [03 — Wire Protocol & Memory Layout](docs/03_PROTOCOL_AND_MEMORY.md)
- [04 — Implementation, Reliability & ESP32 Port](docs/04_IMPLEMENTATION_AND_RELIABILITY.md)

---

## Engineering Notes & ESP32 Migration Path

* **Zero Heap Allocation:** `TelemetryRingBuffer` uses a static 16-slot array to avoid heap fragmentation and non-deterministic `malloc`/`free` latency.
* **Memory Alignment:** `TelemetryPacket` orders fields from 32-bit → 16-bit → 8-bit (`24 bytes` total), minimizing compiler padding.
* **Thread Safety:** `MqttClient` uses C11 `atomic_bool` to synchronize connection state between `libmosquitto`'s background network thread and the main sampling loop.
* **ESP32 / ESP-IDF / FreeRTOS Port:**
  1. Replace `sensor_sim_sample()` with `adc_oneshot` / I2C / SPI peripheral drivers.
  2. Keep `telemetry.h` and `ring_buffer.c` unchanged (or back the buffer with FreeRTOS `xQueueCreate()`).
  3. Swap `mqtt_client.c` (`libmosquitto`) for ESP-IDF's `esp_mqtt_client` over `esp_wifi` + LwIP.
