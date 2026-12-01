"""Opt-in firmware-compatible traceroute mutation at MQTT boundaries.

Only for validated, directed, non-default PSK traceroutes. Meshtastic
re-encrypts modified route metadata with the original packet nonce; this
inherits the protocol's AES-CTR nonce-reuse limitation. Never generalize
this transformation to application payloads.
"""
import math
import struct

from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
from meshtastic.protobuf.mesh_pb2 import Data, RouteDiscovery

UNKNOWN_NODE = 0xffffffff
UNKNOWN_SNR = -128
MAX_ROUTE = 7


def transform_trace(ciphertext: bytes, key: bytes, source: int, dest: int,
                    packet_id: int, local: int, hop_start: int, hop_limit: int,
                    snr: float | None) -> bytes:
    """Append one transit node, preserving all other Data fields."""
    if not (0 < source < UNKNOWN_NODE and 0 < dest < UNKNOWN_NODE
            and 0 < local < UNKNOWN_NODE and local not in (source, dest)
            and 0 < packet_id <= UNKNOWN_NODE and 0 <= hop_limit <= hop_start <= 7):
        raise ValueError("Invalid trace transit")
    nonce = struct.pack("<QI", packet_id, source) + bytes(4)
    cipher = Cipher(algorithms.AES(key), modes.CTR(nonce))
    dec = cipher.decryptor()
    data = Data.FromString(dec.update(ciphertext) + dec.finalize())
    if data.portnum != 70:
        raise ValueError("Not a traceroute")
    route = RouteDiscovery.FromString(data.payload)
    if data.request_id:
        nodes, signals = route.route_back, route.snr_back
    else:
        nodes, signals = route.route, route.snr_towards
    if local in nodes:
        raise ValueError("Trace already contains this gateway")
    if len(nodes) > MAX_ROUTE or len(signals) > len(nodes):
        raise ValueError("Invalid transit route length")
    while len(nodes) < hop_start - hop_limit:
        nodes.append(UNKNOWN_NODE)
    while len(signals) < len(nodes):
        signals.append(UNKNOWN_SNR)
    if len(nodes) >= MAX_ROUTE:
        raise ValueError("Trace route full")
    nodes.append(local)
    signals.append(UNKNOWN_SNR if snr is None or not math.isfinite(snr)
                   else max(-127, min(127, int(snr * 4))))
    data.payload = route.SerializeToString()
    enc = cipher.encryptor()
    result = enc.update(data.SerializeToString()) + enc.finalize()
    if len(result) > 239:
        raise ValueError("Trace exceeds radio payload limit")
    return result
