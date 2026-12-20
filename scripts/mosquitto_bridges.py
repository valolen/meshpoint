#!/usr/bin/python3
"""Manage only the AXON outbound bridge fragment. Run as root via fixed sudo argv."""
import fcntl
import grp
import hashlib
import json
import os
from pathlib import Path
import re
import socket
import subprocess
import sys
import tempfile

CONF = Path("/etc/mosquitto/conf.d/90-axon-bridges.conf")
MAIN = Path("/etc/mosquitto/mosquitto.conf")
LOCK = Path("/run/meshpoint-mosquitto-bridges.lock")
MARKER = "# AXON setting: "
MODE_MARKER = "# AXON managed mode: "
TOPIC_MARKER = "# AXON inherited topic: "
MAX_CUSTOM = 8
ROLE = re.compile(r"(?:global|ukraine|custom-[0-9a-f]{12})")
PREFIX = re.compile(r"[A-Za-z0-9_.-]+(?:/[A-Za-z0-9_.-]+)+/2/(?:e|json)/[A-Za-z0-9_.-]+/")
HOST = re.compile(r"[A-Za-z0-9](?:[A-Za-z0-9.-]{0,251}[A-Za-z0-9])?")
TOKEN = re.compile(r"[!-~]{0,512}")
EXACT_TOPIC = re.compile(r"[A-Za-z0-9_.-]+(?:/[A-Za-z0-9_.-]+)*/2/(?:(?:e|json|c)/[A-Za-z0-9_.-]+/![0-9a-fA-F]{8}|map/)")


class BridgeError(Exception):
    pass


def default_row(role):
    return dict(name="Global" if role == "global" else "Custom broker",
                enabled=False, host="mqtt.meshtastic.org" if role == "global" else "",
                port=8883, tls=True, username="", password="",
                local_prefix="msh/EU_868/2/e/LongFast/",
                remote_prefix="msh/EU_868/2/e/LongFast/" if role == "global" else "")


def defaults():
    return {"global": default_row("global")}


def validate(payload, previous):
    if not isinstance(payload, dict) or "global" not in payload:
        raise BridgeError("Global bridge definition is required.")
    if len(payload) > MAX_CUSTOM + 1:
        raise BridgeError(f"At most {MAX_CUSTOM} custom brokers are supported.")
    if any(not isinstance(role, str) or not ROLE.fullmatch(role) for role in payload):
        raise BridgeError("Invalid bridge identifier.")
    result = {}
    # Keep Global first regardless of submission order.
    for role in ("global", *(key for key in payload if key != "global")):
        raw = payload[role]
        fields = set(default_row(role))
        if not isinstance(raw, dict) or (set(raw) != fields and
                not (role == "global" and set(raw) == fields | {"topics"})):
            raise BridgeError("Invalid bridge fields.")
        row = dict(raw)
        if "topics" in row:
            topics = row["topics"]
            if not isinstance(topics, list) or len(topics) > 128 or any(
                not isinstance(topic, str) or len(topic) > 512 or
                not EXACT_TOPIC.fullmatch(topic)
                for topic in topics
            ):
                raise BridgeError("Invalid inherited Global topic.")
            row["topics"] = list(dict.fromkeys(topics))
            if row["enabled"] and not row["topics"]:
                raise BridgeError("Global requires at least one enabled MQTT publication.")
        if not isinstance(row["name"], str):
            raise BridgeError("Invalid broker name.")
        row["name"] = row["name"].strip()
        if not row["name"] or len(row["name"]) > 80 or not row["name"].isprintable():
            raise BridgeError("Broker name must contain 1–80 printable characters.")
        if role == "global":
            row["name"] = "Global"
        for field in ("enabled", "tls"):
            if type(row[field]) is not bool:
                raise BridgeError("Invalid bridge toggle.")
        if type(row["port"]) is not int or not 1 <= row["port"] <= 65535:
            raise BridgeError("Invalid broker port.")
        for field in ("host", "username", "local_prefix", "remote_prefix"):
            if not isinstance(row[field], str) or len(row[field]) > 512:
                raise BridgeError("Invalid bridge field.")
        if row["host"] and not HOST.fullmatch(row["host"]):
            raise BridgeError("Use a broker hostname or IPv4 address (no scheme).")
        if row["password"] is None:
            old = previous.get(role)
            same = old is not None and all(old[k] == row[k] for k in ("host", "port", "username", "tls"))
            row["password"] = old["password"] if same else ""
        for field in ("username", "password"):
            if not isinstance(row[field], str) or not TOKEN.fullmatch(row[field]):
                raise BridgeError("Credentials must be printable ASCII without whitespace.")
        if row["password"] and not row["username"]:
            raise BridgeError("A password requires a username.")
        for field in ("local_prefix", "remote_prefix"):
            if row[field] and not PREFIX.fullmatch(row[field]):
                raise BridgeError("Use a full topic prefix: msh/REGION/2/e/CHANNEL/.")
        if row["enabled"] and (not row["host"] or
                ("topics" not in row and not all(row[k] for k in ("local_prefix", "remote_prefix")))):
            raise BridgeError("Enabled bridges require a host and topic filters.")
        result[role] = row
    return result


def client_id(role):
    identity = Path("/etc/machine-id").read_text().strip() + socket.gethostname()
    return "axon-" + hashlib.sha256(identity.encode()).hexdigest()[:12] + "-" + role


def render(rows, mode=None):
    lines = ["# Managed by Meshpoint AXON; edit through Configuration > MQTT."]
    if mode is not None:
        lines.append(MODE_MARKER + ("true" if mode else "false"))
    for role, row in rows.items():
        for field, value in row.items():
            if field == "topics":
                lines.append(MARKER + json.dumps([role, field, []], separators=(",", ":")))
                lines.extend(TOPIC_MARKER + json.dumps(topic, ensure_ascii=True) for topic in value)
            else:
                lines.append(MARKER + json.dumps([role, field, value], ensure_ascii=True, separators=(",", ":")))
    for role, row in rows.items():
        if mode is False or not row["enabled"]:
            continue
        lines += ["", f"connection axon-{role}",
                  f"address {row['host']}:{row['port']}",
                  f"remote_clientid {client_id(role)}",
                  "bridge_protocol_version mqttv311", "try_private false",
                  "cleansession true", "start_type automatic",
                  "notifications true", "notifications_local_only true",
                  f"notification_topic $SYS/axon/bridge/{role}/state"]
        if "topics" in row:
            lines += [f"topic {topic} out 1" for topic in row["topics"]]
        else:
            lines.append(f"topic + out 0 {row['local_prefix']} {row['remote_prefix']}")
        if row["username"]:
            lines.append(f"remote_username {row['username']}")
        if row["password"]:
            lines.append(f"remote_password {row['password']}")
        if row["tls"]:
            lines += ["bridge_cafile /etc/ssl/certs/ca-certificates.crt", "bridge_insecure false"]
    return ("\n".join(lines) + "\n").encode()


def run(*args, timeout=20):
    return subprocess.run(args, capture_output=True, text=True, timeout=timeout, check=False)


def installed():
    return Path("/usr/sbin/mosquitto").is_file() and MAIN.is_file()


def running():
    return run("/usr/bin/systemctl", "is-active", "--quiet", "mosquitto", timeout=5).returncode == 0


def read():
    if not CONF.exists():
        return defaults()
    if CONF.is_symlink():
        raise BridgeError("Managed fragment must not be a symlink.")
    data = {}
    for line in CONF.read_text().splitlines():
        if line.startswith(MARKER):
            role, field, value = json.loads(line[len(MARKER):])
            if not isinstance(role, str) or not ROLE.fullmatch(role):
                raise BridgeError("Invalid managed bridge fragment.")
            row = data.setdefault(role, {})
            if field in row:
                raise BridgeError("Invalid managed bridge fragment.")
            row[field] = value
        elif line.startswith(TOPIC_MARKER):
            topics = data.get("global", {}).get("topics")
            if not isinstance(topics, list):
                raise BridgeError("Invalid inherited Global topics.")
            topics.append(json.loads(line[len(TOPIC_MARKER):]))
    if "global" not in data:
        raise BridgeError("Existing bridge fragment is not AXON-managed; refusing to overwrite.")
    # Migrate the previous fixed Global/Ukraine format in memory. Preserve
    # legacy IDs, credentials and client IDs. Drop only an untouched default.
    if "name" not in data["global"]:
        data["global"]["name"] = "Global"
    legacy = data.get("ukraine")
    if legacy is not None and "name" not in legacy:
        default = default_row("ukraine")
        default.pop("name")
        if legacy == default:
            del data["ukraine"]
        else:
            legacy["name"] = "Ukraine"
    return validate(data, defaults())


def read_mode():
    if not CONF.exists():
        return None
    for line in CONF.read_text().splitlines():
        if line.startswith(MODE_MARKER):
            return line[len(MODE_MARKER):] == "true"
    return None


def public_status(rows, mode=None):
    present = installed()
    active = present and running()
    visible = {}
    for role, row in rows.items():
        val = {k: v for k, v in row.items() if k != "password"}
        val["password_set"] = bool(row["password"])
        enabled = row["enabled"] and mode is not False
        val["state"] = "disabled" if not enabled else ("unknown" if active else "offline")
        if enabled and active:
            try:
                proc = run("/usr/bin/mosquitto_sub", "-h", "127.0.0.1", "-p", "1883",
                           "-t", f"$SYS/axon/bridge/{role}/state", "-C", "1", "-W", "1", timeout=3)
                if proc.returncode == 0:
                    val["state"] = {"1": "connected", "0": "disconnected"}.get(proc.stdout.strip(), "unknown")
            except (OSError, subprocess.TimeoutExpired):
                pass
        visible[role] = val
    return {"installed": present, "running": active, "bridges": visible, "mode": mode}


def atomic_write(content):
    fd, path = tempfile.mkstemp(prefix=".axon-bridge-", dir=CONF.parent)
    try:
        with os.fdopen(fd, "wb") as out:
            os.fchown(out.fileno(), 0, grp.getgrnam("mosquitto").gr_gid)
            os.fchmod(out.fileno(), 0o640)
            out.write(content)
            out.flush()
            os.fsync(out.fileno())
        os.replace(path, CONF)
    finally:
        Path(path).unlink(missing_ok=True)


def apply(payload):
    if not installed():
        raise BridgeError("Install mosquitto and mosquitto-clients first.")
    if not CONF.parent.is_dir() or not any(
        line.split() == ["include_dir", str(CONF.parent)]
        for line in MAIN.read_text().splitlines()
    ):
        raise BridgeError("Mosquitto must include /etc/mosquitto/conf.d.")
    previous = read()
    mode = None
    if isinstance(payload, dict) and set(payload) == {"mode", "global", "custom"}:
        mode = payload["mode"]
        if type(mode) is not bool:
            raise BridgeError("Invalid bridge mode.")
        custom = payload["custom"]
        if custom is None:
            custom = {role: row for role, row in previous.items() if role != "global"}
        if not isinstance(custom, dict) or "global" in custom:
            raise BridgeError("Invalid custom bridge definitions.")
        payload = {"global": payload["global"], **custom}
    rows = validate(payload, previous)
    old = CONF.read_bytes() if CONF.exists() else None
    was_running = running()
    content = render(rows, mode)
    if old == content and was_running:
        return public_status(rows, mode)
    atomic_write(content)
    try:
        if run("/usr/bin/systemctl", "restart", "mosquitto").returncode or not running():
            raise BridgeError("Mosquitto did not start.")
    except (BridgeError, OSError, subprocess.TimeoutExpired):
        if old is None:
            CONF.unlink(missing_ok=True)
        else:
            atomic_write(old)
        try:
            action = "restart" if was_running else "stop"
            restored = run("/usr/bin/systemctl", action, "mosquitto").returncode == 0
            restored = restored and running() == was_running
        except (OSError, subprocess.TimeoutExpired):
            restored = False
        raise BridgeError("Apply failed; previous fragment restored. " +
                          ("Previous broker state restored." if restored else "Check mosquitto service manually.")) from None
    return public_status(rows, mode)


def main():
    try:
        if len(sys.argv) != 2 or sys.argv[1] not in ("status", "apply"):
            raise BridgeError("Unsupported command.")
        with LOCK.open("a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            if sys.argv[1] == "status":
                result = public_status(read(), read_mode())
            else:
                raw = sys.stdin.read(32769)
                if len(raw) > 32768:
                    raise BridgeError("Request too large.")
                result = apply(json.loads(raw))
        print(json.dumps(result))
        return 0
    except BridgeError as exc:
        print(json.dumps({"error": str(exc)}))
    except Exception:
        # Do not echo credential-bearing input, config or subprocess output.
        print(json.dumps({"error": "Mosquitto bridge operation failed; check local service and configuration."}))
    return 1


if __name__ == "__main__":
    sys.exit(main())


