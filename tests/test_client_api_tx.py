import asyncio
from types import SimpleNamespace
from meshtastic.protobuf import mesh_pb2
from src.client_api.session import ClientSession
from src.models.packet import Packet, PacketType, Protocol


def test_client_api_tx():
    async def run():
        calls = []
        async def send_text(**kwargs):
            calls.append(kwargs)
            kwargs["on_native_packet_id"](42)
            return SimpleNamespace(success=True, packet_id="0000002a", status="sent")
        cfg = SimpleNamespace(meshtastic=SimpleNamespace(
            primary_channel_name="LongFast", channel_keys={}))
        tx = SimpleNamespace(source_node_id=123, send_text=send_text)
        session = ClientSession(cfg, None, None, tx,
            SimpleNamespace(lookup=lambda _: 0), tx_enabled=True)
        packet = mesh_pb2.MeshPacket(id=100, to=456, want_ack=True)
        packet.decoded.portnum = 1
        packet.decoded.payload = b"hello"
        assert (await session.send_packet(packet)).queueStatus.res == 0
        assert (await session.send_packet(packet)).queueStatus.res == 0
        assert len(calls) == 1
        assert calls[0]["destination"] == 456
        ack = Packet(packet_id="00000043", source_id="000001c8",
            destination_id="0000007b", protocol=Protocol.MESHTASTIC,
            packet_type=PacketType.ROUTING, decoded_payload={"request_id": 42},
            decrypted=True)
        assert session.packet_response(ack).packet.decoded.request_id == 100
        session.tx_enabled = False
        assert (await session.send_packet(packet)).queueStatus.res != 0
    asyncio.run(run())
