"""Inherited Global bridge configuration and local publisher endpoint."""
import json
import subprocess
from dataclasses import replace

from src.relay.mqtt_formatter import _build_topic_prefix
from src.relay.mqtt_publisher import _resolve_gateway_id


class BridgeModeError(RuntimeError):
    pass


def run_bridge_helper(action, payload=None):
    if action not in ("status", "apply"):
        raise ValueError("Invalid bridge operation")
    try:
        proc = subprocess.run(
            ["/usr/bin/sudo", "-n", "/usr/bin/python3", "-I",
             "/opt/meshpoint/scripts/mosquitto_bridges.py", action],
            input=json.dumps(payload) if payload is not None else "",
            text=True, capture_output=True, timeout=75, check=False,
        )
        data = json.loads(proc.stdout)
        if not isinstance(data, dict):
            raise ValueError()
    except (OSError, ValueError, subprocess.TimeoutExpired):
        raise BridgeModeError("Mosquitto bridge helper unavailable; check installation and sudoers.") from None
    if proc.returncode or "error" in data:
        raise BridgeModeError(data.get("error", "Mosquitto bridge operation failed."))
    return data


def inherited_global(mqtt, device_name, mode, private_names=()):
    """Build exact publish filters from saved channel policies; never return
    this credential-bearing structure to a browser."""
    prefix = _build_topic_prefix(mqtt.topic_root, mqtt.region)
    gateway = _resolve_gateway_id(mqtt.gateway_id, device_name)
    policies = mqtt.channel_settings
    allowed = {name.lower() for name in mqtt.publish_channels}
    names = dict.fromkeys([*mqtt.publish_channels, *policies])
    topics = []
    for name in names:
        policy = policies.get(name)
        if not (policy.get("uplink_enabled") is True if policy is not None else name.lower() in allowed):
            continue
        if name.lower() == "meshcore":
            topics.append(f"{prefix}/2/c/MeshCore/{gateway}")
        else:
            channel_prefix = (policy or {}).get("topic_prefix", "").strip() or prefix
            topics.append(f"{channel_prefix}/2/e/{name}/{gateway}")
            if mqtt.publish_json and name not in private_names:
                topics.append(f"{channel_prefix}/2/json/{name}/{gateway}")
    if mqtt.map_reporting_enabled:
        topics.append(f"{prefix}/2/map/")
    if mode and mqtt.enabled:
        host = mqtt.broker.strip().lower().rstrip(".")
        if host in {"localhost", "0.0.0.0", "::1"} or host.startswith("127."):
            raise BridgeModeError("Set the actual external broker in the main MQTT settings, not localhost.")
        if mqtt.tls_enabled and mqtt.tls_ca_cert.strip():
            raise BridgeModeError("Bridge mode currently supports the system TLS trust store only.")
    return {
        "name": "Global", "enabled": bool(mode and mqtt.enabled and topics),
        "host": mqtt.broker, "port": mqtt.port, "tls": mqtt.tls_enabled,
        "username": mqtt.username, "password": mqtt.password or "",
        "local_prefix": "", "remote_prefix": "", "topics": list(dict.fromkeys(topics)),
    }


def apply_managed_bridges(mqtt, device_name, mode, custom=None, private_names=()):
    active = bool(mode and mqtt.enabled)
    # When switching off, retain custom settings but do not validate or write
    # credentials from a direct broker that need not work with Mosquitto.
    global_row = inherited_global(mqtt, device_name, active, private_names) if active else {
        "name": "Global", "enabled": False, "host": "", "port": 1883,
        "tls": False, "username": "", "password": "", "local_prefix": "",
        "remote_prefix": "", "topics": [],
    }
    return run_bridge_helper("apply", {"mode": active, "global": global_row, "custom": custom})


def local_publisher_config(mqtt):
    return replace(mqtt, broker="127.0.0.1", port=1883, username="", password="",
                   tls_enabled=False, tls_ca_cert="")
