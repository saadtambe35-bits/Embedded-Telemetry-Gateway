#include "telemetry.h"

#include <stdio.h>
#include <stdlib.h>
#include <string.h>

/* Returns a pseudo-random float in [-1.0, +1.0] */
static float unit_noise(void) {
    return ((float)rand() / (float)RAND_MAX) * 2.0f - 1.0f;
}

void sensor_sim_init(SensorSimState *state, uint16_t device_id) {
    if (!state) {
        return;
    }
    state->device_id = device_id;
    state->next_seq_id = 1;
    state->uptime_ms = 0;
    state->temp_c = 32.0f;
    state->voltage_v = 12.6f;
    state->rpm = 1200.0f;
    state->rpm_target = 2400.0f;
    state->fault_inject = false;
}

TelemetryPacket sensor_sim_sample(SensorSimState *state, uint32_t dt_ms) {
    TelemetryPacket pkt = {0};
    if (!state) {
        return pkt;
    }

    state->uptime_ms += dt_ms;

    /* Smoothly ramp RPM toward target; flip target periodically */
    if ((state->next_seq_id % 10) == 0) {
        state->rpm_target = (state->rpm_target > 2000.0f) ? 1100.0f : 3200.0f;
    }
    state->rpm += 0.25f * (state->rpm_target - state->rpm) + unit_noise() * 35.0f;
    if (state->rpm < 0.0f) {
        state->rpm = 0.0f;
    }

    /* Temperature rises slightly with higher RPM, or surges in fault_inject mode */
    float thermal_eq = state->fault_inject ? 85.0f : (30.0f + (state->rpm / 3200.0f) * 45.0f);
    state->temp_c += (state->fault_inject ? 0.35f : 0.12f) * (thermal_eq - state->temp_c) + unit_noise() * 0.4f;

    /* Bus voltage sags slightly under higher RPM load, or drops below 11.8V in fault_inject mode */
    float nominal_v = state->fault_inject ? 11.1f : (12.7f - (state->rpm / 3200.0f) * 0.9f);
    state->voltage_v = nominal_v + unit_noise() * 0.08f;

    uint8_t flags = STATUS_OK;
    if (state->temp_c > 70.0f) {
        flags |= STATUS_OVER_TEMP;
    }
    if (state->voltage_v < 11.8f) {
        flags |= STATUS_LOW_VOLT;
    }

    pkt.seq_id = state->next_seq_id++;
    pkt.uptime_ms = state->uptime_ms;
    pkt.temperature_c = state->temp_c;
    pkt.voltage_v = state->voltage_v;
    pkt.device_id = state->device_id;
    pkt.rpm = (uint16_t)state->rpm;
    pkt.status_flags = flags;
    pkt.crc16 = telemetry_compute_crc16(&pkt);

    return pkt;
}

uint16_t telemetry_compute_crc16(const TelemetryPacket *pkt) {
    if (!pkt) {
        return 0;
    }

    char canonical[128];
    int n = snprintf(
        canonical,
        sizeof(canonical),
        "%u,%u,%u,%.2f,%.2f,%u,%u",
        (unsigned)pkt->device_id,
        (unsigned)pkt->seq_id,
        (unsigned)pkt->uptime_ms,
        pkt->temperature_c,
        pkt->voltage_v,
        (unsigned)pkt->rpm,
        (unsigned)pkt->status_flags
    );
    if (n <= 0 || (size_t)n >= sizeof(canonical)) {
        return 0;
    }

    /* CRC-16-CCITT (poly 0x1021, init 0xFFFF) */
    return crc16_ccitt_bytes((const uint8_t *)canonical, (size_t)n);
}

uint16_t crc16_ccitt_bytes(const uint8_t *data, size_t len) {
    if (!data || len == 0) {
        return 0;
    }
    uint16_t crc = 0xFFFFu;
    for (size_t i = 0; i < len; i++) {
        crc ^= (uint16_t)data[i] << 8;
        for (int b = 0; b < 8; b++) {
            if (crc & 0x8000u) {
                crc = (uint16_t)((crc << 1) ^ 0x1021u);
            } else {
                crc = (uint16_t)(crc << 1);
            }
        }
    }
    return crc;
}

static void write_u16_le(uint8_t *dst, uint16_t v) {
    dst[0] = (uint8_t)(v & 0xFFu);
    dst[1] = (uint8_t)((v >> 8) & 0xFFu);
}

static void write_u32_le(uint8_t *dst, uint32_t v) {
    dst[0] = (uint8_t)(v & 0xFFu);
    dst[1] = (uint8_t)((v >> 8) & 0xFFu);
    dst[2] = (uint8_t)((v >> 16) & 0xFFu);
    dst[3] = (uint8_t)((v >> 24) & 0xFFu);
}

int telemetry_to_binary(const TelemetryPacket *pkt, uint8_t *buf, size_t buf_size) {
    if (!pkt || !buf || buf_size < BINARY_FRAME_SIZE) {
        return -1;
    }

    uint32_t temp_bits = 0;
    uint32_t volt_bits = 0;
    memcpy(&temp_bits, &pkt->temperature_c, sizeof(temp_bits));
    memcpy(&volt_bits, &pkt->voltage_v, sizeof(volt_bits));

    buf[0] = BINARY_MAGIC_0;
    buf[1] = BINARY_MAGIC_1;
    write_u32_le(&buf[2], pkt->seq_id);
    write_u32_le(&buf[6], pkt->uptime_ms);
    write_u32_le(&buf[10], temp_bits);
    write_u32_le(&buf[14], volt_bits);
    write_u16_le(&buf[18], pkt->device_id);
    write_u16_le(&buf[20], pkt->rpm);
    buf[22] = pkt->status_flags;

    uint16_t crc = crc16_ccitt_bytes(&buf[2], 21);
    write_u16_le(&buf[23], crc);
    return BINARY_FRAME_SIZE;
}

int telemetry_to_json(const TelemetryPacket *pkt, char *buf, size_t buf_size) {
    if (!pkt || !buf || buf_size == 0) {
        return -1;
    }

    int written = snprintf(
        buf,
        buf_size,
        "{\"device_id\":%u,\"seq_id\":%u,\"uptime_ms\":%u,"
        "\"temperature_c\":%.2f,\"voltage_v\":%.2f,\"rpm\":%u,\"status_flags\":%u,\"crc16\":%u}",
        (unsigned)pkt->device_id,
        (unsigned)pkt->seq_id,
        (unsigned)pkt->uptime_ms,
        pkt->temperature_c,
        pkt->voltage_v,
        (unsigned)pkt->rpm,
        (unsigned)pkt->status_flags,
        (unsigned)pkt->crc16
    );

    if (written < 0 || (size_t)written >= buf_size) {
        return -1; /* Encoding error or buffer truncation */
    }

    return written;
}
