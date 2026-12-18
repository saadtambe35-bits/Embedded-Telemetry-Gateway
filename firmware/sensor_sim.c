#include "telemetry.h"

#include <stdio.h>
#include <stdlib.h>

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

    /* Temperature rises slightly with higher RPM, cools toward 30C at idle */
    float thermal_eq = 30.0f + (state->rpm / 3200.0f) * 45.0f;
    state->temp_c += 0.12f * (thermal_eq - state->temp_c) + unit_noise() * 0.4f;

    /* Bus voltage sags slightly under higher RPM load */
    float nominal_v = 12.7f - (state->rpm / 3200.0f) * 0.9f;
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

    return pkt;
}

int telemetry_to_json(const TelemetryPacket *pkt, char *buf, size_t buf_size) {
    if (!pkt || !buf || buf_size == 0) {
        return -1;
    }

    int written = snprintf(
        buf,
        buf_size,
        "{\"device_id\":%u,\"seq_id\":%u,\"uptime_ms\":%u,"
        "\"temperature_c\":%.2f,\"voltage_v\":%.2f,\"rpm\":%u,\"status_flags\":%u}",
        (unsigned)pkt->device_id,
        (unsigned)pkt->seq_id,
        (unsigned)pkt->uptime_ms,
        pkt->temperature_c,
        pkt->voltage_v,
        (unsigned)pkt->rpm,
        (unsigned)pkt->status_flags
    );

    if (written < 0 || (size_t)written >= buf_size) {
        return -1; /* Encoding error or buffer truncation */
    }

    return written;
}
