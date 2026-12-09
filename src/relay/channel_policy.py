"""Shared channel policy readback for dashboard and client transports."""
import base64
import re

from src.relay.channel_resolver import _DEFAULT_PSK, _expand_key


def normalize_topic_prefix(value: str) -> str:
    """Optional exact MQTT prefix; blank inherits the global prefix."""
    if not isinstance(value, str):
        raise ValueError("MQTT topic prefix must be a string")
    value = value.strip()
    if not value:
        return ""
    if len(value) > 160 or not re.fullmatch(r"[A-Za-z0-9_.-]+(?:/[A-Za-z0-9_.-]+)*", value):
        raise ValueError("Invalid MQTT topic prefix")
    if any(part in (".", "..") for part in value.split("/")):
        raise ValueError("Invalid MQTT topic prefix segment")
    if any(part in ("2", "json") for part in value.split("/")):
        raise ValueError("Enter a prefix only, without /2/e or /2/json")
    return value


def channel_mqtt_policy(mqtt, name, index, key_b64):
    policy = mqtt.channel_settings.get(name, {})
    try:
        public = _expand_key(base64.b64decode(key_b64, validate=True)) == _DEFAULT_PSK
    except ValueError:
        public = True
    cap = 15 if public else 32
    default_precision = {"none": 0, "approximate": 15, "exact": 32}.get(
        mqtt.location_precision, 0) if index == 0 else 0
    return {
        "topic_prefix": policy.get("topic_prefix", ""),
        "max_position_precision": cap,
        "uplink_enabled": policy.get("uplink_enabled", name in mqtt.publish_channels),
        "downlink_enabled": policy.get("downlink_enabled", False),
        "position_precision": min(cap, policy.get("position_precision", default_precision)),
    }
