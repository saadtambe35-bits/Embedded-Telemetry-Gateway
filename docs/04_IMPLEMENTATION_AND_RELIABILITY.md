# Implementation, Reliability & Hardware Porting

## 1. Concurrency & Thread-Safety Model

| Component | Threads | Synchronization Mechanism |
| :--- | :--- | :--- |
| **C Firmware (`mqtt_client.c`)** | Main sampling loop + `libmosquitto` background I/O thread (`mosquitto_loop_start`) | Lock-free C11 `<stdatomic.h>` (`atomic_bool`, `atomic_uint`, `atomic_int`) for `connected`, `cmd_interval_ms`, `cmd_paused`, `cmd_drop_every`, and `cmd_fault_inject`. |
| **Dashboard (`dashboard/app.py`)** | `paho-mqtt` background thread + `ThreadingHTTPServer` request threads | `threading.Lock` guarding `DashboardState` (`_samples`, `_samples_by_node`, `_errors`, `_health`). |

## 2. Failure Modes & Recovery Matrix

| Failure Mode | Detection Mechanism | System Response |
| :--- | :--- | :--- |
| **Broker Unreachable / Disconnect** | `on_disconnect_cb` sets `atomic_bool connected = false` | `main.c` halts popping from `TelemetryRingBuffer` (16 slots), buffering samples in RAM until `libmosquitto` reconnects with exponential backoff (`1s–10s`). |
| **Ring Buffer Overflow** | `rb->count >= RING_BUFFER_CAPACITY` | `ring_buffer_push()` rejects newest sample, increments `overflow_count`, and logs `[WARN]` without crashing or overwriting unread data. |
| **Bit Corruption / Tampering** | `CRC-16-CCITT` mismatch in `validator.py` | Packet rejected (`crc_mismatch`), logged to `logs/telemetry_errors.jsonl`, published to `gateway/telemetry/errors`, and `health` switches to `ALERT`. |
| **Out-of-Bounds / Malformed Payload** | `validator.py` (`temperature_c` outside `[-40, 150]`, `bool` type, bad JSON) | Packet rejected, logged to error audit table, never forwarded to dashboard plots. |
| **Dropped Packet (Network Loss)** | `SequenceTracker`: `seq_id > last + 1` | Computes exact drop count (`seq_id - last - 1`), flags `seq_status = "gap"`, and `health` transitions to `DEGRADED`. |
| **Duplicate Packet (QoS 1 Retry)** | `SequenceTracker`: `seq_id == last` | Flags `seq_status = "duplicate"` and increments `total_duplicates`. |
| **Node Crash / Power Loss** | Mosquitto **Last Will & Testament (LWT)** | Broker publishes retained `"offline"` to `devices/node_<id>/status`; dashboard updates node badge to `offline`. |

## 3. Security Boundaries & ESP32 / FreeRTOS Port

### Current Development Boundaries
- Runs on local loopback (`127.0.0.1:1883`) without TLS or broker ACLs.
- Production deployment requires **MQTTS (port `8883`, TLS 1.2+)** with X.509 certificates and Mosquitto username/password ACLs.

### ESP32 / ESP-IDF / FreeRTOS Migration
1. **Unchanged Modules:** `firmware/telemetry.h`, `firmware/ring_buffer.c`, `gateway/*`, `dashboard/*`.
2. **Hardware Driver Swap:** Replace `sensor_sim_sample()` with `adc_oneshot` / I2C / SPI drivers inside a high-priority FreeRTOS `sensor_task` pushing to `xQueueCreate()`.
3. **Network Stack Swap:** Replace `libmosquitto` in `mqtt_client.c` with ESP-IDF's `esp_mqtt_client` over `esp_wifi` (**2.4 GHz 802.11 b/g/n**) and LwIP in a lower-priority `mqtt_task`.
