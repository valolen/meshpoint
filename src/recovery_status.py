"""Bounded, read-only Linux telemetry for authenticated Recovery STATUS."""
from __future__ import annotations

import ipaddress
import os
from pathlib import Path
import shutil
import socket
import struct
import time

# Version, host/process uptime, CPU tenths %, temperature tenths C,
# RAM and disk total/used MiB, radio/MQTT state, IPv4, interface.
WIRE = struct.Struct("!BIIHhIIIIBB4s16s")
UNKNOWN = 0xffffffff


def number(fn, maximum=UNKNOWN-1, fallback=UNKNOWN):
    try:
        value = int(fn())
        return value if 0 <= value <= maximum else fallback
    except (OSError, ValueError, IndexError, KeyError, OverflowError):
        return fallback


def _cpu():
    # Lifetime-average CPU utilization since boot, not an instantaneous sample.
    fields = list(map(int, Path("/proc/stat").read_text().splitlines()[0].split()[1:9]))
    return round(1000 * (sum(fields)-fields[3]-fields[4])/sum(fields))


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


def collect_status(database_path, process_started, radio_started, mqtt_connected):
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
    return WIRE.pack(1, uptime, process, cpu, temp, ram_total, ram_used,
                     disk_total, disk_used, int(bool(radio_started)),
                     2 if mqtt_connected is None else int(bool(mqtt_connected)), address, interface)


def decode_status(payload):
    if len(payload) != WIRE.size:
        raise ValueError("Invalid STATUS length")
    version, up, proc, cpu, temp, rt, ru, dt, du, radio, mqtt, ip, iface = WIRE.unpack(payload)
    if version != 1 or radio not in (0,1) or mqtt not in (0,1,2) or (cpu > 1000 and cpu != 65535):
        raise ValueError("Invalid STATUS values")
    def optional(n):
        return None if n == UNKNOWN else n
    return {"uptime_seconds": optional(up), "meshpoint_uptime_seconds": optional(proc),
            "cpu_average_percent": None if cpu == 65535 else cpu/10,
            "cpu_temperature_c": None if temp == -32768 else temp/10,
            "ram_total_mib": optional(rt), "ram_used_mib": optional(ru),
            "disk_total_mib": optional(dt), "disk_used_mib": optional(du),
            "meshpoint": "running", "radio": "started" if radio else "stopped",
            "mqtt": ("disconnected", "connected", "unavailable")[mqtt],
            "ipv4": str(ipaddress.IPv4Address(ip)) if any(ip) else None,
            "interface": iface.rstrip(b"\0").decode("utf-8", errors="replace") or None,
            "internet": "not tested"}
