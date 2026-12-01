import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

from src.transmit.tx_service import TxService, SendResult


def test_private_reply_channel_selection():
    key = b"private-key-1234"
    tx = SimpleNamespace(_crypto=SimpleNamespace(
        _keys={"Family": key, "Other": b"other"},
        compute_channel_hash=lambda name, key: 157))
    resolve = TxService._private_trace_reply_channel
    assert resolve(tx, SimpleNamespace(remote_channel_name="Family"), 157, key) == 1
    assert resolve(tx, SimpleNamespace(remote_channel_name="Other"), 157, key) is None
    assert resolve(tx, SimpleNamespace(), 158, key) is None
    tx._crypto._keys["Duplicate"] = key
    assert resolve(tx, SimpleNamespace(), 157, key) is None


def test_reply_publishes_same_frame_and_packet_id():
    async def run():
        for rf_ok, mqtt_ok in [(True, True), (False, True), (False, False)]:
            tx = MagicMock()
            tx.meshtastic_enabled = True
            tx._source_node_id = 123
            tx._config.hop_limit = 3
            tx._next_packet_id.return_value = 99
            tx._resolve_channel_by_hash.return_value = (157, b"private-key-1234")
            tx._recipient_pubkey_for_reply.return_value = None
            tx._reply_hop_fields.return_value = (2, 2)
            tx._build_traceroute_reply_data.return_value = ([], [], [], [])
            tx._get_builder.return_value.build_traceroute_reply.return_value = b"frame"
            tx._private_trace_reply_channel.return_value = 1
            tx._send_built_packet = AsyncMock(return_value=SendResult(
                success=rf_ok, protocol="meshtastic", packet_id="00000063"))
            tx._mqtt_trace_publish.return_value = mqtt_ok
            original = SimpleNamespace(source_id="000001c8", packet_id="0000002a",
                                       channel_hash=157, signal=None)
            result = await TxService.send_traceroute_reply(tx, original)
            assert result.success == (rf_ok or mqtt_ok)
            assert result.packet_id == "00000063"
            tx._mqtt_trace_publish.assert_called_once_with(b"frame", 1)
            assert tx._get_builder.return_value.build_traceroute_reply.call_args.kwargs["request_id"] == 42
    asyncio.run(run())
