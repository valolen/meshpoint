"""Native Ignore MQTT policy at capture and broker ingress."""
import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from src.api.routes import config_routes
from src.config import AppConfig, TransmitConfig, _merge_dataclass
from src.coordinator import PipelineCoordinator
from src.models.packet import Packet, PacketType, Protocol
from tests.auth_test_helpers import override_as_admin
from tests.test_mqtt_trace_bridge_dedup import publisher, packet, deliver


@pytest.mark.parametrize("enabled,via_mqtt,protocol,blocked", [
    (True, True, Protocol.MESHTASTIC, True),
    (True, False, Protocol.MESHTASTIC, False),
    (False, True, Protocol.MESHTASTIC, False),
    (True, True, Protocol.MESHCORE, False),
])
def test_capture_policy(enabled, via_mqtt, protocol, blocked):
    async def run():
        cfg = AppConfig()
        cfg.transmit.ignore_mqtt = enabled
        p = Packet("00000001", "12345678", "ffffffff", protocol,
                   PacketType.TEXT, via_mqtt=via_mqtt, decrypted=True)
        raw = SimpleNamespace(protocol_hint=protocol, capture_source="concentrator",
                              meshtastic_api_packet=None, payload=b"frame", signal=None,
                              pre_decoded=None)
        coord = Mock()
        coord._config = cfg
        coord._is_meshcore_usb_capture.return_value = False
        coord._router.decode.return_value = p
        coord.is_active_radio_packet.return_value = True
        coord._store_packet = AsyncMock()
        coord._relay.process_packet = AsyncMock()
        await PipelineCoordinator._process_capture(coord, raw)
        assert coord._store_packet.await_count == int(not blocked)
        assert coord._notify_callbacks.call_count == int(not blocked)
        assert coord._relay.process_packet.await_count == int(not blocked)
        assert coord._publish_mqtt.call_count == int(not blocked)
        assert coord._record_stats.call_count == int(not blocked)
    asyncio.run(run())


def test_direct_mqtt_ingress_blocked_and_uplink_still_available():
    async def run():
        pub = publisher()
        cfg = TransmitConfig(ignore_mqtt=True)
        pub._ignore_mqtt = lambda: cfg.ignore_mqtt
        p = packet()
        deliver(pub, p)
        assert not pub._trace_bridge_seen
        assert pub._downlink_pending == 0
        # Ignore MQTT must not change outgoing publication policy.
        assert pub.publish(packet(pid=100)) is True
        cfg.ignore_mqtt = False
        deliver(pub, p)
        await asyncio.sleep(0)
        pub._downlink_local.assert_awaited_once()
    asyncio.run(run())


def test_pending_mqtt_task_rechecks_policy():
    async def run():
        for dest in (0x11223344, 0x87654321):
            pub = publisher()
            cfg = TransmitConfig()
            pub._ignore_mqtt = lambda: cfg.ignore_mqtt
            deliver(pub, packet(destination=dest))
            assert pub._downlink_pending == 1
            cfg.ignore_mqtt = True
            await asyncio.sleep(0)
            pub._downlink_local.assert_not_awaited()
            pub._downlink_tx.send_mqtt_downlink.assert_not_awaited()
            assert pub._downlink_pending == 0
    asyncio.run(run())


def test_local_delivery_defense_in_depth():
    async def run():
        coord = Mock()
        coord._config = AppConfig()
        coord._config.transmit.ignore_mqtt = True
        await PipelineCoordinator.receive_mqtt_local(coord, b"", "Test", None)
        coord._router.meshtastic_decoder.decode.assert_not_called()
        coord._notify_callbacks.assert_not_called()
    asyncio.run(run())


def test_ignore_mqtt_config_is_independent_and_persisted():
    cfg = AppConfig()
    assert cfg.transmit.ignore_mqtt is False
    _merge_dataclass(cfg.transmit, {"ignore_mqtt": "true"})
    assert cfg.transmit.ignore_mqtt is False
    app = FastAPI()
    app.include_router(config_routes.router)
    override_as_admin(app)
    config_routes.init_routes(cfg)
    try:
        client = TestClient(app)
        with patch.object(config_routes, "save_section_to_yaml") as save:
            for enabled in (True, False):
                res = client.put("/api/config/transmit", json={"ignore_mqtt": enabled})
                assert res.status_code == 200
                assert not res.json()["restart_required"]
                save.assert_called_with("transmit", {"ignore_mqtt": enabled})
                assert cfg.transmit.ignore_mqtt is enabled
                assert not cfg.transmit.config_ok_to_mqtt
                assert not cfg.mqtt.enabled
            assert client.put("/api/config/transmit", json={"ignore_mqtt": "true"}).status_code == 422
        with patch.object(config_routes, "save_section_to_yaml", side_effect=PermissionError("read only")):
            assert client.put("/api/config/transmit", json={"ignore_mqtt": True}).status_code == 403
            assert cfg.transmit.ignore_mqtt is False
    finally:
        config_routes.init_routes(None)
