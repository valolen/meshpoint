"""Manual discovery packet format and native service guards."""
import asyncio
import struct
from unittest.mock import Mock, AsyncMock

from src.transmit.meshtastic_builder import MeshtasticPacketBuilder
from src.transmit.tx_service import TxService, SendResult


def test_discovery_packet_wire_format():
    crypto = Mock()
    crypto.encrypt_meshtastic.side_effect = lambda inner, *a, **k: inner
    builder = MeshtasticPacketBuilder(crypto)
    for kind, port in (("position", 3), ("nodeinfo", 4)):
        frame = builder.build_discovery_request(
            0x12345678, 0x87654321, 123, kind,
            channel_key=b"k" * 16, channel_hash=8, hop_limit=4,
            long_name="AXON", short_name="AXM2",
        )
        assert struct.unpack("<III", frame[:12]) == (0x87654321, 0x12345678, 123)
        assert frame[12:16] == bytes([0x84, 8, 0, 0])
        assert frame[16:18] == bytes([8, port])
        assert frame.endswith(b"\x18\x01\x48\x02")
        if kind == "position":
            assert frame[16:] == b"\x08\x03\x12\x00\x18\x01\x48\x02"
        else:
            assert b"AXON" in frame and b"!12345678" in frame


def test_discovery_native_guards_and_cooldown():
    async def run():
        cfg = Mock(enabled=True, node_id=0x12345678, hop_limit=3,
                   long_name="AXON", short_name="AXM2")
        crypto = Mock(public_key=b"p" * 32)
        svc = TxService(wrapper=Mock(), crypto=crypto, transmit_config=cfg,
                        persist_derived_node_id=False)
        svc.discovery_active_radio = Mock(return_value=True)
        svc.discovery_channel_config = Mock()
        svc._resolve_discovery_channel = Mock(return_value=(8, b"k" * 16))
        builder = Mock()
        builder.build_discovery_request.return_value = b"frame"
        svc._get_builder = Mock(return_value=builder)
        svc._send_built_packet = AsyncMock(return_value=SendResult(success=True))
        for dest in ("ffffffff", "00000000", "12345678", "bad"):
            assert not (await svc.send_discovery_request(dest, "nodeinfo")).success
        assert not (await svc.send_discovery_request("87654321", "bad")).success
        assert (await svc.send_discovery_request("!87654321", "nodeinfo")).success
        assert not (await svc.send_discovery_request("87654321", "position")).success
        svc._send_built_packet.assert_awaited_once()
        assert builder.build_discovery_request.call_args.args[1] == 0x87654321
    asyncio.run(run())
