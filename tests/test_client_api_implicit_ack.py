import asyncio
from types import SimpleNamespace
from meshtastic.protobuf import mesh_pb2, portnums_pb2
from src.client_api.session import ClientSession
from src.models.packet import Packet, PacketType, Protocol


def test_client_api_broadcast_implicit_ack():
    async def run():
        async def send_text(**kwargs):
            kwargs["on_native_packet_id"](42)
            return SimpleNamespace(success=True, packet_id="0000002a", status="sent")
        cfg = SimpleNamespace(meshtastic=SimpleNamespace(
            primary_channel_name="LongFast", channel_keys={"Family": "key"}))
        session = ClientSession(cfg, None, None,
            SimpleNamespace(source_node_id=123, send_text=send_text),
            SimpleNamespace(lookup=lambda _: 1), tx_enabled=True)
        request = mesh_pb2.MeshPacket(id=100, to=0xffffffff, channel=1, want_ack=True)
        request.decoded.portnum = 1
        request.decoded.payload = b"hello"
        assert (await session.send_packet(request)).queueStatus.res == 0
        echo = Packet(packet_id="0000002a", source_id="0000007b",
            destination_id="ffffffff", protocol=Protocol.MESHTASTIC,
            packet_type=PacketType.TEXT, raw_app_payload=b"hello",
            decrypted=True, capture_source="concentrator",
            hop_limit=4, hop_start=4, relay_node=0x5f)
        assert session.packet_response(echo) is None
        echo.hop_limit = 3
        echo.via_mqtt = True
        assert session.packet_response(echo) is None
        echo.via_mqtt = False
        echo.capture_source = "mqtt"
        assert session.packet_response(echo) is None
        echo.capture_source = "concentrator"
        echo.raw_app_payload = b"wrong"
        assert session.packet_response(echo) is None
        echo.raw_app_payload = b"hello"
        ack = session.packet_response(echo).packet
        assert getattr(ack, "from") == ack.to == 123
        assert ack.channel == 1
        assert ack.decoded.portnum == portnums_pb2.ROUTING_APP
        assert ack.decoded.request_id == 100
        assert mesh_pb2.Routing.FromString(ack.decoded.payload).error_reason == 0
        assert session.packet_response(echo) is None
        echo.source_id = "0000007c"
        assert session.packet_response(echo).packet.decoded.payload == b"hello"
        echo.source_id = "0000007b"
        echo.packet_id = "0000002b"
        assert session.packet_response(echo).packet.decoded.payload == b"hello"
    asyncio.run(run())
