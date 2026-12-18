# Technology Stack & Engineering Rationale

| Subsystem | Technology | Rationale |
| :--- | :--- | :--- |
| **Firmware Node** | **C11 (`gcc -Wall -Wextra -Werror -O2`)** | Deterministic memory footprint, zero garbage-collection pauses, explicit struct layout and bitmasking, and direct portability to bare-metal or RTOS MCUs. |
| **Transport Protocol** | **MQTT v3.1.1 over TCP/IP (`1883`)** | Publish–Subscribe decoupling similar to ROS, but lightweight enough for kilobyte-RAM MCUs over 2.4 GHz Wi-Fi. Provides **QoS 1** (`PUBACK`), **Last Will & Testament (LWT)**, and **downlink command routing** without HTTP request/response overhead. |
| **Broker** | **Eclipse Mosquitto** | Industry-standard, low-footprint C broker supporting retained messages, wildcard subscriptions (`devices/+/telemetry`), and LWT state management. |
| **Wire Encodings** | **JSON (~126 B) + 25-Byte Binary** | Demonstrates both human-readable observability (`node_101`) and bandwidth-optimized binary framing (`node_102`, **~5× payload reduction**). |
| **Edge Gateway** | **Python 3.11 + `paho-mqtt`** | Rapid schema/bounds validation, `struct.Struct` binary unpacking, per-device sequence tracking, UTC timestamping, and JSONL audit persistence. |
| **Console UI** | **Python `ThreadingHTTPServer` + SVG** | Zero external frontend/CDN dependencies; renders per-node live sparklines, Min/Max/Avg KPIs, bandwidth telemetry (`Hz` / `B/s`), and rejected-packet audit logs. |
| **Environment** | **Linux (WSL Ubuntu) + Git** | Native POSIX toolchain (`gcc`, `make`, `libmosquitto-dev`, `mosquitto`) matching production Linux edge gateways. |

## Why MQTT Instead of ROS or HTTP?
- **vs. ROS / ROS 2:** Both use Publish–Subscribe topics, but ROS 2/DDS requires hundreds of MBs of RAM and a Linux host computer. MQTT runs natively on kilobyte-RAM microcontrollers (like ESP32) and can later bridge into ROS 2 through the Python gateway.
- **vs. HTTP:** HTTP uses heavy stateless request-response headers per sample and cannot easily push downlink commands to nodes behind NAT/routers. MQTT keeps one persistent TCP connection for bidirectional, low-overhead messaging.
