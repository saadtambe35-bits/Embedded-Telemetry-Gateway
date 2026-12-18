"""Schema and physical-bounds validator for incoming embedded telemetry."""

from __future__ import annotations

import json
from typing import Any

REQUIRED_FIELDS: dict[str, tuple[type, ...]] = {
    "device_id": (int,),
    "seq_id": (int,),
    "uptime_ms": (int,),
    "temperature_c": (int, float),
    "voltage_v": (int, float),
    "rpm": (int,),
    "status_flags": (int,),
}

FIELD_BOUNDS: dict[str, tuple[float, float]] = {
    "device_id": (1, 65535),
    "seq_id": (1, 4294967295),
    "uptime_ms": (0, 4294967295),
    "temperature_c": (-40.0, 150.0),
    "voltage_v": (0.0, 60.0),
    "rpm": (0, 20000),
    "status_flags": (0, 255),
}


def validate_payload(raw_payload: bytes) -> tuple[bool, dict[str, Any] | None, str | None]:
    """Decode, parse, and validate a raw MQTT telemetry payload.

    Returns (is_valid, parsed_dict, error_reason).
    """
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
        # In Python, bool is a subclass of int; reject booleans explicitly.
        if isinstance(val, bool) or not isinstance(val, expected_types):
            return False, None, f"invalid_type:{field}"

        low, high = FIELD_BOUNDS[field]
        if val < low or val > high:
            return False, None, f"out_of_bounds:{field}={val}"

    return True, data, None
