"""Authenticated STATUS exchange; PING wire compatibility is unchanged."""
from src.recovery_protocol import Command, Kind, RecoveryRejected, decode_command, HEADER
from src.recovery_status import decode_status


def accept_status_request(codec, ledger, frame, provider, *, now=None):
    packet = codec.open(frame, now=now)
    if decode_command(packet) != Command.STATUS:
        raise RecoveryRejected("Unsupported command")
    ledger.admit(packet, now=now)
    data = provider()
    decode_status(data)
    return codec.seal(packet.source, Kind.RESPONSE, packet.nonce + bytes([Command.STATUS]) + data, now=now)


def accept_status_response(codec, ledger, request, response, *, now=None):
    _, _, _, destination, _, nonce = HEADER.unpack(request[:HEADER.size])
    packet = codec.open(response, now=now)
    if packet.kind != Kind.RESPONSE or packet.source != destination or not packet.payload.startswith(nonce + bytes([Command.STATUS])):
        raise RecoveryRejected("Uncorrelated STATUS response")
    data = decode_status(packet.payload[13:])
    ledger.admit(packet, now=now)
    return data
