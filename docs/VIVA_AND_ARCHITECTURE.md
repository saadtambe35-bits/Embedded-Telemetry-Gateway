# Viva & Architecture Guide — Embedded Telemetry Gateway

This document explains **why every technology was chosen**, how data flows end-to-end, and how to answer common viva/interview questions.

---

## 1. Why Each Technology Was Chosen

### Why C11 for the Sensor Node (instead of Python)?
- Real microcontrollers (ESP32, STM32, automotive ECUs) run C/C++ firmware because they have strict RAM limits (kilobytes) and real-time timing requirements.
- Python has a Garbage Collector (GC) and dynamic memory, which cause unpredictable pauses.
- Writing the simulated node in C lets us practice **static memory allocation**, **bitmask flags**, **struct alignment**, **ring buffers**, and **CRC-16**—and makes the code directly portable to **ESP-IDF / FreeRTOS**.

### Why MQTT + Mosquitto (instead of ROS or HTTP)?
- **MQTT vs. ROS / ROS 2:**
  - Both MQTT and ROS use a **Publish–Subscribe** architecture with named **topics**.
  - Full ROS 2 (DDS) requires hundreds of MBs of RAM and a Linux computer (Raspberry Pi / Jetson), so it does not fit on a microcontroller like an ESP32.
  - **MQTT** is lightweight enough for tiny MCUs over **2.4 GHz Wi-Fi** (TCP port `1883`). In real robotics systems, low-level sensor/motor MCUs publish via MQTT (or micro-ROS), and the Python gateway can bridge validated data into ROS 2 on the main computer.
- **MQTT vs. HTTP:**
  - HTTP opens/closes heavy request-response connections for every reading and cannot easily push commands *down* to a sensor behind a router.
  - MQTT maintains one lightweight persistent TCP socket, supports **QoS 1** (`PUBACK` delivery confirmation), **Last Will & Testament (LWT)** crash detection, and **bidirectional downlink control** (`devices/node_<id>/cmd`).

### Why Both JSON (~126 B) and 25-Byte Binary (`0xAA 0x55`)?
- **JSON (`node_101`):** Human-readable text, easy to inspect in logs and debug, but ~5× larger.
- **25-Byte Packed Binary (`node_102`):** Compact little-endian wire frame (`2B magic + 19B payload + 2B CRC-16 + 2B seq/flags`), saving ~80% bandwidth and CPU time on constrained links.
- Running **both** simultaneously proves the gateway handles both human-friendly debugging and high-efficiency embedded framing.

### Why Python for the Gateway & Dashboard?
- The edge gateway runs on a laptop/Raspberry Pi where Python excels at strict JSON/binary validation (`struct.Struct`), sequence tracking, UTC timestamping, JSONL audit logging, and serving the live HTTP/SVG dashboard (`ThreadingHTTPServer`) with zero external web frameworks.

### Why Linux (WSL Ubuntu)?
- Provides the native POSIX toolchain (`gcc`, `make`, `mosquitto`, `libmosquitto-dev`, `python3`) matching production Linux edge gateways.

---

## 2. Core Engineering Concepts Used

| Concept | Where It Lives | Why It Matters |
| :--- | :--- | :--- |
| **Zero `malloc()` / Static Memory** | `firmware/telemetry.h`, `ring_buffer.c` | Prevents heap fragmentation and non-deterministic allocation latency on MCUs. |
| **Struct Alignment (24 bytes)** | `TelemetryPacket` in `telemetry.h` | Ordering fields `32-bit -> 16-bit -> 8-bit` minimizes compiler padding. |
| **16-Slot Ring Buffer** | `ring_buffer.c` | Decouples sensor sampling from network I/O; buffers readings if the broker disconnects. |
| **Bitmask Status Flags** | `STATUS_OVER_TEMP (0x01)`, `STATUS_LOW_VOLT (0x02)` | Packs 8 independent hardware fault flags into 1 byte using bitwise OR/AND. |
| **Explicit Little-Endian Packing** | `telemetry_to_binary()` in `sensor_sim.c` | Avoids `memcpy(&pkt)` padding/endianness bugs across x86, ARM, and ESP32. |
| **CRC-16-CCITT (`0x1021`)** | `sensor_sim.c` & `gateway/validator.py` | Detects bit-level corruption or tampering before data reaches the dashboard. |
| **Thread-Safe Atomics** | `atomic_bool` / `atomic_int` in `mqtt_client.c` | Prevents data races between `libmosquitto`'s background thread and the main loop. |
| **QoS 1 + Sequence Tracker** | `gateway/gateway.py` | QoS 1 prevents silent loss; `SequenceTracker` catches `gap`, `duplicate`, and `reset`. |
| **Last Will & Testament (LWT)** | `mosquitto_will_set()` in `mqtt_client.c` | Broker automatically publishes `"offline"` if a node crashes unexpectedly. |

---

## 3. Transfer Frequency, Bandwidth & Wireless Band (ESP32 → Laptop)

- **Wireless Band:** ESP32 uses **2.4 GHz Wi-Fi** (IEEE `802.11 b/g/n`) over TCP/IP (MQTT port `1883`, or `8883` with TLS).
- **Frequency (`Hz = 1000 / interval_ms`):**
  - Default `500 ms` = **2 Hz**; remote control buttons test **1 Hz** to **10 Hz** (`100 ms`).
  - Real firmware samples fast locally (e.g., 50–100 Hz into a ring buffer) and transmits slower or batched to avoid TCP/Wi-Fi header overhead.
- **Bandwidth Comparison at 2 Hz:**
  - JSON (~126 bytes): `126 × 2 = 252 B/s` (~2.0 kbps)
  - Binary (25 bytes): `25 × 2 = 50 B/s` (~0.4 kbps) — **~5× smaller**.

---

## 4. Top Viva Questions & Ready Answers

1. **Q: Did you use ROS?**
   *A: No, we used MQTT with Mosquitto because our target node is a resource-constrained microcontroller (ESP32) where full ROS 2/DDS is too heavy. Both use Publish–Subscribe topics, and the Python gateway can easily bridge validated MQTT telemetry into ROS 2.*
2. **Q: What happens if the broker disconnects while the sensor is sampling?**
   *A: `main.c` checks `mqtt_client_is_connected()`. While disconnected, samples stay in the 16-slot `TelemetryRingBuffer` in RAM and flush in order once reconnected.*
3. **Q: How do you know if a packet was lost or corrupted?**
   *A: `SequenceTracker` checks `seq_id` gaps (`seq_id > last + 1`), and `validator.py` recomputes **CRC-16-CCITT** and checks physical bounds (`temperature_c` in `[-40, 150]`).*
4. **Q: How do you know if a sensor node crashed vs. stopped sending?**
   *A: MQTT **Last Will & Testament (LWT)** on `devices/node_<id>/status` automatically notifies the gateway with `"offline"` if the TCP connection drops without a clean disconnect.*
5. **Q: How would you move this to a real ESP32?**
   *A: Keep `telemetry.h` and `ring_buffer.c` unchanged; replace `sensor_sim.c` with `adc_oneshot`/I2C drivers inside a high-priority FreeRTOS `sensor_task` pushing to an `xQueue`, and swap `libmosquitto` for ESP-IDF's `esp_mqtt_client`.*
