"""Schema, binary-frame, physical-bounds, and CRC-16 validator for embedded telemetry."""

from __future__ import annotations

import json
import struct
from typing import Any

BINARY_MAGIC = b"\xAA\x55"
BINARY_STRUCT = struct.Struct("<2sIIffHHBH")  # 25 bytes total

REQUIRED_FIELDS: dict[str, tuple[type, ...]] = {
    "device_id": (int,),
    "seq_id": (int,),
    "uptime_ms": (int,),
    "temperature_c": (int, float),
    "voltage_v": (int, float),
    "rpm": (int,),
    "status_flags": (int,),
    "crc16": (int,),
}

FIELD_BOUNDS: dict[str, tuple[float, float]] = {
    "device_id": (1, 65535),
    "seq_id": (1, 4294967295),
    "uptime_ms": (0, 4294967295),
    "temperature_c": (-40.0, 150.0),
    "voltage_v": (0.0, 60.0),
    "rpm": (0, 20000),
    "status_flags": (0, 255),
    "crc16": (0, 65535),
}


def crc16_ccitt_bytes(payload: bytes) -> int:
    """Compute CRC-16-CCITT (poly 0x1021, init 0xFFFF) over raw bytes."""
    crc = 0xFFFF
    for byte in payload:
        crc ^= byte << 8
        for _ in range(8):
            if crc & 0x8000:
                crc = ((crc << 1) ^ 0x1021) & 0xFFFF
            else:
                crc = (crc << 1) & 0xFFFF
    return crc


def compute_crc16_ccitt(data: dict[str, Any]) -> int:
    """Compute CRC-16-CCITT over canonical JSON fields matching C firmware."""
    canonical = (
        f"{int(data['device_id'])},{int(data['seq_id'])},{int(data['uptime_ms'])},"
        f"{float(data['temperature_c']):.2f},{float(data['voltage_v']):.2f},"
        f"{int(data['rpm'])},{int(data['status_flags'])}"
    ).encode("ascii")
    return crc16_ccitt_bytes(canonical)


def _check_bounds(data: dict[str, Any]) -> str | None:
    for field, (low, high) in FIELD_BOUNDS.items():
        val = data[field]
        if val < low or val > high:
            return f"out_of_bounds:{field}={val}"
    return None


def _validate_binary_frame(raw_payload: bytes) -> tuple[bool, dict[str, Any] | None, str | None]:
    if len(raw_payload) != BINARY_STRUCT.size:
        return False, None, f"binary_length_error:got={len(raw_payload)},expected={BINARY_STRUCT.size}"

    magic, seq_id, uptime_ms, temp_c, volt_v, dev_id, rpm, flags, crc_rx = BINARY_STRUCT.unpack(raw_payload)
    if magic != BINARY_MAGIC:
        return False, None, "binary_bad_magic"

    expected_crc = crc16_ccitt_bytes(raw_payload[2:23])
    if crc_rx != expected_crc:
        return False, None, f"binary_crc_mismatch:got={crc_rx},expected={expected_crc}"

    data: dict[str, Any] = {
        "device_id": dev_id,
        "seq_id": seq_id,
        "uptime_ms": uptime_ms,
        "temperature_c": round(temp_c, 2),
        "voltage_v": round(volt_v, 2),
        "rpm": rpm,
        "status_flags": flags,
        "crc16": crc_rx,
        "_encoding": "binary",
        "_frame_bytes": len(raw_payload),
    }
    err = _check_bounds(data)
    if err:
        return False, None, err
    return True, data, None


def validate_payload(raw_payload: bytes) -> tuple[bool, dict[str, Any] | None, str | None]:
    """Decode, parse, and validate a binary or JSON MQTT telemetry payload.

    Returns (is_valid, parsed_dict, error_reason).
    """
    if raw_payload.startswith(BINARY_MAGIC):
        return _validate_binary_frame(raw_payload)

    try:
        text = raw_payload.decode("utf-8")
    except UnicodeDecodeError as exc:
        return False, None, f"utf8_decode_error: {exc}"

    try:
        data = json.loads(text)
    except json.JSONDecodeError as exc:
        return False, None, f"json_decode_error: {exc.msg}"

    if not isinstance(data, dict):
        return False, None, "payload_not_json_object"

    for field, expected_types in REQUIRED_FIELDS.items():
        if field not in data:
            return False, None, f"missing_field:{field}"

        val = data[field]
        if isinstance(val, bool) or not isinstance(val, expected_types):
            return False, None, f"invalid_type:{field}"

    err = _check_bounds(data)
    if err:
        return False, None, err

    expected_crc = compute_crc16_ccitt(data)
    if data["crc16"] != expected_crc:
        return False, None, f"crc_mismatch:got={data['crc16']},expected={expected_crc}"

    data["_encoding"] = "json"
    data["_frame_bytes"] = len(raw_payload)
    return True, data, None
