import base64
import pytest

from src.identity.keypair import MeshpointKeypair
from src.recovery_settings import RecoverySettings
from src.recovery_protocol import Command, Kind, RecoveryCodec, RecoveryRejected
from src.recovery_replay import RecoveryReplayLedger
from src.recovery_ping import accept_request, accept_pong

NOW = 1800000000


def settings(*peers):
    return RecoverySettings(administrators=[
        {"node_id": f"!{n:08x}", "public_key": base64.b64encode(k.public_key).decode()}
        for n, k in peers
    ])


@pytest.fixture
def pair(tmp_path):
    a, b = MeshpointKeypair.generate(), MeshpointKeypair.generate()
    return (RecoveryCodec(1, a, settings((2, b))),
            RecoveryCodec(2, b, settings((1, a))),
            RecoveryReplayLedger(tmp_path / "a.db"),
            RecoveryReplayLedger(tmp_path / "b.db"))


def test_ping_and_persistent_replay(pair):
    a, b, la, lb = pair
    req = a.request(2, Command.PING, now=NOW)
    pong = accept_request(b, lb, req, now=NOW)
    accept_pong(a, la, req, pong, now=NOW)
    with pytest.raises(RecoveryRejected):
        accept_request(b, RecoveryReplayLedger(lb.path), req, now=NOW)
    with pytest.raises(RecoveryRejected):
        accept_pong(a, RecoveryReplayLedger(la.path), req, pong, now=NOW)


def test_tampering_and_wrong_destination(pair):
    a, b, _, lb = pair
    req = a.request(2, Command.PING, now=NOW)
    for index in (0, 4, 8, 12, 20, 32, len(req)-1):
        changed = bytearray(req)
        changed[index] ^= 1
        with pytest.raises(RecoveryRejected):
            accept_request(b, lb, bytes(changed), now=NOW)
    with pytest.raises(RecoveryRejected):
        a.open(req, now=NOW)
    accept_request(b, lb, req, now=NOW)


def test_crossed_trusted_id_and_key(tmp_path):
    a, b, c = [MeshpointKeypair.generate() for _ in range(3)]
    receiver = RecoveryCodec(2, b, settings((1, a), (3, c)))
    impostor = RecoveryCodec(1, c, settings((2, b)))
    with pytest.raises(RecoveryRejected):
        accept_request(receiver, RecoveryReplayLedger(tmp_path / "b.db"),
                       impostor.request(2, Command.PING, now=NOW), now=NOW)


def test_expiry_rollback_capacity_and_unsupported(pair, tmp_path):
    a, b, _, _ = pair
    ledger = RecoveryReplayLedger(tmp_path / "limited.db", capacity=1)
    req = a.request(2, Command.PING, now=NOW)
    with pytest.raises(RecoveryRejected):
        accept_request(b, ledger, req, now=NOW+121)
    with pytest.raises(RecoveryRejected):
        accept_request(b, ledger, a.request(2, Command.STATUS, now=NOW), now=NOW)
    accept_request(b, ledger, req, now=NOW)
    with pytest.raises(RecoveryRejected):
        accept_request(b, ledger, a.request(2, Command.PING, now=NOW-1), now=NOW-1)
    with pytest.raises(RecoveryRejected):
        accept_request(b, ledger, a.request(2, Command.PING, now=NOW+1), now=NOW+1)
    accept_request(b, ledger, a.request(2, Command.PING, now=NOW+121), now=NOW+121)


def test_response_correlation(pair):
    a, b, la, lb = pair
    req = a.request(2, Command.PING, now=NOW)
    pong = accept_request(b, lb, req, now=NOW)
    with pytest.raises(RecoveryRejected):
        accept_pong(a, la, a.request(2, Command.PING, now=NOW), pong, now=NOW)
    accept_pong(a, la, req, pong, now=NOW)
