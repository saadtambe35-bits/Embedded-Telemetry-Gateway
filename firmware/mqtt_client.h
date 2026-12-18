#ifndef MQTT_CLIENT_H
#define MQTT_CLIENT_H

#include <mosquitto.h>
#include <stdatomic.h>
#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

typedef struct {
    struct mosquitto *mosq;
    atomic_bool       connected;
    atomic_uint       cmd_interval_ms; /* 0 = no change requested */
    atomic_bool       cmd_paused;
    atomic_int        cmd_drop_every;  /* -1 = no change, >=0 = new drop_every */
    atomic_bool       cmd_fault_inject;
    char              host[64];
    int               port;
    char              topic[128];
    char              status_topic[128];
    char              cmd_topic[128];
} MqttClient;

bool mqtt_client_init(MqttClient *client,
                      const char *client_id,
                      const char *host,
                      int port,
                      const char *topic,
                      const char *status_topic,
                      const char *cmd_topic);

bool mqtt_client_is_connected(const MqttClient *client);
uint32_t mqtt_client_take_interval_ms(MqttClient *client);
bool mqtt_client_is_paused(const MqttClient *client);
int mqtt_client_take_drop_every(MqttClient *client);
bool mqtt_client_is_fault_injected(const MqttClient *client);

bool mqtt_client_publish(MqttClient *client,
                         const char *payload,
                         size_t len,
                         int qos);

void mqtt_client_cleanup(MqttClient *client);

#endif /* MQTT_CLIENT_H */
