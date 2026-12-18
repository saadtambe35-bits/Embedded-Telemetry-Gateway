#include "mqtt_client.h"

#include <stdio.h>
#include <string.h>

static void on_connect_cb(struct mosquitto *mosq, void *userdata, int rc) {
    MqttClient *client = (MqttClient *)userdata;
    if (!client) {
        return;
    }

    if (rc == 0) {
        atomic_store(&client->connected, true);
        printf("[MQTT] Connected to %s:%d (topic=%s)\n",
               client->host, client->port, client->topic);
        if (client->status_topic[0] != '\0') {
            mosquitto_publish(mosq, NULL, client->status_topic,
                              6, "online", 1, true);
        }
    } else {
        atomic_store(&client->connected, false);
        fprintf(stderr, "[MQTT] Connect failed: %s\n", mosquitto_connack_string(rc));
    }
    fflush(stdout);
}

static void on_disconnect_cb(struct mosquitto *mosq, void *userdata, int rc) {
    (void)mosq;
    MqttClient *client = (MqttClient *)userdata;
    if (!client) {
        return;
    }

    atomic_store(&client->connected, false);
    if (rc != 0) {
        fprintf(stderr, "[MQTT] Unexpected disconnect (rc=%d: %s)\n",
                rc, mosquitto_strerror(rc));
    } else {
        printf("[MQTT] Disconnected cleanly.\n");
    }
    fflush(stdout);
}

bool mqtt_client_init(MqttClient *client,
                      const char *client_id,
                      const char *host,
                      int port,
                      const char *topic,
                      const char *status_topic) {
    if (!client || !client_id || !host || !topic) {
        return false;
    }

    memset(client, 0, sizeof(*client));
    atomic_init(&client->connected, false);
    snprintf(client->host, sizeof(client->host), "%s", host);
    client->port = port;
    snprintf(client->topic, sizeof(client->topic), "%s", topic);
    if (status_topic) {
        snprintf(client->status_topic, sizeof(client->status_topic), "%s", status_topic);
    }

    mosquitto_lib_init();

    client->mosq = mosquitto_new(client_id, true, client);
    if (!client->mosq) {
        fprintf(stderr, "[MQTT] Failed to create mosquitto instance\n");
        mosquitto_lib_cleanup();
        return false;
    }

    mosquitto_connect_callback_set(client->mosq, on_connect_cb);
    mosquitto_disconnect_callback_set(client->mosq, on_disconnect_cb);
    mosquitto_reconnect_delay_set(client->mosq, 1, 10, true);

    /* Configure Last Will and Testament (LWT) before connecting */
    if (client->status_topic[0] != '\0') {
        int will_rc = mosquitto_will_set(client->mosq, client->status_topic,
                                         7, "offline", 1, true);
        if (will_rc != MOSQ_ERR_SUCCESS) {
            fprintf(stderr, "[MQTT] will_set warning: %s\n", mosquitto_strerror(will_rc));
        }
    }

    int rc = mosquitto_connect_async(client->mosq, client->host, client->port, 60);
    if (rc != MOSQ_ERR_SUCCESS) {
        fprintf(stderr, "[MQTT] connect_async error: %s\n", mosquitto_strerror(rc));
        mosquitto_destroy(client->mosq);
        client->mosq = NULL;
        mosquitto_lib_cleanup();
        return false;
    }

    rc = mosquitto_loop_start(client->mosq);
    if (rc != MOSQ_ERR_SUCCESS) {
        fprintf(stderr, "[MQTT] loop_start error: %s\n", mosquitto_strerror(rc));
        mosquitto_destroy(client->mosq);
        client->mosq = NULL;
        mosquitto_lib_cleanup();
        return false;
    }

    return true;
}

bool mqtt_client_is_connected(const MqttClient *client) {
    if (!client) {
        return false;
    }
    return atomic_load(&client->connected);
}

bool mqtt_client_publish(MqttClient *client,
                         const char *payload,
                         size_t len,
                         int qos) {
    if (!client || !client->mosq || !payload || len == 0) {
        return false;
    }

    if (!mqtt_client_is_connected(client)) {
        return false;
    }

    int rc = mosquitto_publish(client->mosq, NULL, client->topic,
                               (int)len, payload, qos, false);
    if (rc != MOSQ_ERR_SUCCESS) {
        fprintf(stderr, "[MQTT] publish failed: %s\n", mosquitto_strerror(rc));
        return false;
    }
    return true;
}

void mqtt_client_cleanup(MqttClient *client) {
    if (!client) {
        return;
    }
    if (client->mosq) {
        if (mqtt_client_is_connected(client) && client->status_topic[0] != '\0') {
            mosquitto_publish(client->mosq, NULL, client->status_topic,
                              7, "offline", 1, true);
        }
        mosquitto_disconnect(client->mosq);
        mosquitto_loop_stop(client->mosq, false);
        mosquitto_destroy(client->mosq);
        client->mosq = NULL;
    }
    mosquitto_lib_cleanup();
}
