"""Bounded, read-only Linux telemetry for authenticated Recovery STATUS."""
from __future__ import annotations

import ipaddress
import os
from pathlib import Path
import shutil
import socket
import struct
import sqlite3
from datetime import datetime, timedelta, timezone
import time

# Version, host/process uptime, CPU tenths %, temperature tenths C,
# RAM and disk total/used MiB, radio/MQTT state, IPv4, interface.
WIRE = struct.Struct("!BIIHhIIIIBB4s16s")
UNKNOWN = 0xffffffff
EXTRA = struct.Struct("!HBB4s6sIhh")
COUNTS = struct.Struct("!HHH")
COUNT_UNKNOWN = 65535


def number(fn, maximum=UNKNOWN-1, fallback=UNKNOWN):
    try:
        value = int(fn())
        return value if 0 <= value <= maximum else fallback
    except (OSError, ValueError, IndexError, KeyError, OverflowError, TypeError):
        return fallback


def _cpu():
    def read():
        fields = list(map(int, Path("/proc/stat").read_text().splitlines()[0].split()[1:9]))
        return sum(fields), fields[3]+fields[4]
    a, idle_a = read()
    time.sleep(0.1)
    b, idle_b = read()
    return round(1000*(b-a-idle_b+idle_a)/(b-a)) if b > a else 65535


def _gateway(interface):
    try:
        for line in Path("/proc/net/route").read_text().splitlines()[1:]:
            cols = line.split()
            if cols[0].encode() == interface and cols[1] == "00000000" and int(cols[3],16)&2:
                return struct.pack("<I",int(cols[2],16))
    except (OSError, ValueError, IndexError):
        pass
    return bytes(4)


def _mac(interface):
    if not interface:
        return bytes(6)
    try:
        raw = bytes.fromhex((Path("/sys/class/net")/interface.decode()/"address").read_text().strip().replace(":",""))
        return raw if len(raw)==6 else bytes(6)
    except (OSError, ValueError):
        return bytes(6)


def _internet():
    # Fixed endpoint, bounded probe. No user-controlled destination, DNS or HTTP.
    try:
        with socket.create_connection(("1.1.1.1",443),timeout=1.5):
            return 1
    except OSError:
        return 0


def _metric(value, scale=10):
    try:
        n = round(float(value)*scale)
        return n if -32767 <= n <= 32767 else -32768
    except (TypeError, ValueError, OverflowError):
        return -32768


def _mesh_counts(database_path):
    """Read only; bound SQL execution and exclude MQTT from direct observations."""
    cutoff = (datetime.now(timezone.utc)-timedelta(hours=24)).isoformat()
    deadline = time.monotonic()+0.5
    try:
        with sqlite3.connect(Path(database_path).resolve().as_uri()+"?mode=ro", uri=True, timeout=0.25) as db:
            db.set_progress_handler(lambda: int(time.monotonic()>deadline), 1000)
            total, active = db.execute(
                "SELECT COUNT(*), COUNT(CASE WHEN last_heard >= ? THEN 1 END) FROM nodes WHERE protocol='meshtastic'", (cutoff,)).fetchone()
            direct = db.execute(
                "SELECT COUNT(DISTINCT source_id) FROM packets WHERE timestamp >= ? AND protocol='meshtastic' AND via_mqtt=0 AND rssi IS NOT NULL AND hop_start>0 AND hop_start=hop_limit", (cutoff,)).fetchone()[0]
            return tuple(number(lambda: n, COUNT_UNKNOWN-1, COUNT_UNKNOWN) for n in (total,active,direct))
    except (sqlite3.Error, OSError, ValueError):
        return (COUNT_UNKNOWN,)*3


def _temperature():
    for path in sorted(Path("/sys/class/thermal").glob("thermal_zone*")):
        try:
            kind = (path/"type").read_text().strip().lower()
            if "cpu" in kind or "soc" in kind:
                value = round(int((path/"temp").read_text())/100)
                if -500 <= value <= 1500:
                    return value
        except (OSError, ValueError):
            continue
    return -32768


def _network():
    # UDP connect chooses the kernel route/source address without sending data.
    # This proves neither Internet reachability nor DNS.
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
            sock.connect(("1.1.1.1", 53))
            addr = socket.inet_aton(sock.getsockname()[0])
        import fcntl
        for _, name in socket.if_nameindex():
            try:
                with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
                    result = fcntl.ioctl(sock.fileno(), 0x8915, struct.pack("256s", name.encode()[:15]))
                if result[20:24] == addr:
                    return addr, name.encode()[:15]
            except OSError:
                continue
        return addr, b""
    except OSError:
        return bytes(4), b""


def collect_status(database_path, process_started, radio_started, mqtt_connected, *, upstream_connected=None, duty_remaining=None, rssi=None, snr=None, extended=False, counts=False):
    uptime = number(lambda: float(Path("/proc/uptime").read_text().split()[0]))
    process = number(lambda: time.monotonic()-process_started)
    cpu = number(_cpu, 1000, 65535)
    temp = _temperature()
    try:
        mem = {line.split(":")[0]: int(line.split()[1]) for line in Path("/proc/meminfo").read_text().splitlines() if len(line.split()) >= 2}
        ram_total = number(lambda: mem["MemTotal"]//1024)
        ram_used = number(lambda: (mem["MemTotal"]-mem["MemAvailable"])//1024)
    except (OSError, ValueError):
        ram_total = ram_used = UNKNOWN
    try:
        disk = shutil.disk_usage(Path(database_path).resolve().parent)
        disk_total, disk_used = number(lambda: disk.total//1048576), number(lambda: disk.used//1048576)
    except OSError:
        disk_total = disk_used = UNKNOWN
    address, interface = _network()
    # Keep old callers/tests wire-compatible; live runtime explicitly requests v2.
    data = WIRE.pack((3 if counts else 2) if extended else 1, uptime, process, cpu if extended else 65535, temp, ram_total, ram_used,
                     disk_total, disk_used, int(bool(radio_started)),
                     2 if mqtt_connected is None else int(bool(mqtt_connected)), address, interface)
    if not extended:
        return data
    data += EXTRA.pack(cpu, _internet(),
                             2 if upstream_connected is None else int(bool(upstream_connected)),
                             _gateway(interface), _mac(interface),
                             number(lambda: duty_remaining, maximum=36000),
                             _metric(rssi), _metric(snr, 100 if counts else 10))
    return data + COUNTS.pack(*_mesh_counts(database_path)) if counts else data


def decode_status(payload):
    if len(payload) not in (WIRE.size, WIRE.size+EXTRA.size, WIRE.size+EXTRA.size+COUNTS.size):
        raise ValueError("Invalid STATUS length")
    version, up, proc, cpu, temp, rt, ru, dt, du, radio, mqtt, ip, iface = WIRE.unpack(payload[:WIRE.size])
    if version != {WIRE.size:1, WIRE.size+EXTRA.size:2, WIRE.size+EXTRA.size+COUNTS.size:3}[len(payload)] or radio not in (0,1) or mqtt not in (0,1,2) or (cpu > 1000 and cpu != 65535):
        raise ValueError("Invalid STATUS values")
    def optional(n):
        return None if n == UNKNOWN else n
    result = {"uptime_seconds": optional(up), "meshpoint_uptime_seconds": optional(proc),
            "cpu_average_percent": None if cpu == 65535 else cpu/10,
            "cpu_temperature_c": None if temp == -32768 else temp/10,
            "ram_total_mib": optional(rt), "ram_used_mib": optional(ru),
            "disk_total_mib": optional(dt), "disk_used_mib": optional(du),
            "meshpoint": "running", "radio": "started" if radio else "stopped",
            "mqtt": ("disconnected", "connected", "unavailable")[mqtt],
            "ipv4": str(ipaddress.IPv4Address(ip)) if any(ip) else None,
            "interface": iface.rstrip(b"\0").decode("utf-8", errors="replace") or None,
            "internet": "not tested"}
    if version >= 2:
        current, internet, upstream, gateway, mac, duty, rssi, snr = EXTRA.unpack(payload[WIRE.size:WIRE.size+EXTRA.size])
        if (internet not in (0,1) or upstream not in (0,1,2)
                or (current>1000 and current!=65535) or (duty>36000 and duty!=UNKNOWN)):
            raise ValueError("Invalid extended STATUS")
        result.update(cpu_percent=None if current==65535 else current/10,
                      cpu_average_percent=None,
                      internet="TCP reachable" if internet else "TCP probe failed",
                      meshradar=("disconnected","connected","unavailable")[upstream],
                      gateway=str(ipaddress.IPv4Address(gateway)) if any(gateway) else None,
                      mac=mac.hex(":") if any(mac) else None,
                      recovery_remaining_ms=optional(duty),
                      request_rssi=None if rssi==-32768 else rssi/10,
                      request_snr=None if snr==-32768 else snr/(100 if version==3 else 10))
    if version == 3:
        total, active, direct = COUNTS.unpack(payload[-COUNTS.size:])
        result.update({k:None if n==COUNT_UNKNOWN else n for k,n in zip(('total_nodes','active_nodes_24h','direct_nodes_24h'),(total,active,direct))})
    return result
