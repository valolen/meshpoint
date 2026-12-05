"""Native Meshtastic consent bit: wire format, persistence and live readback."""
from unittest.mock import Mock, patch

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from meshtastic.protobuf.mesh_pb2 import Data

from src.api.routes import config_routes
from src.config import AppConfig, TransmitConfig, _merge_dataclass
from src.decode.crypto_service import CryptoService
from src.transmit.meshtastic_builder import MeshtasticPacketBuilder
from src.transmit.tx_service import TxService
from tests.auth_test_helpers import override_as_admin

SRC, DST, PID = 0x12345678, 0x87654321, 42
KEY = b"test-private-key"


@pytest.mark.parametrize("enabled", [False, True])
def test_all_native_builders_emit_standard_bitfield(enabled):
    crypto = CryptoService()
    b = MeshtasticPacketBuilder(crypto, ok_to_mqtt=enabled)
    common = dict(source_id=SRC, packet_id=PID, channel_key=KEY, channel_hash=8)
    cases = [
        (b.build_text_message("hello", DST, **common), 1, False, 0),
        (b.build_nodeinfo(long_name="Test", short_name="T", **common), 4, False, 0),
        (b.build_position(latitude=40, longitude=-74, **common), 3, False, 0),
        (b.build_telemetry(**common), 67, False, 0),
        (b.build_telemetry_reply(dest=DST, request_id=5, **common), 67, False, 5),
        (b.build_routing_ack(dest=DST, request_id=5, **common), 5, False, 5),
        (b.build_traceroute_request(dest=DST, **common), 70, True, 0),
        (b.build_traceroute_reply(dest=DST, route_nodes=[], request_id=5, **common), 70, False, 5),
        (b.build_discovery_request(dest=DST, kind="position", hop_limit=3, **common), 3, True, 0),
        (b.build_discovery_request(dest=DST, kind="nodeinfo", hop_limit=3, **common), 4, True, 0),
    ]
    for frame, port, want_response, request_id in cases:
        assert frame is not None
        data = Data.FromString(crypto.decrypt_meshtastic(frame[16:], PID, SRC, key=KEY))
        assert data.portnum == port
        assert data.HasField("bitfield")
        assert data.bitfield == (int(enabled) | (int(want_response) << 1))
        assert data.want_response == want_response
        assert data.request_id == request_id
        assert not frame[12] & 0x10


def test_builder_reads_changed_config_without_restart():
    cfg = TransmitConfig(enabled=True, node_id=SRC)
    tx = TxService(wrapper=Mock(), crypto=CryptoService(), transmit_config=cfg,
                   persist_derived_node_id=False)
    b = tx._get_builder()
    assert Data.FromString(b._serialize_data(1, b"hi")).bitfield == 0
    cfg.config_ok_to_mqtt = True
    assert tx._get_builder() is b
    assert Data.FromString(b._serialize_data(1, b"hi")).bitfield == 1
    cfg.config_ok_to_mqtt = False
    assert Data.FromString(tx._get_builder()._serialize_data(1, b"hi")).bitfield == 0


def test_yaml_consent_only_accepts_actual_boolean_true():
    cfg = TransmitConfig()
    assert cfg.config_ok_to_mqtt is False
    for value in ("true", "false", 1, None, False, True):
        _merge_dataclass(cfg, {"config_ok_to_mqtt": value})
        assert cfg.config_ok_to_mqtt is (value is True)


def test_api_saves_and_reports_consent_independently():
    cfg = AppConfig()
    app = FastAPI()
    app.include_router(config_routes.router)
    override_as_admin(app)
    config_routes.init_routes(cfg)
    try:
        client = TestClient(app)
        with patch.object(config_routes, "save_section_to_yaml") as save:
            for enabled in (True, False):
                res = client.put("/api/config/transmit", json={"config_ok_to_mqtt": enabled})
                assert res.status_code == 200
                assert res.json()["restart_required"] is False
                save.assert_called_with("transmit", {"config_ok_to_mqtt": enabled})
                assert cfg.transmit.config_ok_to_mqtt is enabled
                assert not cfg.mqtt.enabled
            assert client.put("/api/config/transmit", json={"config_ok_to_mqtt": "true"}).status_code == 422
        with patch.object(config_routes, "save_section_to_yaml", side_effect=PermissionError("read only")):
            assert client.put("/api/config/transmit", json={"config_ok_to_mqtt": True}).status_code == 403
            assert cfg.transmit.config_ok_to_mqtt is False
    finally:
        config_routes.init_routes(None)
