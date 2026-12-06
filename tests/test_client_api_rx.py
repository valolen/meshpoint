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


def test_client_api_text_dedup_across_mqtt_and_rf():
    from dataclasses import replace
    import time
    config = SimpleNamespace(meshtastic=SimpleNamespace(
        primary_channel_name="LongFast", channel_keys={"Family": "key"}))
    session = ClientSession(config, None, None,
        SimpleNamespace(source_node_id=123),
        SimpleNamespace(lookup=lambda _: 1))
    packet = Packet(packet_id="00004943", source_id="eb3819c6",
        destination_id="ffffffff", protocol=Protocol.MESHTASTIC,
        packet_type=PacketType.TEXT, raw_app_payload=b"same text",
        decrypted=True, capture_source="mqtt", via_mqtt=True,
        hop_start=4, hop_limit=4)
    rf = replace(packet, capture_source="concentrator", hop_limit=3)
    assert session.packet_response(packet).packet.id == 0x4943
    assert session.packet_response(rf) is None
    assert session.packet_response(packet) is None
    # Same text sent again with a new ID must not be suppressed.
    assert session.packet_response(replace(packet, packet_id="00004944")) is not None
    # Different source with the same packet ID must not be suppressed.
    assert session.packet_response(replace(packet, source_id="00000002")) is not None
    # A separate transport session must receive its own copy.
    other = ClientSession(config, None, None,
        SimpleNamespace(source_node_id=123),
        SimpleNamespace(lookup=lambda _: 1))
    assert other.packet_response(rf) is not None
    assert other.packet_response(packet) is None
    # An expired identity must not suppress a later message forever.
    session.text_responses[(0xeb3819c6, 0x4943)] = time.monotonic() - 601
    assert session.packet_response(packet) is not None
