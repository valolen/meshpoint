"""Endpoint-only MQTT DM regression coverage with real PKI ciphertext."""
import asyncio
import base64
import struct
from types import SimpleNamespace
from unittest.mock import Mock, AsyncMock

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.x25519 import X25519PrivateKey
from meshtastic.protobuf.mesh_pb2 import Data
from meshtastic.protobuf.mqtt_pb2 import ServiceEnvelope

from src.config import MqttConfig
from src.decode.crypto_service import CryptoService
from src.relay.mqtt_publisher import MqttPublisher
from src.relay.channel_resolver import _DEFAULT_PSK
from src.models.packet import Packet, PacketType, Protocol

A, B, C = 0x12345678, 0x87654321, 0x99887766
NAME = "PrivateTest"
KEY = base64.b64encode(bytes(range(32))).decode()


def _crypto_pair():
    a, b = CryptoService(), CryptoService()
    for crypto in (a, b):
        private = X25519PrivateKey.generate()
        crypto.set_keypair(
            private.private_bytes(serialization.Encoding.Raw, serialization.PrivateFormat.Raw,
                                  serialization.NoEncryption()),
            private.public_key().public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw))
    a.register_public_key(B, b.public_key)
    b.register_public_key(A, a.public_key)
    return a, b


def _publisher(node, crypto, *, key=KEY, uplink=True, downlink=True):
    cfg = MqttConfig()
    cfg.enabled = True
    cfg.topic_root = "msh"
    cfg.region = "EU_868/Test"
    cfg.gateway_id = f"!{node:08x}"
    cfg.channel_settings = {NAME: {"uplink_enabled": uplink, "downlink_enabled": downlink}}
    pub = MqttPublisher(cfg, "test", {NAME: key}, node_id=node)
    pub.configure_private_dm(crypto)
    pub._connected = True
    pub._client = Mock()
    pub._client.publish.return_value = SimpleNamespace(rc=0)
    pub._client.subscribe.return_value = (0, 1)
    return pub


def _raw(crypto, *, pid=123, port=1):
    plain = Data(portnum=port, payload=b"hello").SerializeToString()
    body = crypto.encrypt_meshtastic_pki(plain, pid, A, crypto.lookup_public_key(B))
    assert body
    return struct.pack("<IIIBBBB", B, A, pid, 0x63, 0, 0, 0) + body


def test_private_dm_uplink_preserves_pki_and_channel():
    a, _ = _crypto_pair()
    pub = _publisher(A, a)
    raw = _raw(a)
    assert pub.publish_own_private_dm(raw, 1)
    args = pub._client.publish.call_args.args
    env = ServiceEnvelope.FromString(args[1])
    assert args[0].endswith(f"/2/e/{NAME}/!{A:08x}")
    assert env.channel_id == NAME
    assert env.packet.pki_encrypted and env.packet.channel == 0
    assert env.packet.encrypted == raw[16:]
    assert getattr(env.packet, "from") == A and env.packet.to == B
    assert env.packet.id == 123 and pub.publish_count == 1
    assert not pub.publish_own_private_dm(raw, 0)
    assert not pub.publish_own_private_dm(_raw(a, port=70), 1)
    assert not pub.publish_own_private_dm(raw[:-1] + bytes([raw[-1] ^ 1]), 1)
    assert not _publisher(A, a, uplink=False).publish_own_private_dm(raw, 1)
    assert not _publisher(A, a, key=base64.b64encode(_DEFAULT_PSK).decode()).publish_own_private_dm(raw, 1)
    assert not _publisher(C, a).publish_own_private_dm(raw, 1)
    assert pub._client.publish.call_count == 1


def test_private_dm_downlink_only_local_authenticated_text():
    async def run():
        a, b = _crypto_pair()
        sender = _publisher(A, a)
        raw = _raw(a)
        assert sender.publish_own_private_dm(raw, 1)
        topic, payload = sender._client.publish.call_args.args
        receiver = _publisher(B, b)
        tx, local = Mock(), AsyncMock()
        receiver.configure_downlink(tx, "LongFast", "AQ==", local_receive=local)

        receiver._accept_downlink(topic, payload)
        receiver._accept_downlink(topic, payload)
        await asyncio.sleep(0)
        local.assert_awaited_once()
        received_raw, name, data = local.await_args.args
        assert name == NAME and data.payload == b"hello"
        assert received_raw[16:] == raw[16:] and received_raw[13] == 0
        assert received_raw[12] & 0x10
        tx.send_mqtt_downlink.assert_not_called()

        for reason in ("tampered", "other_dest", "nontext", "ignore", "downlink_off", "wrong_topic"):
            pub = _publisher(B, b, downlink=reason != "downlink_off")
            cb, radio = AsyncMock(), Mock()
            pub.configure_downlink(radio, "LongFast", "AQ==", local_receive=cb)
            env = ServiceEnvelope.FromString(payload)
            target_topic = topic
            if reason == "tampered":
                env.packet.encrypted = raw[16:-1] + bytes([raw[-1] ^ 1])
            elif reason == "other_dest":
                env.packet.to = C
            elif reason == "nontext":
                env.packet.encrypted = _raw(a, port=70)[16:]
            elif reason == "ignore":
                pub._ignore_mqtt = lambda: True
            elif reason == "wrong_topic":
                target_topic = topic.replace(NAME, "LongFast")
            pub._accept_downlink(target_topic, env.SerializeToString())
            await asyncio.sleep(0)
            cb.assert_not_awaited()
            radio.send_mqtt_downlink.assert_not_called()

    asyncio.run(run())


def test_ordinary_foreign_dm_remains_blocked():
    a, _ = _crypto_pair()
    pub = _publisher(A, a)
    packet = Packet(packet_id="0000007b", source_id=f"{B:08x}", destination_id=f"{C:08x}",
                    protocol=Protocol.MESHTASTIC, packet_type=PacketType.TEXT,
                    decrypted=True, remote_channel_name=NAME)
    assert not pub.publish(packet)
    pub._client.publish.assert_not_called()


def test_broadcast_text_local_and_rf_once():
    from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
    from src.relay.channel_resolver import _xor_hash

    async def run():
        _, b = _crypto_pair()
        key = base64.b64decode(KEY)
        for port, local_expected, rf_expected, ignore, local_error in (
            (1, 1, 1, False, False),
            (1, 1, 1, False, True),
            (3, 0, 1, False, False),
            (1, 0, 0, True, False),
        ):
            receiver = _publisher(B, b)
            tx = Mock()
            tx.send_mqtt_downlink = AsyncMock(return_value=SimpleNamespace(success=True))
            local = AsyncMock(side_effect=RuntimeError("test local failure") if local_error else None)
            receiver.configure_downlink(tx, "LongFast", "AQ==", local_receive=local)
            env = ServiceEnvelope(channel_id=NAME, gateway_id=f"!{A:08x}")
            pkt = env.packet
            setattr(pkt, "from", A)
            pkt.to = 0xffffffff
            pkt.id = 456
            pkt.hop_limit = pkt.hop_start = 3
            pkt.channel = _xor_hash(NAME, key)
            plain = Data(portnum=port, payload=b"hello").SerializeToString()
            enc = Cipher(algorithms.AES(key), modes.CTR(struct.pack("<QI", pkt.id, A) + bytes(4))).encryptor()
            pkt.encrypted = enc.update(plain) + enc.finalize()
            topic = f"{receiver._topic_prefix}/2/e/{NAME}/{env.gateway_id}"
            receiver._ignore_mqtt = lambda: ignore
            payload = env.SerializeToString()
            receiver._accept_downlink(topic, payload)
            receiver._accept_downlink(topic, payload)
            await asyncio.sleep(0)
            assert local.await_count == local_expected
            assert tx.send_mqtt_downlink.await_count == rf_expected
            assert receiver._downlink_pending == 0
            if local_expected:
                raw, name, data = local.await_args.args
                assert name == NAME and data.payload == b"hello"
                assert raw == tx.send_mqtt_downlink.await_args.args[0]
                assert raw[16:] == pkt.encrypted and raw[12] & 0x10

    asyncio.run(run())
