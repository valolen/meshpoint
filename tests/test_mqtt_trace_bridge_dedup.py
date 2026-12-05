"""Cross-transport dedup for foreign directed private traceroutes."""
import asyncio
import base64
import struct
import time
from dataclasses import replace
from unittest.mock import AsyncMock, MagicMock

from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
from meshtastic.protobuf.mesh_pb2 import Data, RouteDiscovery
from meshtastic.protobuf.mqtt_pb2 import ServiceEnvelope

from src.config import MqttConfig
from src.models.packet import Packet, PacketType, Protocol
from src.relay.channel_resolver import _xor_hash
from src.relay.mqtt_publisher import MqttPublisher

KEY = b"test-private-key"
NAME = "TestPrivate"
LOCAL, SOURCE, OTHER, PID = 0x11223344, 0x12345678, 0x87654321, 99


def publisher():
    key_b64 = base64.b64encode(KEY).decode()
    cfg = MqttConfig(enabled=True, gateway_id=f"{LOCAL:08x}",
                     channel_settings={NAME: {
                         "uplink_enabled": True, "downlink_enabled": True}})
    pub = MqttPublisher(cfg, "test", {NAME: key_b64}, node_id=LOCAL)
    pub._trace_gateway_enabled = True
    pub._connected = True
    pub._client = MagicMock()
    pub._client.publish.return_value.rc = 0
    pub._client.subscribe.return_value = (0, 1)
    pub._downlink_tx = MagicMock()
    pub._downlink_tx.send_mqtt_downlink = AsyncMock(return_value=MagicMock(success=True))
    pub._downlink_local = AsyncMock()
    pub._downlink_primary = ("LongFast", "AQ==")
    return pub


def packet(source=SOURCE, destination=LOCAL, pid=PID, payload=None):
    if payload is None:
        payload = RouteDiscovery(route=[0x11221122], snr_towards=[4]).SerializeToString()
    data = Data(portnum=70, payload=payload, bitfield=1, request_id=123)
    encryptor = Cipher(algorithms.AES(KEY),
                       modes.CTR(struct.pack("<QI", pid, source) + bytes(4))).encryptor()
    body = encryptor.update(data.SerializeToString()) + encryptor.finalize()
    ch = _xor_hash(NAME, KEY)
    raw = struct.pack("<IIIBBBB", destination, source, pid, 2 | (3 << 5), ch, 0, 0) + body
    return Packet(packet_id=f"{pid:08x}", source_id=f"{source:08x}",
                  destination_id=f"{destination:08x}", protocol=Protocol.MESHTASTIC,
                  packet_type=PacketType.TRACEROUTE, hop_limit=2, hop_start=3,
                  channel_hash=ch, decrypted=True,
                  decoded_payload={"request_id": 123, "ok_to_mqtt": True},
                  raw_app_payload=payload, raw_radio_packet=raw,
                  capture_source="concentrator", remote_channel_name=NAME)


def deliver(pub, p, *, bad_hash=False):
    gateway = "!aabbccdd"
    env = ServiceEnvelope(channel_id=NAME, gateway_id=gateway)
    setattr(env.packet, "from", int(p.source_id, 16))
    env.packet.to = int(p.destination_id, 16)
    env.packet.id = int(p.packet_id, 16)
    env.packet.channel = p.channel_hash ^ int(bad_hash)
    env.packet.hop_start = p.hop_start
    env.packet.hop_limit = p.hop_limit
    env.packet.encrypted = p.raw_radio_packet[16:]
    pub._accept_downlink(f"{pub._topic_prefix}/2/e/{NAME}/{gateway}", env.SerializeToString())


def test_mqtt_first_blocks_rf_uplink_before_local_delivery_finishes():
    async def run():
        pub = publisher()
        p = packet()
        deliver(pub, p)
        # A real RF copy may arrive before the scheduled local task runs.
        assert pub.publish(p) is False
        pub._client.publish.assert_not_called()
        await asyncio.sleep(0)
        pub._downlink_local.assert_awaited_once()
        pub._downlink_tx.send_mqtt_downlink.assert_not_awaited()
        assert pub._downlink_pending == 0
        # A changed relay header does not make this a new logical packet.
        assert pub.publish(replace(p, hop_limit=1, relay_node=0xca)) is False
    asyncio.run(run())


def test_rf_first_blocks_mqtt_echo_and_second_uplink():
    async def run():
        for dest in (LOCAL, OTHER):
            pub = publisher()
            p = packet(destination=dest)
            assert pub.publish(p) is True
            assert pub.publish(replace(p, hop_limit=1)) is False
            deliver(pub, p)
            await asyncio.sleep(0)
            pub._downlink_local.assert_not_awaited()
            pub._downlink_tx.send_mqtt_downlink.assert_not_awaited()
            pub._client.publish.assert_called_once()
    asyncio.run(run())


def test_mqtt_transit_first_transmits_once_and_never_reuploads():
    async def run():
        pub = publisher()
        p = packet(destination=OTHER)
        deliver(pub, p)
        deliver(pub, p)
        assert pub.publish(p) is False
        await asyncio.sleep(0)
        pub._downlink_tx.send_mqtt_downlink.assert_awaited_once()
        pub._downlink_local.assert_not_awaited()
        pub._client.publish.assert_not_called()
        assert pub._downlink_pending == 0
    asyncio.run(run())


def test_same_packet_id_from_different_source_is_not_duplicate():
    pub = publisher()
    assert pub.publish(packet()) is True
    assert pub.publish(packet(source=OTHER)) is True
    assert pub._client.publish.call_count == 2


def test_invalid_downlink_does_not_poison_rf_uplink():
    pub = publisher()
    p = packet()
    deliver(pub, p, bad_hash=True)
    assert not pub._trace_bridge_seen
    assert pub.publish(p) is True


def test_failed_rf_publish_does_not_poison_mqtt_or_retry():
    async def run():
        pub = publisher()
        p = packet()
        pub._client.publish.return_value.rc = 1
        assert pub.publish(p) is False
        assert not pub._trace_bridge_seen
        deliver(pub, p)
        await asyncio.sleep(0)
        pub._downlink_local.assert_awaited_once()
        pub._client.publish.return_value.rc = 0
        assert pub.publish(p) is False
        retry = packet(pid=PID + 1)
        pub._client.publish.return_value.rc = 1
        assert pub.publish(retry) is False
        pub._client.publish.return_value.rc = 0
        assert pub.publish(retry) is True
    asyncio.run(run())


def test_trace_bridge_cache_expires_and_is_bounded():
    pub = publisher()
    p = packet()
    assert pub.publish(p) is True
    identity = (NAME, SOURCE, PID, LOCAL)
    pub._trace_bridge_seen[identity] = time.monotonic() - pub._TRACE_BRIDGE_TTL - 1
    assert pub.publish(p) is True
    pub._TRACE_BRIDGE_MAX = 2
    assert pub.publish(packet(pid=PID + 1)) is True
    assert pub.publish(packet(pid=PID + 2)) is True
    assert len(pub._trace_bridge_seen) == 2
    assert identity not in pub._trace_bridge_seen
