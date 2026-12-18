# System Architecture & Data Flow

## End-to-End Pipeline

```mermaid
flowchart LR
    subgraph Firmware["Embedded Domain (C11 Nodes)"]
        N1["node_101 (JSON ~126B)<br/>RingBuffer + Physics + CRC-16"]
        N2["node_102 (Binary 25B)<br/>RingBuffer + Physics + CRC-16"]
    end

    subgraph Broker["Transport Domain"]
        MOSQ["Eclipse Mosquitto (:1883)<br/>QoS 1 | Retained LWT | Wildcards"]
    end

    subgraph Gateway["Edge Gateway (Python)"]
        VAL["Validator<br/>JSON / Binary + Bounds + CRC-16"]
        SEQ["SequenceTracker<br/>ok / gap / duplicate / reset"]
        LOG["JSONL Audit Logs<br/>validated & errors"]
        VAL --> SEQ --> LOG
    end

    subgraph Console["Presentation & Control"]
        DASH["Live Web Console (:8080)<br/>Per-Node Graphs + Hz Control"]
    end

    N1 -->|"devices/node_101/telemetry"| MOSQ
    N2 -->|"devices/node_102/telemetry"| MOSQ
    MOSQ -->|"devices/+/telemetry & status"| VAL
    LOG -->|"gateway/telemetry/validated & errors & health"| MOSQ
    MOSQ --> DASH
    DASH -->|"POST /api/cmd -> devices/node_id/cmd"| MOSQ
    MOSQ -->|"Downlink: interval_ms, pause, fault"| N1
    MOSQ -->|"Downlink: interval_ms, pause, fault"| N2
```

## Downlink Control & LWT Sequence

```mermaid
sequenceDiagram
    participant Node as C Sensor Node
    participant Broker as Mosquitto (:1883)
    participant GW as Python Gateway
    participant UI as Web Console (:8080)

    Note over Node,Broker: Connect with LWT: devices/node_101/status = "offline" (retain=true)
    Node->>Broker: CONNECT + LWT
    Node->>Broker: PUBLISH devices/node_101/status = "online" (QoS 1, retain)
    Broker->>GW: Forward "online"
    loop Every interval_ms (default 500ms)
        Node->>Broker: PUBLISH telemetry + CRC-16 (QoS 1)
        Broker-->>Node: PUBACK
        Broker->>GW: Deliver telemetry
        GW->>GW: Validate schema/bounds/CRC + SequenceTracker
        GW->>Broker: PUBLISH gateway/telemetry/validated + gateway/health
        Broker->>UI: Update per-node sparklines & counters
    end
    UI->>Broker: PUBLISH devices/node_101/cmd {"interval_ms":200}
    Broker->>Node: Deliver command (updates atomic interval to 5 Hz)
```

## MQTT Topic Map

| Topic | Direction | QoS | Retain | Payload |
| :--- | :--- | :---: | :---: | :--- |
| `devices/node_<id>/telemetry` | Node → Gateway | 1 | No | JSON or 25-byte binary telemetry frame |
| `devices/node_<id>/status` | Node → Gateway | 1 | Yes | `"online"` on connect, `"offline"` on exit/LWT |
| `devices/node_<id>/cmd` | Dashboard → Node | 1 | No | `{"interval_ms": N}`, `{"pause": bool}`, `{"drop_every": N}`, `{"fault": bool}` |
| `gateway/telemetry/validated` | Gateway → Dashboard | 1 | No | Validated, UTC-timestamped telemetry + `encoding` + `frame_bytes` |
| `gateway/telemetry/errors` | Gateway → Dashboard | 1 | No | Rejected packet metadata (`error`, `raw`, `received_at`) |
| `gateway/health` | Gateway → Dashboard | 1 | Yes | Aggregated `valid`, `invalid`, `dropped`, `duplicates`, `devices` |
