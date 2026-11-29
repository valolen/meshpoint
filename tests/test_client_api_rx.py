from types import SimpleNamespace
from src.client_api.session import ClientSession
from src.models.packet import Packet, PacketType, Protocol


def test_client_api_rx():
    config = SimpleNamespace(meshtastic=SimpleNamespace(
        primary_channel_name="LongFast", channel_keys={}))
    session = ClientSession(config, None, None,
        SimpleNamespace(source_node_id=123),
        SimpleNamespace(lookup=lambda _: 0))
    packet = Packet(packet_id="00000042", source_id="00000001",
        destination_id="ffffffff", protocol=Protocol.MESHTASTIC,
        packet_type=PacketType.TEXT, raw_app_payload=b"hello",
        decrypted=True)
    response = session.packet_response(packet)
    assert response.packet.decoded.payload == b"hello"
    assert response.packet.id == 0x42
    assert response.packet.decoded.portnum == 1
    packet.destination_id = "00000002"
    assert session.packet_response(packet) is None
