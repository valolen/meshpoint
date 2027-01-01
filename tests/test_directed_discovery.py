"""Directed RF discovery, including real AES/protobuf round trips."""
import asyncio
import base64
from dataclasses import replace
from unittest.mock import AsyncMock, Mock

import pytest
from meshtastic.protobuf import mesh_pb2
from src.config import MeshtasticConfig
from src.decode.crypto_service import CryptoService
from src.decode.meshtastic_decoder import MeshtasticDecoder
from src.models.packet import Packet, PacketType, Protocol
from src.transmit.discovery_exchange import DiscoveryExchanges
from src.transmit.meshtastic_builder import MeshtasticPacketBuilder
from src.transmit.meshtastic_inbound_handler import MeshtasticInboundHandler
from src.transmit.tx_service import SendResult, TxService

OUR, PEER = 0x12345678, 0x87654321
PUB = b'p' * 32

def crypto():
    c = CryptoService()
    c.add_channel_key('Family', base64.b64encode(b's' * 16).decode())
    return c

def service(c=None):
    c = c or crypto()
    cfg = Mock(enabled=True, node_id=OUR, hop_limit=4, long_name='AXON', short_name='AXM1')
    s = TxService(wrapper=Mock(), crypto=c, transmit_config=cfg,
                  primary_channel_name='LongFast', persist_derived_node_id=False)
    s.discovery_active_radio = Mock(return_value=True)
    config = MeshtasticConfig(channel_keys={"Family":base64.b64encode(b"s" * 16).decode()})
    s.discovery_channel_config = lambda: config
    s._send_built_packet = AsyncMock(return_value=SendResult(True))
    return s

def decode(c, frame):
    p = MeshtasticDecoder(c).decode(frame)
    assert p is not None and p.decrypted
    p.capture_source = 'concentrator'
    return p

def response(c, request_id=123, channel=1, packet_id=555):
    s = service(c)
    h, k = s._resolve_discovery_channel(channel)
    frame = MeshtasticPacketBuilder(c).build_nodeinfo_reply(
        PEER, OUR, packet_id, channel_key=k, channel_hash=h, hop_limit=2,
        request_id=request_id, long_name='Peer', short_name='PEER', public_key=PUB,
    )
    return decode(c, frame)

@pytest.mark.parametrize('channel', [0, 1])
@pytest.mark.parametrize('kind', ['nodeinfo', 'position'])
def test_request_on_selected_channel(channel, kind):
    s = service()
    async def run():
        result = await s.send_discovery_request(f'!{PEER:08x}', kind, channel, 0)
        assert result.success and result.status == 'pending'
        frame = s._send_built_packet.call_args.args[0]
        p = decode(s._crypto, frame)
        assert p.destination_id == f'{PEER:08x}' and p.hop_limit == p.hop_start == 0
        assert p.packet_type.value == kind and p.decoded_payload['want_response']
        assert p.matched_channel_index == channel
        assert not p.want_ack
        assert s.discovery_exchanges.status(result.packet_id)['status'] == 'pending'
    asyncio.run(run())

def test_invalid_channel_never_falls_back():
    s = service()
    async def run():
        for channel in [-1, 2, 8, True]:
            assert not (await s.send_discovery_request(f'{PEER:08x}', 'nodeinfo', channel)).success
        s._crypto.add_channel_key("MeshCore", base64.b64encode(b"m"*16).decode())
        assert not (await s.send_discovery_request(f"{PEER:08x}", "nodeinfo", 2)).success
        s._crypto._default_key = None
        assert not (await s.send_discovery_request(f'{PEER:08x}', 'nodeinfo', 0)).success
        s._send_built_packet.assert_not_called()
        assert (await s.send_discovery_request(f'{PEER:08x}', 'nodeinfo', 1)).success
    asyncio.run(run())

def tracker(c, now):
    t = DiscoveryExchanges(clock=lambda: now[0])
    h, k = service(c)._resolve_discovery_channel(1)
    t.begin('0000007b', f'{PEER:08x}', 'nodeinfo', h, k)
    return t

def test_response_correlation_and_duplicate():
    c = crypto()
    t = tracker(c, [0])
    p = response(c)
    for wrong in [replace(p, source_id='00001111'), replace(p, channel_hash=p.channel_hash ^ 1),
                  replace(p, matched_channel_index=0),
                  replace(p, decoded_payload={**p.decoded_payload, 'want_response': True}),
                  replace(p, decoded_payload={**p.decoded_payload, 'id': '!12345678'})]:
        assert not t.observe(wrong, OUR, c)
        assert t.status('0000007b')['status'] == 'pending'
    for irrelevant in [replace(p, via_mqtt=True), replace(p, capture_source='mqtt'),
                       replace(p, capture_source='serial'), replace(p, packet_type=PacketType.ROUTING),
                       replace(p, destination_id='ffffffff', packet_id='0000feed'),
                       replace(p, decoded_payload={**p.decoded_payload, 'request_id': 999}, packet_id='0000beef')]:
        t.observe(irrelevant, OUR, c)
        assert t.status('0000007b')['status'] == 'pending'
    # An untracked announcement may update metadata first; response still correlates.
    assert not t.observe(p, OUR, c)
    assert t.status('0000007b')['status'] == 'response_received'
    assert not t.observe(p, OUR, c)

def test_clean_response_and_timeout():
    c = crypto()
    now = [0]
    t = tracker(c, now)
    p = response(c)
    assert t.observe(p, OUR, c)
    assert t.status('0000007b')['metadata_accepted'] is True
    assert not t.observe(p, OUR, c)
    t = tracker(c, now)
    now[0] = 90
    assert t.status('0000007b')['status'] == 'timeout'
    assert not t.observe(p, OUR, c)

def test_newer_broadcast_retained():
    c = crypto()
    t = tracker(c, [0])
    p = response(c)
    newer = replace(p, packet_id='aaaaaaaa', destination_id='ffffffff',
                    decoded_payload={'long_name':'New', 'id':f'!{PEER:08x}'})
    assert t.observe(newer, OUR, c)
    assert not t.observe(p, OUR, c)
    assert t.status('0000007b')['metadata_accepted'] is False

def test_position_requires_real_protobuf_coordinates():
    c = crypto()
    now = [0]
    t = DiscoveryExchanges(clock=lambda: now[0])
    h, k = service(c)._resolve_discovery_channel(1)
    t.begin('0000007b', f'{PEER:08x}', 'position', h, k)
    builder = MeshtasticPacketBuilder(c)
    for payload in (b'', mesh_pb2.Position(latitude_i=0).SerializeToString(),
                    mesh_pb2.Position(latitude_i=500000000, longitude_i=300000000).SerializeToString()):
        inner = builder._serialize_data(3, payload, request_id=123)
        frame = builder._build_header(OUR, PEER, 555, channel_hash=h) + c.encrypt_meshtastic(inner, 555, PEER, key=k)
        p = decode(c, frame)
        assert t.observe(p, OUR, c) == (len(payload) > 5)
    assert t.status('0000007b')['status'] == 'response_received'

@pytest.mark.parametrize('channel', [0, 1])
def test_auto_reply_exact_key_and_hops(channel):
    s = service()
    h, k = s._resolve_discovery_channel(channel)
    builder = MeshtasticPacketBuilder(s._crypto)
    request = builder.build_discovery_request(
        PEER, OUR, 123, 'nodeinfo', channel_key=k, channel_hash=h, hop_limit=0,
        long_name='Peer', short_name='PEER', public_key=PUB)
    p = decode(s._crypto, request)
    handler = MeshtasticInboundHandler(s, OUR)
    async def run():
        for bad in [replace(p, via_mqtt=True), replace(p, capture_source='mqtt'),
                    replace(p, capture_source='serial'), replace(p, matched_channel_index=None),
                    replace(p, channel_hash=0), replace(p, channel_hash=h ^ 1),
                    replace(p, decoded_payload={**p.decoded_payload, 'want_response':False}),
                    replace(p, decoded_payload={**p.decoded_payload, 'request_id':3})]:
            await handler.handle(bad)
        s.discovery_active_radio.return_value = False
        await handler.handle(p)
        s._send_built_packet.assert_not_called()
        s.discovery_active_radio.return_value = True
        await handler.handle(p)
        await handler.handle(p)
        s._send_built_packet.assert_awaited_once()
        frame = s._send_built_packet.call_args.args[0]
        reply = decode(s._crypto, frame)
        assert reply.source_id == f'{OUR:08x}' and reply.destination_id == f'{PEER:08x}'
        assert reply.matched_channel_index == channel and reply.channel_hash == h
        assert reply.hop_limit == 0 and reply.decoded_payload['request_id'] == 123
        assert not reply.decoded_payload['want_response']
        guard = s._send_built_packet.call_args.kwargs['guard']
        assert guard()
        s.discovery_active_radio.return_value = False
        assert not guard()
    asyncio.run(run())

def test_guard_failure_never_charges_duty_or_sends():
    s = service()
    s._duty = Mock()
    async def run():
        assert await s._send_native(Mock(), 100, guard=lambda: False) == -7
        s._wrapper.send.assert_not_called()
        s._duty.record_tx.assert_not_called()
        guard = Mock(side_effect=[True, False])
        assert await s._send_native(Mock(), 100, guard=guard) == -7
        s._wrapper.send.assert_not_called()
        s._duty.record_tx.assert_not_called()
    asyncio.run(run())


def test_missing_or_overwritten_private_key_cannot_select_another_channel():
    s = service()
    cfg = s.discovery_channel_config()
    cfg.channel_keys["Other"] = base64.b64encode(b"o"*16).decode()
    s._crypto.add_channel_key("Other", cfg.channel_keys["Other"])
    s._crypto._keys.pop("Family")
    with pytest.raises(ValueError):
        s._resolve_discovery_channel(1)
    assert s._resolve_discovery_channel(2)[1] == b"o"*16
    s._crypto.add_channel_key("Family", base64.b64encode(b"m"*16).decode())
    with pytest.raises(ValueError):
        s._resolve_discovery_channel(1)


def test_key_rotation_after_capture_cannot_complete_request():
    c = crypto()
    t = tracker(c, [0])
    p = response(c)
    c.add_channel_key("Family", base64.b64encode(b"n"*16).decode())
    assert not t.observe(p, OUR, c)
    assert t.status("0000007b")["status"] == "pending"
    assert "matched_channel_key_digest" not in p.to_dict()
    assert "matched_channel_key_digest" not in p.to_local_dict()


def test_per_destination_cooldown_and_capacity():
    now = [0]
    t = DiscoveryExchanges(clock=lambda: now[0], capacity=2)
    t.begin("00000001", "87654321", "nodeinfo", 8, b"k"*16)
    now[0] = 10
    with pytest.raises(ValueError):
        t.begin("00000002", "87654321", "nodeinfo", 8, b"k"*16)
    t.begin("00000002", "87654321", "position", 8, b"k"*16)
    now[0] = 100
    with pytest.raises(ValueError):
        t.begin("00000003", "12345679", "nodeinfo", 8, b"k"*16)
    now[0] = 611
    t.begin("00000003", "12345679", "nodeinfo", 8, b"k"*16)
    assert t.status("00000001") is None


def test_empty_position_request_does_not_create_gps_fix():
    s = service()
    h, k = s._resolve_discovery_channel(1)
    frame = MeshtasticPacketBuilder(s._crypto).build_discovery_request(
        PEER, OUR, 123, "position", channel_key=k, channel_hash=h, hop_limit=0)
    p = decode(s._crypto, frame)
    node = MeshtasticDecoder(s._crypto).extract_node_update(p)
    assert node.latitude is None and node.longitude is None


def test_discovery_marker_is_local_only():
    p = response(crypto())
    p.discovery_metadata_accepted = False
    assert "discovery_metadata_accepted" not in p.to_dict()
    assert p.to_local_dict()["discovery_metadata_accepted"] is False


def test_coordinator_retains_newer_nodeinfo_and_key(tmp_path):
    from src.config import AppConfig
    from src.coordinator import PipelineCoordinator
    from src.storage.database import DatabaseManager
    from src.storage.node_repository import NodeRepository
    from src.storage.packet_repository import PacketRepository
    c = crypto()
    now = [0]
    svc = service(c)
    svc.discovery_exchanges = tracker(c, now)
    coord = PipelineCoordinator(AppConfig())
    coord._crypto = c
    coord.discovery_service = svc
    coord.configure_local_meshtastic_id(OUR)
    db = DatabaseManager(str(tmp_path / "discovery.db"))
    coord._node_repo = NodeRepository(db)
    coord._packet_repo = PacketRepository(db)
    p = response(c)
    new_key = b"n"*32
    newer = replace(p, packet_id="aaaaaaaa", destination_id="ffffffff",
                    decoded_payload={"id": f"!{PEER:08x}", "long_name": "New",
                                     "public_key": new_key.hex()})
    async def run():
        await db.connect()
        try:
            await coord._store_packet(newer)
            before = await coord._node_repo.get_by_id(f"{PEER:08x}")
            await coord._store_packet(p)
            node = await coord._node_repo.get_by_id(f"{PEER:08x}")
            assert node.long_name == "New" and node.public_key == new_key.hex()
            assert node.packet_count == before.packet_count + 1
            assert c.lookup_public_key(PEER) == new_key
            assert p.discovery_metadata_accepted is False
            assert svc.discovery_exchanges.status("0000007b")["status"] == "response_received"
            assert len(await coord._packet_repo.get_recent()) == 2
        finally:
            await db.disconnect()
    asyncio.run(run())
