"""Offline PING/PONG proof of concept; not wired to live transports."""
from src.recovery_protocol import Command, Kind, RecoveryCodec, RecoveryRejected, decode_command
from src.recovery_replay import RecoveryReplayLedger


def accept_request(codec: RecoveryCodec, ledger: RecoveryReplayLedger, frame: bytes, *, now=None) -> bytes:
    packet = codec.open(frame, now=now)
    command = decode_command(packet)
    if command != Command.PING:
        raise RecoveryRejected("Command not enabled")
    ledger.admit(packet, now=now)
    # Response binds the original request nonce inside the authenticated payload.
    return codec.seal(packet.source, Kind.RESPONSE, packet.nonce + bytes([Command.PING]) + b"PONG", now=now)


def accept_pong(codec: RecoveryCodec, ledger: RecoveryReplayLedger, request: bytes, response: bytes, *, now=None) -> None:
    from src.recovery_protocol import HEADER, MAGIC
    magic, kind, source, destination, _, nonce = HEADER.unpack(request[:HEADER.size])
    packet = codec.open(response, now=now)
    if (magic != MAGIC or kind != Kind.REQUEST or source != codec.node_id
            or packet.kind != Kind.RESPONSE or packet.source != destination
            or packet.payload != nonce + bytes([Command.PING]) + b"PONG"):
        raise RecoveryRejected("Uncorrelated response")
    ledger.admit(packet, now=now)
