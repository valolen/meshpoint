"""Shared channel policy readback for dashboard and client transports."""
import base64

from src.relay.channel_resolver import _DEFAULT_PSK, _expand_key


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
        "max_position_precision": cap,
        "uplink_enabled": policy.get("uplink_enabled", name in mqtt.publish_channels),
        "downlink_enabled": policy.get("downlink_enabled", False),
        "position_precision": min(cap, policy.get("position_precision", default_precision)),
    }
