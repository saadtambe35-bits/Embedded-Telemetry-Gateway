# Architecture & Implementation — Embedded Telemetry Gateway

## 1. Technology Stack & Design Rationale

| Layer | Technology | Why It Was Chosen |
| :--- | :--- | :--- |
| **Sensor Node** | **C11 (`gcc`, `-Wall -Wextra -Werror`)** | Deterministic memory (no garbage collection), direct struct/bitmask control, and portable to bare-metal or FreeRTOS MCUs (ESP32/STM32). |
| **Messaging** | **MQTT v3.1.1 + Eclipse Mosquitto** | Uses Publish–Subscribe topics like ROS, but is lightweight enough for kilobyte-RAM microcontrollers over 2.4 GHz Wi-Fi (TCP `1883`). Supports **QoS 1** (`PUBACK`), **Last Will & Testament (LWT)**, and **downlink commands**—unlike stateless HTTP or heavy ROS 2/DDS. |
| **Serialization** | **JSON (~126 B) + 25-Byte Binary** | **JSON** (`node_101`) provides human-readable debugging; **25-byte packed binary** (`node_102`, `0xAA 0x55` + CRC-16) reduces payload size by **~5×** for bandwidth-constrained links. |
| **Telemetry Gateway** | **Python 3.11 + `paho-mqtt`** | Ideal for edge validation (`struct.Struct`), sequence tracking, UTC timestamping, and JSONL audit logging. |
| **Dashboard** | **Python `ThreadingHTTPServer` + SVG** | Zero external web dependencies; serves live per-node sparklines, Min/Max/Avg stats, error audit logs, and MQTT remote controls. |
| **Environment** | **Linux (WSL Ubuntu) + Git** | Native POSIX toolchain (`gcc`, `make`, `libmosquitto-dev`, `mosquitto`) matching production Linux edge gateways. |

---

## 2. System Architecture & Data Flow

```text
+--------------------------------------+      MQTT QoS 1       +----------------------+
|     Embedded Sensor Nodes (C11)      | --------------------> |   Mosquitto Broker   |
|  - node_101: JSON (~126B)            |  devices/+/telemetry  |   (127.0.0.1:1883)   |
|  - node_102: Binary (25B, 0xAA 0x55) |  devices/+/status     +----------+-----------+
|  - Static 16-slot TelemetryRingBuffer|  (LWT: "offline")                 |
|  - Subscribes: devices/+/cmd         | <--------------------------------+
+--------------------------------------+                                  |
                                                                          v
+--------------------------------------+      MQTT QoS 1       +----------------------+
|    Live Web Console (http://:8080)   | <-------------------- |   Python Gateway     |
|  - Per-node Temp / Volt / RPM graphs |  gateway/telemetry/   |  - Binary/JSON decode|
|  - Hz & Bandwidth (B/s) monitor      |    validated          |  - CRC-16-CCITT check|
|  - Remote Hz / Pause control         |    errors             |  - Bounds & type     |
|  - Live rejected-packet audit table  |    health             |  - SequenceTracker   |
+--------------------------------------+                       |  - UTC + JSONL logs  |
                                                               +----------------------+
```

### Topic Map
| Topic | Direction | QoS | Retain | Payload |
| :--- | :--- | :---: | :---: | :--- |
| `devices/node_<id>/telemetry` | Node → Gateway | 1 | No | JSON or 25-byte binary telemetry frame |
| `devices/node_<id>/status` | Node → Gateway | 1 | Yes | `"online"` on connect, `"offline"` on exit/LWT |
| `devices/node_<id>/cmd` | Dashboard → Node | 1 | No | `{"interval_ms": N}`, `{"pause": bool}`, `{"drop_every": N}`, `{"fault": bool}` |
| `gateway/telemetry/validated` | Gateway → Dashboard | 1 | No | Validated, UTC-timestamped telemetry + `encoding` + `frame_bytes` |
| `gateway/telemetry/errors` | Gateway → Dashboard | 1 | No | Rejected packet metadata (`error`, `raw`, `received_at`) |
| `gateway/health` | Gateway → Dashboard | 1 | Yes | Aggregated `valid`, `invalid`, `dropped`, `duplicates`, `devices` |

---

## 3. Implementation Details

### A. C Firmware (`firmware/`)
1. **Memory Layout (`telemetry.h`):**
   - `TelemetryPacket` (`24 bytes`): Fields ordered `32-bit -> 16-bit -> 8-bit` (`seq_id`, `uptime_ms`, `temperature_c`, `voltage_v`, `device_id`, `rpm`, `status_flags`, `crc16`) to minimize compiler padding.
   - `status_flags`: 1-byte bitmask (`STATUS_OK = 0x00`, `STATUS_OVER_TEMP = 0x01`, `STATUS_LOW_VOLT = 0x02`).
   - Zero `malloc()`/`free()` anywhere in the firmware.
2. **Ring Buffer (`ring_buffer.c`):**
   - Fixed 16-slot circular buffer (`TelemetryRingBuffer`) with `head`, `tail`, `count`, and `overflow_count`.
   - Holds samples in RAM whenever `mqtt_client_is_connected()` is false, draining in FIFO order on reconnect.
3. **Sensor Model, CRC-16 & Serialization (`sensor_sim.c`):**
   - `sensor_sim_sample()` models correlated RPM ramping, thermal lag, and load-induced voltage sag.
   - `crc16_ccitt_bytes()` computes **CRC-16-CCITT** (polynomial `0x1021`, init `0xFFFF`).
   - `telemetry_to_json()` uses bounded `snprintf()` (`256`-byte buffer) with truncation checks.
   - `telemetry_to_binary()` packs a portable **25-byte little-endian frame**:
     `[0..1] 0xAA 0x55 | [2..5] seq_id | [6..9] uptime_ms | [10..13] temp_c | [14..17] voltage_v | [18..19] device_id | [20..21] rpm | [22] status_flags | [23..24] crc16`.
4. **MQTT Transport & Thread Safety (`mqtt_client.c`, `main.c`):**
   - `mosquitto_loop_start()` runs network I/O on a background thread; C11 atomics (`atomic_bool`, `atomic_uint`, `atomic_int`) synchronize connection state and remote commands (`interval_ms`, `pause`, `drop_every`, `fault`) with the main sampling loop.
   - Registers **LWT** (`"offline"`, retained) via `mosquitto_will_set()` before connecting, with exponential reconnect backoff (`1s–10s`).

### B. Python Gateway (`gateway/`)
1. **Validation (`validator.py`):**
   - Auto-detects binary frames (`b"\xAA\x55"`, unpacked with `struct.Struct("<2sIIffHHBH")`) vs. JSON.
   - Enforces required fields, strict types (rejecting `bool`), physical bounds (`temperature_c` in `[-40, 150]`, `voltage_v` in `[0, 60]`, `rpm` in `[0, 20000]`), and **CRC-16-CCITT** verification.
2. **Sequence Tracking & Logging (`gateway.py`):**
   - `SequenceTracker` compares `seq_id` per `device_id` to classify `ok`, `gap` (lost packets), `duplicate`, and `reset` (device reboot).
   - Appends UTC `received_at`, logs valid records to `logs/telemetry_validated.jsonl` and rejected payloads to `logs/telemetry_errors.jsonl`, and forwards streams to the dashboard.

### C. Live Dashboard (`dashboard/app.py`)
- Subscribes to `gateway/telemetry/validated`, `gateway/telemetry/errors`, and `gateway/health`.
- Stores per-node history (`deque(maxlen=60)`) under a `threading.Lock`.
- Serves `GET /api/state`, `POST /api/cmd` (multi-node or per-node Hz/Pause), and `POST /api/scenario` (automated 6-second fault cycling).

---

## 4. ESP32 / ESP-IDF / FreeRTOS Hardware Port
- **Keep unchanged:** `telemetry.h`, `ring_buffer.c`, binary framing, CRC-16, and the entire Python gateway + dashboard.
- **Swap for hardware:**
  1. Replace `sensor_sim.c` with `adc_oneshot` / I2C / SPI drivers in a high-priority FreeRTOS `sensor_task` pushing packets to `xQueueCreate()`.
  2. Replace `libmosquitto` in `mqtt_client.c` with ESP-IDF's `esp_mqtt_client` over `esp_wifi` (2.4 GHz 802.11 b/g/n) + LwIP in a lower-priority `mqtt_task`.
