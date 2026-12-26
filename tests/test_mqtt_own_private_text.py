"""Own private broadcast text must not depend on hearing its RF echo."""
import asyncio
import base64
import struct
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
from meshtastic.protobuf.mesh_pb2 import Data
from meshtastic.protobuf.mqtt_pb2 import ServiceEnvelope

from src.config import MqttConfig, TransmitConfig
from src.models.packet import Packet, PacketType, Protocol
from src.relay.channel_resolver import _DEFAULT_PSK, _xor_hash
from src.relay.mqtt_publisher import MqttPublisher
from src.transmit.tx_service import TxService

A, B = 0x12345678, 0x87654321
NAME = "PrivateTest"
KEY = bytes(range(32))
PID = 123


def _publisher(node=A, *, key=KEY, uplink=True):
    cfg = MqttConfig()
    cfg.enabled = True
    cfg.topic_root = "msh"
    cfg.region = "EU_868/Test"
    cfg.gateway_id = f"!{node:08x}"
    cfg.channel_settings = {NAME: {"uplink_enabled": uplink, "downlink_enabled": True,
                                   "topic_prefix": "msh/Private/Test"}}
    p = MqttPublisher(cfg, "test", {NAME: base64.b64encode(key).decode()}, node_id=node)
    p._connected = True
    p._client = Mock()
    p._client.publish.return_value = SimpleNamespace(rc=0)
    p._client.subscribe.return_value = (0, 1)
    return p


def _raw(*, key=KEY, source=A, dest=0xffffffff, pid=PID, flags=0x63, port=1):
    plain = Data(portnum=port, payload=b"hello").SerializeToString()
    enc = Cipher(algorithms.AES(key), modes.CTR(struct.pack("<QI", pid, source) + bytes(4))).encryptor()
    return (struct.pack("<IIIBBBB", dest, source, pid, flags, _xor_hash(NAME, key), 0, 0)
            + enc.update(plain) + enc.finalize())


def _echo(raw):
    return Packet(packet_id=f"{PID:08x}", source_id=f"{A:08x}", destination_id="ffffffff",
                  protocol=Protocol.MESHTASTIC, packet_type=PacketType.TEXT, decrypted=True,
                  channel_hash=raw[13], hop_limit=2, hop_start=3, raw_radio_packet=raw,
                  raw_app_payload=b"hello", decoded_payload={"text": "hello"},
                  remote_channel_name=NAME, capture_source="concentrator")


def test_direct_ciphertext_and_downlink_without_rf_echo():
    async def run():
        sender = _publisher()
        raw = _raw()
        assert sender.publish_own_private_text(raw, 1)
        topic, payload = sender._client.publish.call_args.args
        env = ServiceEnvelope.FromString(payload)
        assert topic == f"msh/Private/Test/2/e/{NAME}/!{A:08x}"
        assert env.packet.encrypted == raw[16:]
        assert not env.packet.HasField("decoded")
        assert env.packet.to == 0xffffffff and getattr(env.packet, "from") == A
        assert env.packet.id == PID and env.packet.channel == raw[13]
        assert sender.publish_count == 1
        receiver = _publisher(B)
        tx = Mock()
        tx.send_mqtt_downlink = AsyncMock(return_value=SimpleNamespace(success=True))
        local = AsyncMock()
        receiver.configure_downlink(tx, "LongFast", "AQ==", local_receive=local)
        receiver._accept_downlink(topic, payload)
        receiver._accept_downlink(topic, payload)
        await asyncio.sleep(0)
        local.assert_awaited_once()
        tx.send_mqtt_downlink.assert_awaited_once()
        assert local.await_args.args[2].payload == b"hello"

    asyncio.run(run())


def test_rf_echo_and_direct_dedup_in_both_orders():
    raw = _raw()
    for rf_first in (True, False):
        pub = _publisher()
        if rf_first:
            assert pub.publish(_echo(raw))
            assert not pub.publish_own_private_text(raw, 1)
        else:
            assert pub.publish_own_private_text(raw, 1)
            assert not pub.publish(_echo(raw))
        assert not pub.publish_own_private_text(raw, 1)
        assert pub._client.publish.call_count == 1
        assert pub.publish_count == 1
        # Another node may legitimately use the same packet ID.
        foreign_raw = _raw(source=B)
        foreign = _echo(foreign_raw)
        foreign.source_id = f"{B:08x}"
        foreign.decoded_payload = {"text": "hello", "ok_to_mqtt": True}
        assert pub.publish(foreign)
        assert pub.publish_count == 2


def test_rejected_send_does_not_consume_dedup_slot():
    pub = _publisher()
    raw = _raw()
    pub._client.publish.return_value = SimpleNamespace(rc=4)
    assert not pub.publish_own_private_text(raw, 1)
    pub._client.publish.return_value = SimpleNamespace(rc=0)
    assert pub.publish(_echo(raw))
    assert pub.publish_count == 1


def test_policy_and_frame_validation():
    raw = _raw()
    pub = _publisher()
    for invalid, index in (
        (raw, 0), (raw, 2), (_raw(source=B), 1), (_raw(dest=B), 1),
        (_raw(port=3), 1), (_raw(pid=0), 1), (_raw(flags=0x73), 1),
        (_raw(flags=0x01), 1), (raw[:13] + bytes([raw[13] ^ 1]) + raw[14:], 1),
    ):
        assert not pub.publish_own_private_text(invalid, index)
    pub._client.publish.assert_not_called()
    for disabled in (_publisher(uplink=False), _publisher(key=_DEFAULT_PSK)):
        assert not disabled.publish_own_private_text(raw, 1)
        disabled._client.publish.assert_not_called()
    pub._connected = False
    assert not pub.publish_own_private_text(raw, 1)
    pub._connected = True
    pub._config.enabled = False
    assert not pub.publish_own_private_text(raw, 1)
    pub._client.publish.assert_not_called()


def test_native_tx_callback_only_after_successful_private_broadcast():
    async def run():
        tx = TxService(wrapper=Mock(), transmit_config=TransmitConfig(enabled=True, node_id=A),
                       persist_derived_node_id=False)
        raw = _raw()
        builder = Mock()
        builder.build_text_message.return_value = raw
        tx._get_builder = Mock(return_value=builder)
        tx._resolve_channel = Mock(return_value=(raw[13], KEY))
        tx._build_hal_packet = Mock()
        tx._get_airtime = AsyncMock(return_value=100)
        tx._send_native = AsyncMock(return_value=0)
        pub = _publisher()
        callback = Mock(wraps=pub.publish_own_private_text)
        tx.set_mqtt_text_publisher(callback)
        assert (await tx.send_text("hello", "broadcast", channel=1)).success
        callback.assert_called_once_with(raw, 1)
        assert pub.publish_count == 1
        callback.reset_mock()
        assert (await tx.send_text("hello", "broadcast", channel=0)).success
        assert (await tx.send_text("hello", "broadcast", channel=1, echo_hash=raw[13])).success
        tx._send_native.return_value = -1
        assert not (await tx.send_text("hello", "broadcast", channel=1)).success
        callback.assert_not_called()

    asyncio.run(run())
