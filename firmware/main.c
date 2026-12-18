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
    uint16_t device_id = 101;
    const char *mqtt_host = "127.0.0.1";
    int mqtt_port = 1883;
    char mqtt_topic[128] = {0};
    char status_topic[128] = {0};
    char cmd_topic[128] = {0};
    char client_id[64] = {0};
    uint32_t drop_every = 0;
    bool use_mqtt = true;
    bool binary_mode = false;

    for (int i = 1; i < argc; i++) {
        if (strcmp(argv[i], "--count") == 0 && i + 1 < argc) {
            max_samples = (uint32_t)strtoul(argv[++i], NULL, 10);
        } else if (strcmp(argv[i], "--interval") == 0 && i + 1 < argc) {
            sample_interval_ms = (uint32_t)strtoul(argv[++i], NULL, 10);
        } else if (strcmp(argv[i], "--id") == 0 && i + 1 < argc) {
            device_id = (uint16_t)strtoul(argv[++i], NULL, 10);
        } else if (strcmp(argv[i], "--host") == 0 && i + 1 < argc) {
            mqtt_host = argv[++i];
        } else if (strcmp(argv[i], "--port") == 0 && i + 1 < argc) {
            mqtt_port = atoi(argv[++i]);
        } else if (strcmp(argv[i], "--topic") == 0 && i + 1 < argc) {
            snprintf(mqtt_topic, sizeof(mqtt_topic), "%s", argv[++i]);
        } else if (strcmp(argv[i], "--drop-every") == 0 && i + 1 < argc) {
            drop_every = (uint32_t)strtoul(argv[++i], NULL, 10);
        } else if (strcmp(argv[i], "--binary") == 0) {
            binary_mode = true;
        } else if (strcmp(argv[i], "--no-mqtt") == 0) {
            use_mqtt = false;
        }
    }

    if (mqtt_topic[0] == '\0') {
        snprintf(mqtt_topic, sizeof(mqtt_topic), "devices/node_%u/telemetry", (unsigned)device_id);
    }
    snprintf(status_topic, sizeof(status_topic), "devices/node_%u/status", (unsigned)device_id);
    snprintf(cmd_topic, sizeof(cmd_topic), "devices/node_%u/cmd", (unsigned)device_id);
    snprintf(client_id, sizeof(client_id), "sensor_node_%u", (unsigned)device_id);

    signal(SIGINT, handle_signal);
    signal(SIGTERM, handle_signal);
    srand((unsigned int)time(NULL) ^ (unsigned int)device_id);

    TelemetryRingBuffer tx_buffer;
    SensorSimState sim;
    ring_buffer_init(&tx_buffer);
    sensor_sim_init(&sim, device_id);

    MqttClient mqtt;
    if (use_mqtt) {
        if (!mqtt_client_init(&mqtt, client_id, mqtt_host, mqtt_port,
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
    uint8_t bin_buf[BINARY_FRAME_SIZE];
    uint32_t produced = 0;

    printf("[SIM] Sensor node started (device_id=%u, interval=%ums, mode=%s, mqtt=%s)\n",
           (unsigned)sim.device_id,
           (unsigned)sample_interval_ms,
           binary_mode ? "binary" : "json",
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
            int new_drop = mqtt_client_take_drop_every(&mqtt);
            if (new_drop >= 0) {
                drop_every = (uint32_t)new_drop;
                printf("[CMD] Packet drop simulation set to drop_every=%u\n",
                       (unsigned)drop_every);
                fflush(stdout);
            }
            sim.fault_inject = mqtt_client_is_fault_injected(&mqtt);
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

            if (drop_every > 0 && (out_pkt.seq_id % drop_every) == 0) {
                printf("[FAULT] Simulated packet drop for seq=%u\n",
                       (unsigned)out_pkt.seq_id);
                fflush(stdout);
                continue;
            }

            if (binary_mode) {
                int blen = telemetry_to_binary(&out_pkt, bin_buf, sizeof(bin_buf));
                if (blen < 0) {
                    fprintf(stderr, "[ERR] Binary serialization failed for seq=%u\n",
                            (unsigned)out_pkt.seq_id);
                    continue;
                }
                if (use_mqtt) {
                    if (mqtt_client_publish(&mqtt, (const char *)bin_buf, (size_t)blen, 1)) {
                        printf("[PUB-BIN] dev=%u seq=%u bytes=%d crc=%u\n",
                               (unsigned)out_pkt.device_id,
                               (unsigned)out_pkt.seq_id,
                               blen,
                               (unsigned)crc16_ccitt_bytes(&bin_buf[2], 21));
                    } else {
                        fprintf(stderr, "[WARN] Binary publish failed for seq=%u\n",
                                (unsigned)out_pkt.seq_id);
                    }
                }
            } else {
                int len = telemetry_to_json(&out_pkt, json_buf, sizeof(json_buf));
                if (len < 0) {
                    fprintf(stderr, "[ERR] JSON serialization failed for seq=%u\n",
                            (unsigned)out_pkt.seq_id);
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
