#include "telemetry.h"

void ring_buffer_init(TelemetryRingBuffer *rb) {
    if (!rb) {
        return;
    }
    rb->head = 0;
    rb->tail = 0;
    rb->count = 0;
    rb->overflow_count = 0;
}

bool ring_buffer_push(TelemetryRingBuffer *rb, const TelemetryPacket *pkt) {
    if (!rb || !pkt) {
        return false;
    }

    if (rb->count >= RING_BUFFER_CAPACITY) {
        /* Buffer full: reject newest sample and record overflow */
        rb->overflow_count++;
        return false;
    }

    rb->items[rb->head] = *pkt;
    rb->head = (rb->head + 1) % RING_BUFFER_CAPACITY;
    rb->count++;
    return true;
}

bool ring_buffer_pop(TelemetryRingBuffer *rb, TelemetryPacket *out_pkt) {
    if (!rb || !out_pkt || rb->count == 0) {
        return false;
    }

    *out_pkt = rb->items[rb->tail];
    rb->tail = (rb->tail + 1) % RING_BUFFER_CAPACITY;
    rb->count--;
    return true;
}
