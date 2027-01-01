"""Existing discovery endpoint remains admin-only and exposes correlated status."""
from unittest.mock import AsyncMock, Mock

from fastapi import FastAPI
from fastapi.testclient import TestClient

from src.api.routes import messages
from src.api.auth.dependencies import require_admin
from src.transmit.tx_service import SendResult


def test_discovery_routes(monkeypatch):
    svc = Mock()
    svc.send_discovery_request = AsyncMock(return_value=SendResult(
        True, packet_id="12345678", status="pending", airtime_ms=438))
    svc.discovery_exchanges.status.return_value = {
        "packet_id": "12345678", "kind": "nodeinfo", "status": "response_received",
        "destination": "87654321", "metadata_accepted": True, "error": "",
    }
    monkeypatch.setattr(messages, "_tx_service", svc)
    app = FastAPI()
    app.include_router(messages.router)
    with TestClient(app) as client:
        url = "/api/messages/discovery/87654321/nodeinfo"
        status_url = "/api/messages/discovery/status/12345678"
        assert client.post(url).status_code == 401
        assert client.get(status_url).status_code == 401
        svc.send_discovery_request.assert_not_called()
        app.dependency_overrides[require_admin] = lambda: None
        response = client.post(url + "?channel=1&hop_limit=0")
        assert response.status_code == 200 and response.json()["status"] == "pending"
        svc.send_discovery_request.assert_awaited_once_with("87654321", "nodeinfo", 1, 0)
        assert client.get(status_url).json()["status"] == "response_received"
        svc.discovery_exchanges.status.return_value = None
        assert client.get(status_url).status_code == 404
        assert client.post("/api/messages/discovery/87654321/unknown").status_code == 400
        # Older callers retain the primary-channel/default-hop endpoint.
        assert client.post(url).json()["success"]
        svc.send_discovery_request.assert_awaited_with("87654321", "nodeinfo", 0, None)
