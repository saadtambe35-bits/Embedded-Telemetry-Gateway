#define _POSIX_C_SOURCE 199309L
#include "mqtt_client.h"
#include "telemetry.h"

#include <signal.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>

#ifdef _WIN32
#include <windows.h>
static void platform_sleep_ms(uint32_t ms) {
    Sleep(ms);
}
#else
static void platform_sleep_ms(uint32_t ms) {
    struct timespec ts;
    ts.tv_sec = (time_t)(ms / 1000u);
    ts.tv_nsec = (long)((ms % 1000u) * 1000000L);
    nanosleep(&ts, NULL);
}
#endif

static volatile sig_atomic_t g_running = 1;

static void handle_signal(int sig) {
    (void)sig;
    g_running = 0;
}

int main(int argc, char *argv[]) {
    uint32_t max_samples = 0; /* 0 = run continuously */
    uint32_t sample_interval_ms = 500;
    const char *mqtt_host = "127.0.0.1";
    int mqtt_port = 1883;
    const char *mqtt_topic = "devices/node_101/telemetry";
    const char *status_topic = "devices/node_101/status";
    const char *cmd_topic = "devices/node_101/cmd";
    uint32_t drop_every = 0;
    bool use_mqtt = true;

    for (int i = 1; i < argc; i++) {
        if (strcmp(argv[i], "--count") == 0 && i + 1 < argc) {
            max_samples = (uint32_t)strtoul(argv[++i], NULL, 10);
        } else if (strcmp(argv[i], "--interval") == 0 && i + 1 < argc) {
            sample_interval_ms = (uint32_t)strtoul(argv[++i], NULL, 10);
        } else if (strcmp(argv[i], "--host") == 0 && i + 1 < argc) {
            mqtt_host = argv[++i];
        } else if (strcmp(argv[i], "--port") == 0 && i + 1 < argc) {
            mqtt_port = atoi(argv[++i]);
        } else if (strcmp(argv[i], "--topic") == 0 && i + 1 < argc) {
            mqtt_topic = argv[++i];
        } else if (strcmp(argv[i], "--drop-every") == 0 && i + 1 < argc) {
            drop_every = (uint32_t)strtoul(argv[++i], NULL, 10);
        } else if (strcmp(argv[i], "--no-mqtt") == 0) {
            use_mqtt = false;
        }
    }

    signal(SIGINT, handle_signal);
    signal(SIGTERM, handle_signal);
    srand((unsigned int)time(NULL));

    TelemetryRingBuffer tx_buffer;
    SensorSimState sim;
    ring_buffer_init(&tx_buffer);
    sensor_sim_init(&sim, 101);

    MqttClient mqtt;
    if (use_mqtt) {
        if (!mqtt_client_init(&mqtt, "sensor_node_101", mqtt_host, mqtt_port,
                              mqtt_topic, status_topic, cmd_topic)) {
            fprintf(stderr, "[ERR] Failed to initialize MQTT client\n");
            return 1;
        }
        /* Wait briefly for initial broker handshake */
        for (int wait = 0; wait < 20 && !mqtt_client_is_connected(&mqtt); wait++) {
            platform_sleep_ms(100);
        }
    }

    char json_buf[JSON_BUFFER_SIZE];
    uint32_t produced = 0;

    printf("[SIM] Sensor node started (device_id=%u, interval=%ums, mqtt=%s)\n",
           (unsigned)sim.device_id,
           (unsigned)sample_interval_ms,
           use_mqtt ? "enabled" : "disabled");
    fflush(stdout);

    while (g_running && (max_samples == 0 || produced < max_samples)) {
        if (use_mqtt) {
            uint32_t new_interval = mqtt_client_take_interval_ms(&mqtt);
            if (new_interval > 0 && new_interval != sample_interval_ms) {
                sample_interval_ms = new_interval;
                printf("[CMD] Sampling interval updated to %ums (%.1f Hz)\n",
                       (unsigned)sample_interval_ms,
                       1000.0 / (double)sample_interval_ms);
                fflush(stdout);
            }
            if (mqtt_client_is_paused(&mqtt)) {
                platform_sleep_ms(100);
                continue;
            }
        }

        TelemetryPacket pkt = sensor_sim_sample(&sim, sample_interval_ms);

        if (!ring_buffer_push(&tx_buffer, &pkt)) {
            fprintf(stderr, "[WARN] Ring buffer full! Overflows=%u\n",
                    (unsigned)tx_buffer.overflow_count);
        }

        /* Drain ring buffer when transport is ready (or in --no-mqtt mode) */
        while (tx_buffer.count > 0) {
            if (use_mqtt && !mqtt_client_is_connected(&mqtt)) {
                /* Hold packets in ring buffer while broker is unreachable */
                break;
            }

            TelemetryPacket out_pkt;
            if (!ring_buffer_pop(&tx_buffer, &out_pkt)) {
                break;
            }

            int len = telemetry_to_json(&out_pkt, json_buf, sizeof(json_buf));
            if (len < 0) {
                fprintf(stderr, "[ERR] JSON serialization failed for seq=%u\n",
                        (unsigned)out_pkt.seq_id);
                continue;
            }

            if (drop_every > 0 && (out_pkt.seq_id % drop_every) == 0) {
                printf("[FAULT] Simulated packet drop for seq=%u\n",
                       (unsigned)out_pkt.seq_id);
                fflush(stdout);
                continue;
            }

            if (use_mqtt) {
                if (mqtt_client_publish(&mqtt, json_buf, (size_t)len, 1)) {
                    printf("[PUB] %s\n", json_buf);
                } else {
                    fprintf(stderr, "[WARN] Publish failed for seq=%u\n",
                            (unsigned)out_pkt.seq_id);
                }
            } else {
                printf("%s\n", json_buf);
            }
            fflush(stdout);
        }

        produced++;
        if (g_running && (max_samples == 0 || produced < max_samples)) {
            platform_sleep_ms(sample_interval_ms);
        }
    }

    if (use_mqtt) {
        /* Allow final QoS 1 PUBACKs to flush before disconnecting */
        platform_sleep_ms(200);
        mqtt_client_cleanup(&mqtt);
    }

    return 0;
}
