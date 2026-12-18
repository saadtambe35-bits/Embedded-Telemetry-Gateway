# Wire Protocol & Memory Specifications

## 1. In-Memory C Struct (`firmware/telemetry.h`)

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

## 2. 25-Byte Packed Binary Wire Frame (`--binary`)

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
* **CRC-16-CCITT:** Polynomial `0x1021`, initial value `0xFFFF`, verified in `gateway/validator.py`.

## 3. Transfer Frequency & Bandwidth Comparison (at 2 Hz / `500 ms`)

| Encoding | Frame Size | Bandwidth at 2 Hz | Use Case |
| :--- | :---: | :---: | :--- |
| **JSON** (`node_101`) | ~126 B | ~252 B/s (~2.0 kbps) | Human-readable debugging & audit logs |
| **Binary** (`node_102`) | 25 B | 50 B/s (0.4 kbps) | **~5× smaller** for low-power wireless links (2.4 GHz Wi-Fi / BLE) |
