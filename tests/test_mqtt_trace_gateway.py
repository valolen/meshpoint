import struct
import pytest
from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
from meshtastic.protobuf.mesh_pb2 import Data, RouteDiscovery
from src.relay.mqtt_trace_gateway import transform_trace

KEY = b"test-private-key"
SRC, DST, GATE, PID = 0x12345678, 0x87654321, 0x11223344, 99


def crypt(raw):
    cipher = Cipher(algorithms.AES(KEY), modes.CTR(struct.pack("<QI", PID, SRC) + bytes(4))).encryptor()
    return cipher.update(raw) + cipher.finalize()


def test_downlink_request():
    d = Data(portnum=70, want_response=True, bitfield=1)
    out = Data.FromString(crypt(transform_trace(crypt(d.SerializeToString()),
        KEY, SRC, DST, PID, GATE, 4, 4, None)))
    r = RouteDiscovery.FromString(out.payload)
    assert list(r.route) == [GATE]
    assert list(r.snr_towards) == [-128]
    assert out.want_response and out.bitfield == 1 and not out.request_id


def test_uplink_reply():
    r = RouteDiscovery(route=[GATE], snr_towards=[-128, -8])
    d = Data(portnum=70, payload=r.SerializeToString(), request_id=1234, bitfield=1)
    out = Data.FromString(crypt(transform_trace(crypt(d.SerializeToString()),
        KEY, SRC, DST, PID, GATE, 2, 2, -11.0)))
    r = RouteDiscovery.FromString(out.payload)
    assert list(r.route) == [GATE]
    assert list(r.snr_towards) == [-128, -8]
    assert list(r.route_back) == [GATE]
    assert list(r.snr_back) == [-44]
    assert out.request_id == 1234 and out.bitfield == 1


def test_unknown_hop_and_repeated_gateway():
    d = Data(portnum=70)
    result = transform_trace(crypt(d.SerializeToString()), KEY, SRC, DST, PID, GATE, 4, 3, 1.5)
    r = RouteDiscovery.FromString(Data.FromString(crypt(result)).payload)
    assert list(r.route) == [0xffffffff, GATE]
    assert list(r.snr_towards) == [-128, 6]
    with pytest.raises(ValueError):
        transform_trace(result, KEY, SRC, DST, PID, GATE, 4, 2, None)


def test_no_mutation_for_non_trace_or_endpoint():
    with pytest.raises(ValueError):
        transform_trace(crypt(Data(portnum=1).SerializeToString()), KEY, SRC, DST, PID, GATE, 4, 4, None)
    with pytest.raises(ValueError):
        transform_trace(crypt(Data(portnum=70).SerializeToString()), KEY, SRC, DST, PID, DST, 4, 4, None)
