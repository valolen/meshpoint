"""Transport-neutral AXON Recovery v1 codec. No RF, MQTT or command execution.

Static Meshtastic X25519 identities are reused, with domain-separated
directional AEAD keys. The manually configured peer mapping is the only
trust source. Both endpoints must explicitly trust each other.
"""
from __future__ import annotations

import base64
import os
import struct
import time
from dataclasses import dataclass
from enum import IntEnum

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric.x25519 import X25519PrivateKey, X25519PublicKey
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

from src.identity.keypair import MeshpointKeypair
from src.recovery_settings import RecoverySettings

MAGIC = b"AXR1"
HEADER = struct.Struct("!4sBIIQ12s")
DOMAIN = b"AXON-MESHPOINT-RECOVERY-v1"
MAX_AGE = 120
MAX_FUTURE = 15
MAX_PAYLOAD = 128
TAG_SIZE = 16


class RecoveryRejected(ValueError):
    """Unauthenticated, malformed, expired or replayed packet; drop silently."""


class Kind(IntEnum):
    REQUEST = 1
    RESPONSE = 2


class Command(IntEnum):
    PING = 1
    STATUS = 2
    UPTIME = 3


@dataclass(frozen=True)
class RecoveryPacket:
    kind: Kind
    source: int
    destination: int
    timestamp: int
    nonce: bytes
    payload: bytes


class RecoveryCodec:
    def __init__(self, node_id: int, keypair: MeshpointKeypair, settings: RecoverySettings):
        if not 0 < node_id < 0xffffffff:
            raise ValueError("Invalid local node ID")
        derived = MeshpointKeypair.from_private_bytes(keypair.private_key)
        if derived.public_key != keypair.public_key:
            raise ValueError("Local keypair mismatch")
        self.node_id = node_id
        self._private = X25519PrivateKey.from_private_bytes(keypair.private_key)
        self._public = keypair.public_key
        self._peers = {
            int(a.node_id[1:], 16): base64.b64decode(a.public_key)
            for a in settings.administrators
        }
        if node_id in self._peers or self._public in self._peers.values():
            raise ValueError("Local identity cannot be a recovery peer")

    def _key(self, source: int, destination: int, kind: Kind) -> bytes:
        peer = destination if source == self.node_id else source
        if peer not in self._peers:
            raise RecoveryRejected("Unknown peer")
        peer_key = self._peers[peer]
        src_key, dst_key = (
            (self._public, peer_key) if source == self.node_id else (peer_key, self._public)
        )
        shared = self._private.exchange(X25519PublicKey.from_public_bytes(peer_key))
        info = DOMAIN + b"/aead/" + struct.pack("!BII", kind, source, destination) + src_key + dst_key
        return HKDF(algorithm=hashes.SHA256(), length=32, salt=DOMAIN, info=info).derive(shared)

    def seal(self, destination: int, kind: Kind, payload: bytes, *, now: int | None = None) -> bytes:
        if not isinstance(kind, Kind) or not 1 <= len(payload) <= MAX_PAYLOAD:
            raise ValueError("Invalid recovery payload")
        stamp = int(time.time()) if now is None else now
        nonce = os.urandom(12)
        header = HEADER.pack(MAGIC, kind, self.node_id, destination, stamp, nonce)
        return header + AESGCM(self._key(self.node_id, destination, kind)).encrypt(nonce, payload, header)

    def open(self, frame: bytes, *, now: int | None = None) -> RecoveryPacket:
        """Authenticate only. Caller MUST use replay ledger before dispatch."""
        if not HEADER.size + TAG_SIZE + 1 <= len(frame) <= HEADER.size + TAG_SIZE + MAX_PAYLOAD:
            raise RecoveryRejected("Invalid frame length")
        header = frame[:HEADER.size]
        magic, raw_kind, source, destination, stamp, nonce = HEADER.unpack(header)
        current = int(time.time()) if now is None else now
        if magic != MAGIC or destination != self.node_id or source == self.node_id:
            raise RecoveryRejected("Invalid frame address")
        if not current - MAX_AGE <= stamp <= current + MAX_FUTURE:
            raise RecoveryRejected("Invalid frame timestamp")
        try:
            kind = Kind(raw_kind)
            payload = AESGCM(self._key(source, destination, kind)).decrypt(nonce, frame[HEADER.size:], header)
        except (ValueError, InvalidTag) as exc:
            raise RecoveryRejected("Authentication failed") from exc
        return RecoveryPacket(kind, source, destination, stamp, nonce, payload)

    def request(self, destination: int, command: Command, *, now: int | None = None) -> bytes:
        if not isinstance(command, Command):
            raise ValueError("Unknown command")
        return self.seal(destination, Kind.REQUEST, bytes([command]), now=now)


def decode_command(packet: RecoveryPacket) -> Command:
    if packet.kind != Kind.REQUEST or len(packet.payload) != 1:
        raise RecoveryRejected("Invalid command")
    try:
        return Command(packet.payload[0])
    except ValueError as exc:
        raise RecoveryRejected("Unsupported command") from exc
