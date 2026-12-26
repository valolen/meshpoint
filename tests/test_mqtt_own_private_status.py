"""Private MQTT identity and metrics without RF loopback."""
import asyncio
import base64
import struct
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

from meshtastic.protobuf.mesh_pb2 import Data, User
from meshtastic.protobuf.mqtt_pb2 import ServiceEnvelope
from meshtastic.protobuf.telemetry_pb2 import Telemetry

from src.config import AppConfig, MqttConfig, TransmitConfig
from src.coordinator import PipelineCoordinator
from src.decode.crypto_service import CryptoService
from src.models.node import Node
from src.models.packet import Packet, PacketType, Protocol
from src.relay.channel_resolver import _DEFAULT_PSK, _xor_hash
from src.relay.mqtt_publisher import MqttPublisher
from src.storage.database import DatabaseManager
from src.storage.node_repository import NodeRepository
from src.storage.packet_repository import PacketRepository
from src.storage.telemetry_repository import TelemetryRepository
from src.transmit.meshtastic_builder import MeshtasticPacketBuilder
from src.transmit.tx_service import TxService

A, B = 0x12345678, 0x87654321
KEYS = {"Family": bytes(range(32)), "Other": b"0123456789abcdef",
        "Disabled": b"abcdefghijklmnop", "Public": _DEFAULT_PSK}


def _publisher(node=A):
    cfg = MqttConfig()
    cfg.enabled = True
    cfg.topic_root = "msh"
    cfg.region = "Test"
    cfg.gateway_id = f"!{node:08x}"
    cfg.channel_settings = {
        name: {"uplink_enabled": name != "Disabled", "downlink_enabled": True,
               "topic_prefix": "msh/Private/Test", "position_precision": 0}
        for name in KEYS
    }
    pub = MqttPublisher(cfg, "test", {n: base64.b64encode(k).decode() for n, k in KEYS.items()}, node_id=node)
    pub._connected = True
    pub._client = Mock()
    pub._client.publish.return_value = SimpleNamespace(rc=0)
    pub._client.subscribe.return_value = (0, 1)
    return pub


def _crypto():
    crypto = CryptoService()
    for name, key in KEYS.items():
        crypto.add_channel_key(name, base64.b64encode(key).decode())
    return crypto


def _nodeinfo(name="Family", *, source=A, pid=123):
    return MeshtasticPacketBuilder(_crypto()).build_nodeinfo(
        source_id=source, packet_id=pid, long_name="Test Meshpoint",
        short_name="TEST", channel_hash=_xor_hash(name, KEYS[name]),
        channel_key=KEYS[name],
    )


def test_native_broadcasts_publish_one_encrypted_copy_per_opted_in_channel():
    async def run():
        pub = _publisher()
        tx = TxService(wrapper=Mock(), crypto=_crypto(),
                       transmit_config=TransmitConfig(enabled=True, node_id=A),
                       primary_channel_name="LongFast", persist_derived_node_id=False)
        tx._build_hal_packet = Mock()
        tx._get_airtime = AsyncMock(return_value=100)
        tx._send_native = AsyncMock(return_value=0)
        tx.set_mqtt_status_publisher(pub.private_status_targets, pub.publish_own_private_status)
        assert pub.private_status_targets() == [(1, "Family"), (2, "Other")]
        assert (await tx.send_nodeinfo("Test Meshpoint", "TEST")).success
        assert (await tx.send_telemetry(voltage=5.1, uptime_seconds=1234)).success
        assert tx._send_native.await_count == 2
        assert pub.publish_count == 4
        seen = set()
        for call in pub._client.publish.call_args_list:
            topic, payload = call.args
            env = ServiceEnvelope.FromString(payload)
            name, pkt = env.channel_id, env.packet
            assert name in ("Family", "Other")
            assert topic == f"msh/Private/Test/2/e/{name}/!{A:08x}"
            assert pkt.to == 0xffffffff and getattr(pkt, "from") == A
            assert pkt.channel == _xor_hash(name, KEYS[name])
            assert not pkt.HasField("decoded")
            assert pkt.id not in seen
            seen.add(pkt.id)
            plain = _crypto().decrypt_meshtastic(pkt.encrypted, pkt.id, A, key=KEYS[name])
            data = Data.FromString(plain)
            if data.portnum == 4:
                user = User.FromString(data.payload)
                assert user.id == f"!{A:08x}" and user.long_name == "Test Meshpoint"
            else:
                assert data.portnum == 67
                telem = Telemetry.FromString(data.payload)
                assert telem.device_metrics.uptime_seconds == 1234
        ids = {struct.unpack("<I", c.args[0][8:12])[0] for c in tx._build_hal_packet.call_args_list}
        assert not ids.intersection(seen)
        # MQTT is independent of RF duty cycle/driver failure.
        tx._send_native.return_value = -2
        assert not (await tx.send_nodeinfo("Test Meshpoint", "TEST")).success
        assert pub.publish_count == 6

    asyncio.run(run())


def test_status_policy_validation_and_dedup():
    pub = _publisher()
    raw = _nodeinfo()
    for bad, name, kind in (
        (_nodeinfo("Disabled"), "Disabled", "nodeinfo"),
        (_nodeinfo("Public"), "Public", "nodeinfo"),
        (raw, "Other", "nodeinfo"), (raw, "Family", "telemetry"),
        (_nodeinfo(source=B), "Family", "nodeinfo"),
        (raw[:12] + bytes([raw[12] | 0x10]) + raw[13:], "Family", "nodeinfo"),
        (raw, "Family", "position"),
    ):
        assert not pub.publish_own_private_status(bad, channel_name=name, kind=kind)
    pub._client.publish.assert_not_called()
    pub._connected = False
    assert not pub.private_status_targets()
    assert not pub.publish_own_private_status(raw, channel_name="Family", kind="nodeinfo")
    pub._connected = True
    assert pub.publish_own_private_status(raw, channel_name="Family", kind="nodeinfo")
    assert not pub.publish_own_private_status(raw, channel_name="Family", kind="nodeinfo")
    assert pub.publish_count == 1


def test_mqtt_identity_fills_empty_rf_name_and_metrics_are_charted_once():
    async def run():
        db = DatabaseManager(":memory:")
        await db.connect()
        try:
            coord = PipelineCoordinator(AppConfig())
            coord.configure_local_meshtastic_id(B)
            coord._node_repo = NodeRepository(db)
            coord._packet_repo = PacketRepository(db)
            coord._telemetry_repo = TelemetryRepository(db)
            # An RF-known node with no NodeInfo, including legacy empty strings.
            await coord._node_repo.upsert(Node(f"{A:08x}", long_name="", short_name=""))
            await coord._packet_repo.insert(Packet("00000001", f"{A:08x}", "ffffffff",
                                                  Protocol.MESHTASTIC, PacketType.POSITION,
                                                  capture_source="concentrator"))
            sender, receiver = _publisher(), _publisher(B)
            raw = _nodeinfo()
            telemetry_raw = MeshtasticPacketBuilder(_crypto()).build_telemetry(
                source_id=A, packet_id=124, voltage=5.0, uptime_seconds=1234,
                channel_key=KEYS["Family"], channel_hash=_xor_hash("Family", KEYS["Family"]))
            assert sender.publish_own_private_status(raw, channel_name="Family", kind="nodeinfo")
            assert sender.publish_own_private_status(telemetry_raw, channel_name="Family", kind="telemetry")
            arrivals = []
            radio = Mock()
            radio.send_mqtt_downlink = AsyncMock(return_value=SimpleNamespace(success=True))
            receiver.configure_downlink(radio, "LongFast", "AQ==",
                                        observer=lambda *args: arrivals.append(args))
            for call in sender._client.publish.call_args_list:
                receiver._accept_downlink(*call.args)
                receiver._accept_downlink(*call.args)
            await asyncio.sleep(0)
            assert len(arrivals) == 2
            assert radio.send_mqtt_downlink.await_count == 2
            for args in arrivals:
                await coord.observe_mqtt_downlink(*args)
            n = await coord._node_repo.get_by_id(f"{A:08x}")
            assert n.long_name == "Test Meshpoint" and n.short_name == "TEST"
            assert n.public_key is None
            metric = await coord._telemetry_repo.get_latest_for_node(f"{A:08x}")
            assert metric.voltage == 5.0 and metric.uptime_seconds == 1234
            # A repeated envelope or RF retransmission cannot duplicate the sample.
            await coord.observe_mqtt_downlink(*arrivals[1])
            echo = coord._decode_mqtt_observation(*arrivals[1][:3])
            echo.capture_source = "concentrator"
            await coord._store_telemetry(echo)
            assert await coord._telemetry_repo.get_count() == 1
        finally:
            await db.disconnect()

    asyncio.run(run())
