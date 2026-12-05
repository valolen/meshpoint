from unittest.mock import patch
from fastapi import FastAPI
from fastapi.testclient import TestClient
from src.api.routes import config_routes
from src.config import AppConfig, _merge_dataclass
from tests.auth_test_helpers import override_as_admin, override_as_viewer


def test_display_settings():
    cfg = AppConfig()
    app = FastAPI()
    app.include_router(config_routes.router)
    override_as_admin(app)
    previous = config_routes._config
    config_routes._config = cfg
    try:
        client = TestClient(app)
        url = "/api/config/display"
        assert client.get(url).json() == {"sidebar_custom_text": "", "temperature_unit": "celsius", "distance_unit": "metric"}
        with patch.object(config_routes, "save_section_to_yaml") as save:
            result = client.put(url, json={"sidebar_custom_text": " AXON ", "distance_unit": "imperial"})
            assert result.status_code == 200
            assert not result.json()["restart_required"]
            save.assert_called_once_with("dashboard", {"sidebar_custom_text": "AXON", "distance_unit": "imperial"})
            assert client.get(url).json()["sidebar_custom_text"] == "AXON"
            assert cfg.dashboard.temperature_unit == "celsius"
            for bad in ({"sidebar_custom_text": "bad\nline"}, {"sidebar_custom_text": "x"*65}, {"temperature_unit": "kelvin"}, {"map_tile_url": "x"}):
                assert client.put(url, json=bad).status_code == 422
            assert client.put(url, json={"sidebar_custom_text": ""}).status_code == 200
        with patch.object(config_routes, "save_section_to_yaml", side_effect=OSError("disk")):
            assert client.put(url, json={"distance_unit": "metric"}).status_code == 500
            assert cfg.dashboard.distance_unit == "imperial"
        override_as_viewer(app)
        assert client.get(url).status_code == 200
        assert client.put(url, json={"distance_unit": "metric"}).status_code == 403
    finally:
        config_routes._config = previous


def test_yaml_display_settings():
    cfg = AppConfig()
    _merge_dataclass(cfg.dashboard, {"sidebar_custom_text": " AXON ", "temperature_unit": "fahrenheit", "distance_unit": "imperial"})
    assert cfg.dashboard.sidebar_custom_text == "AXON"
    assert cfg.dashboard.temperature_unit == "fahrenheit"
    assert cfg.dashboard.distance_unit == "imperial"
