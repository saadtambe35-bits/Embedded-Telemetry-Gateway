# System Architecture & Implementation Specification

**Project:** Embedded Telemetry Gateway  
**Target Domain:** Embedded Firmware, Edge Telemetry, & Industrial/Automotive Monitoring  

---

## 1. Executive Summary

The **Embedded Telemetry Gateway** implements a deterministic, fault-tolerant telemetry pipeline bridging constrained C sensor nodes with an edge validation gateway and real-time visualization console. The architecture enforces strict separation between **data acquisition**, **wire transport**, **edge validation**, and **presentation**, enabling the simulated C nodes to be ported directly to **ESP32 / ESP-IDF / FreeRTOS** without modifying the gateway or dashboard layers.

---

## 2. Technology Stack & Engineering Rationale

| Subsystem | Technology | Rationale |
| :--- | :--- | :--- |
| **Firmware Node** | **C11 (`gcc -Wall -Wextra -Werror -O2`)** | Deterministic memory footprint, zero garbage-collection pauses, explicit struct layout and bitmasking, and direct portability to bare-metal or RTOS MCUs. |
| **Transport Protocol** | **MQTT v3.1.1 over TCP/IP (`1883`)** | Publish–Subscribe decoupling similar to ROS, but lightweight enough for kilobyte-RAM MCUs over 2.4 GHz Wi-Fi. Provides **QoS 1** (`PUBACK`), **Last Will & Testament (LWT)**, and **downlink command routing** without HTTP request/response overhead. |
| **Broker** | **Eclipse Mosquitto** | Industry-standard, low-footprint C broker supporting retained messages, wildcard subscriptions (`devices/+/telemetry`), and LWT state management. |
| **Wire Encodings** | **JSON (~126 B) + 25-Byte Packed Binary** | Demonstrates both human-readable observability (`node_101`) and bandwidth-optimized binary framing (`node_102`, **~5× payload reduction**). |
| **Edge Gateway** | **Python 3.11 + `paho-mqtt`** | Rapid schema/bounds validation, `struct.Struct` binary unpacking, per-device sequence tracking, UTC timestamping, and JSONL audit persistence. |
| **Console UI** | **Python `ThreadingHTTPServer` + SVG** | Zero external frontend/CDN dependencies; renders per-node live sparklines, Min/Max/Avg KPIs, bandwidth telemetry (`Hz` / `B/s`), and rejected-packet audit logs. |

---

## 3. End-to-End Architecture & Data Flow

```mermaid
flowchart LR
    subgraph Firmware["Embedded Domain (C11 Nodes)"]
        N1["node_101 (JSON ~126B)<br/>RingBuffer + Physics + CRC-16"]
        N2["node_102 (Binary 25B)<br/>RingBuffer + Physics + CRC-16"]
    end

    subgraph Broker["Transport Domain"]
        MOSQ["Eclipse Mosquitto (:1883)<br/>QoS 1 | Retained LWT | Wildcards"]
    end

    subgraph Gateway["Edge Gateway (Python)"]
        VAL["Validator<br/>JSON / Binary + Bounds + CRC-16"]
        SEQ["SequenceTracker<br/>ok / gap / duplicate / reset"]
        LOG["JSONL Audit Logs<br/>validated & errors"]
        VAL --> SEQ --> LOG
    end

    subgraph Console["Presentation & Control"]
        DASH["Live Web Console (:8080)<br/>Per-Node Graphs + Hz Control"]
    end

    N1 -->|"devices/node_101/telemetry"| MOSQ
    N2 -->|"devices/node_102/telemetry"| MOSQ
    MOSQ -->|"devices/+/telemetry & status"| VAL
    LOG -->|"gateway/telemetry/validated & errors & health"| MOSQ
    MOSQ --> DASH
    DASH -->|"POST /api/cmd -> devices/node_id/cmd"| MOSQ
    MOSQ -->|"Downlink: interval_ms, pause, fault"| N1
    MOSQ -->|"Downlink: interval_ms, pause, fault"| N2
```

### Downlink & LWT Sequence

```mermaid
sequenceDiagram
    participant Node as C Sensor Node
    participant Broker as Mosquitto (:1883)
    participant GW as Python Gateway
    participant UI as Web Console (:8080)

    Note over Node,Broker: Connect with LWT: devices/node_101/status = "offline" (retain=true)
    Node->>Broker: CONNECT + LWT
    Node->>Broker: PUBLISH devices/node_101/status = "online" (QoS 1, retain)
    Broker->>GW: Forward "online"
    loop Every interval_ms (default 500ms)
        Node->>Broker: PUBLISH telemetry + CRC-16 (QoS 1)
        Broker-->>Node: PUBACK
        Broker->>GW: Deliver telemetry
        GW->>GW: Validate schema/bounds/CRC + SequenceTracker
        GW->>Broker: PUBLISH gateway/telemetry/validated + gateway/health
        Broker->>UI: Update per-node sparklines & counters
    end
    UI->>Broker: PUBLISH devices/node_101/cmd {"interval_ms":200}
    Broker->>Node: Deliver command (updates atomic interval to 5 Hz)
```

---

## 4. Wire Protocol & Memory Specifications

### A. In-Memory C Struct (`firmware/telemetry.h`)
`TelemetryPacket` orders fields from largest to smallest (`32-bit -> 16-bit -> 8-bit`) to minimize compiler alignment padding (`24 bytes` total on 32/64-bit targets):

| Field | Type | Size | Description |
| :--- | :--- | :---: | :--- |
| `seq_id` | `uint32_t` | 4 B | Monotonic per-boot sequence counter |
| `uptime_ms` | `uint32_t` | 4 B | Simulated node uptime in milliseconds |
| `temperature_c` | `float` | 4 B | IEEE-754 temperature (°C) |
| `voltage_v` | `float` | 4 B | IEEE-754 bus voltage (V) |
| `device_id` | `uint16_t` | 2 B | Unique node identifier (`101`, `102`, ...) |
| `rpm` | `uint16_t` | 2 B | Motor speed (RPM) |
| `status_flags` | `uint8_t` | 1 B | Bitmask: `0x01` = `OVER_TEMP`, `0x02` = `LOW_VOLT` |
| `crc16` | `uint16_t` | 2 B | CRC-16-CCITT checksum |

### B. 25-Byte Packed Binary Wire Frame (`--binary`)
Explicit little-endian serialization (`telemetry_to_binary()` in `firmware/sensor_sim.c`) eliminates struct-padding and CPU-endianness dependencies across x86, ARM Cortex-M, and ESP32:

```text
Byte Offset:  0   1   2..5     6..9       10..13    14..17    18..19    20..21   22      23..24
             +---+---+--------+----------+---------+---------+---------+--------+-------+--------+
Field:       | 0xAA  | seq_id | uptime_ms| temp_c  | volt_v  | dev_id  |  rpm   | flags | crc16  |
             | 0x55  | (u32)  |  (u32)   |  (f32)  |  (f32)  |  (u16)  | (u16)  | (u8)  | (u16)  |
             +---+---+--------+----------+---------+---------+---------+--------+-------+--------+
                     |<---------------- CRC-16-CCITT (0x1021, init 0xFFFF) ------------->|
```

* **Python Unpack Format:** `struct.Struct("<2sIIffHHBH")` (`25 bytes`).
* **Bandwidth Comparison at 2 Hz (`500 ms`):**
  * JSON (`~126 B`): `~252 B/s` (`~2.0 kbps`)
  * Binary (`25 B`): `50 B/s` (`0.4 kbps`) — **~5× bandwidth reduction**.

---

## 5. Concurrency & Thread-Safety Model

| Component | Threads | Synchronization Mechanism |
| :--- | :--- | :--- |
| **C Firmware (`mqtt_client.c`)** | Main sampling loop + `libmosquitto` background I/O thread (`mosquitto_loop_start`) | Lock-free C11 `<stdatomic.h>` (`atomic_bool`, `atomic_uint`, `atomic_int`) for `connected`, `cmd_interval_ms`, `cmd_paused`, `cmd_drop_every`, and `cmd_fault_inject`. |
| **Dashboard (`dashboard/app.py`)** | `paho-mqtt` background thread + `ThreadingHTTPServer` request threads | `threading.Lock` guarding `DashboardState` (`_samples`, `_samples_by_node`, `_errors`, `_health`). |

---

## 6. Failure Modes & Recovery Matrix

| Failure Mode | Detection Mechanism | System Response |
| :--- | :--- | :--- |
| **Broker Unreachable / Disconnect** | `on_disconnect_cb` sets `atomic_bool connected = false` | `main.c` halts popping from `TelemetryRingBuffer` (16 slots), buffering samples in RAM until `libmosquitto` reconnects with exponential backoff (`1s–10s`). |
| **Ring Buffer Overflow** | `rb->count >= RING_BUFFER_CAPACITY` | `ring_buffer_push()` rejects newest sample, increments `overflow_count`, and logs `[WARN]` without crashing or overwriting unread data. |
| **Bit Corruption / Tampering** | `CRC-16-CCITT` mismatch in `validator.py` | Packet rejected (`crc_mismatch`), logged to `logs/telemetry_errors.jsonl`, published to `gateway/telemetry/errors`, and `health` switches to `ALERT`. |
| **Out-of-Bounds / Malformed Payload** | `validator.py` (`temperature_c` outside `[-40, 150]`, `bool` type, bad JSON) | Packet rejected, logged to error audit table, never forwarded to dashboard plots. |
| **Dropped Packet (Network Loss)** | `SequenceTracker`: `seq_id > last + 1` | Computes exact drop count (`seq_id - last - 1`), flags `seq_status = "gap"`, and `health` transitions to `DEGRADED`. |
| **Duplicate Packet (QoS 1 Retry)** | `SequenceTracker`: `seq_id == last` | Flags `seq_status = "duplicate"` and increments `total_duplicates`. |
| **Node Crash / Power Loss** | Mosquitto **Last Will & Testament (LWT)** | Broker publishes retained `"offline"` to `devices/node_<id>/status`; dashboard updates node badge to `offline`. |

---

## 7. Security Boundaries & Hardware Porting Path

### Current Simulation Boundaries (Development Scope)
- Runs over local loopback (`127.0.0.1:1883`) without TLS or broker authentication.
- Production deployment requires enabling **MQTTS (port `8883`, TLS 1.2+)** with X.509 certificates and Mosquitto ACLs/passwords.

### ESP32 / ESP-IDF / FreeRTOS Migration
1. **Unchanged Modules:** `firmware/telemetry.h`, `firmware/ring_buffer.c`, `gateway/*`, `dashboard/*`.
2. **Hardware Driver Swap:** Replace `sensor_sim_sample()` with `adc_oneshot` / I2C / SPI drivers inside a high-priority FreeRTOS `sensor_task` pushing to `xQueueCreate()`.
3. **Network Stack Swap:** Replace `libmosquitto` in `mqtt_client.c` with ESP-IDF's `esp_mqtt_client` over `esp_wifi` (**2.4 GHz 802.11 b/g/n**) and LwIP in a lower-priority `mqtt_task`.
