#ifndef TELEMETRY_H
#define TELEMETRY_H

#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

#define RING_BUFFER_CAPACITY 16
#define JSON_BUFFER_SIZE 256
#define BINARY_FRAME_SIZE 25
#define BINARY_MAGIC_0 0xAAu
#define BINARY_MAGIC_1 0x55u

/* Status bitmask flags (1 byte = 8 independent hardware/fault flags) */
#define STATUS_OK        0x00u
#define STATUS_OVER_TEMP 0x01u
#define STATUS_LOW_VOLT  0x02u

/*
 * TelemetryPacket:
 * Fields are ordered from 32-bit -> 16-bit -> 8-bit to minimize
 * compiler padding on 32-bit/64-bit architectures.
 */
typedef struct {
    uint32_t seq_id;
    uint32_t uptime_ms;
    float    temperature_c;
    float    voltage_v;
    uint16_t device_id;
    uint16_t rpm;
    uint8_t  status_flags;
    uint16_t crc16;
} TelemetryPacket;

/* Fixed-size circular buffer (no heap allocation) */
typedef struct {
    TelemetryPacket items[RING_BUFFER_CAPACITY];
    size_t          head;
    size_t          tail;
    size_t          count;
    uint32_t        overflow_count;
} TelemetryRingBuffer;

/* Internal state for physics-based sensor emulation */
typedef struct {
    uint16_t device_id;
    uint32_t next_seq_id;
    uint32_t uptime_ms;
    float    temp_c;
    float    voltage_v;
    float    rpm;
    float    rpm_target;
    bool     fault_inject;
} SensorSimState;

/* Ring buffer API */
void ring_buffer_init(TelemetryRingBuffer *rb);
bool ring_buffer_push(TelemetryRingBuffer *rb, const TelemetryPacket *pkt);
bool ring_buffer_pop(TelemetryRingBuffer *rb, TelemetryPacket *out_pkt);

/* Sensor simulator & serialization API */
void sensor_sim_init(SensorSimState *state, uint16_t device_id);
TelemetryPacket sensor_sim_sample(SensorSimState *state, uint32_t dt_ms);
uint16_t telemetry_compute_crc16(const TelemetryPacket *pkt);
uint16_t crc16_ccitt_bytes(const uint8_t *data, size_t len);
int telemetry_to_json(const TelemetryPacket *pkt, char *buf, size_t buf_size);
int telemetry_to_binary(const TelemetryPacket *pkt, uint8_t *buf, size_t buf_size);

#endif /* TELEMETRY_H */
