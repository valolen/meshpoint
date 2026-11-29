import asyncio
from types import SimpleNamespace
from meshtastic.protobuf import mesh_pb2
from src.client_api.session import ClientSession
from src.models.packet import Packet, PacketType, Protocol
from src.models.signal import SignalMetrics


def test_client_api_traceroute():
    async def run():
        calls = []
        async def send_traceroute(**kwargs):
            calls.append(kwargs)
            kwargs["on_native_packet_id"](42)
            return SimpleNamespace(success=True, packet_id="0000002a")
        cfg = SimpleNamespace(meshtastic=SimpleNamespace(
            primary_channel_name="LongFast", channel_keys={"Private": "unused"}))
        tx = SimpleNamespace(source_node_id=123, send_traceroute=send_traceroute)
        session = ClientSession(cfg, None, None, tx,
            SimpleNamespace(lookup=lambda _: 1), tx_enabled=True)
        packet = mesh_pb2.MeshPacket(id=100, to=456, channel=1, hop_limit=4)
        packet.decoded.portnum = 70
        packet.decoded.want_response = True
        assert (await session.send_packet(packet)).queueStatus.res == 0
        assert (await session.send_packet(packet)).queueStatus.res == 0
        assert len(calls) == 1
        assert calls[0]["channel"] == 1 and calls[0]["hop_limit"] == 4
        route = mesh_pb2.RouteDiscovery()
        route.route.append(789)
        reply = Packet(packet_id="00000043", source_id="000001c8",
            destination_id="0000007b", protocol=Protocol.MESHTASTIC,
            packet_type=PacketType.TRACEROUTE, decoded_payload={"request_id": 42},
            raw_app_payload=route.SerializeToString(), decrypted=True)
        response = session.packet_response(reply)
        assert response.packet.decoded.request_id == 100
        assert response.packet.decoded.payload == route.SerializeToString()
        # A second return path must not become an unsolicited client trace.
        route.route_back.append(987)
        reply.raw_app_payload = route.SerializeToString()
        reply.hop_start = 2
        reply.hop_limit = 1
        assert session.packet_response(reply) is None
        # A different request remains visible.
        reply.decoded_payload["request_id"] = 44
        assert session.packet_response(reply) is not None
        packet.id = 101
        packet.to = 0xffffffff
        assert (await session.send_packet(packet)).queueStatus.res != 0
        assert len(calls) == 1
    asyncio.run(run())


def test_client_api_traceroute_final_snr():
    cfg = SimpleNamespace(meshtastic=SimpleNamespace(
        primary_channel_name="LongFast", channel_keys={}))
    session = ClientSession(cfg, None, None,
        SimpleNamespace(source_node_id=123), SimpleNamespace(lookup=lambda _: 0))
    route = mesh_pb2.RouteDiscovery()
    route.snr_towards.append(26)
    original = route.SerializeToString()
    packet = Packet(packet_id="00000043", source_id="000001c8",
        destination_id="0000007b", protocol=Protocol.MESHTASTIC,
        packet_type=PacketType.TRACEROUTE, decoded_payload={"request_id": 42},
        raw_app_payload=original, decrypted=True, capture_source="concentrator",
        signal=SignalMetrics(frequency_mhz=869.525, spreading_factor=11,
                             bandwidth_khz=250, snr=-13.25))
    result = session.packet_response(packet)
    decoded = mesh_pb2.RouteDiscovery.FromString(result.packet.decoded.payload)
    assert list(decoded.snr_back) == [-53]
    assert list(decoded.snr_towards) == [26]
    assert packet.raw_app_payload == original
    route.route_back.append(789)
    route.snr_back.append(12)
    packet.raw_app_payload = route.SerializeToString()
    packet.decoded_payload["request_id"] = 43
    result = session.packet_response(packet)
    assert list(mesh_pb2.RouteDiscovery.FromString(
        result.packet.decoded.payload).snr_back) == [12, -53]
    route.snr_back.append(-53)
    packet.raw_app_payload = route.SerializeToString()
    packet.decoded_payload["request_id"] = 44
    result = session.packet_response(packet)
    assert result.packet.decoded.payload == packet.raw_app_payload
    packet.raw_app_payload = original
    packet.decoded_payload["request_id"] = 45
    packet.capture_source = "mqtt"
    result = session.packet_response(packet)
    assert result.packet.decoded.payload == original
