import asyncio
from types import SimpleNamespace
from meshtastic.protobuf import mesh_pb2
from src.client_api.session import ClientSession
from src.models.packet import Packet, PacketType, Protocol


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
