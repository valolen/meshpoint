import asyncio
import sqlite3
from unittest.mock import AsyncMock
from fastapi import FastAPI, Depends
from fastapi.testclient import TestClient
from src.api.auth.dependencies import require_auth
from src.api.routes import nodes
from src.models.node import Node
from src.storage.database import DatabaseManager
from src.storage.node_repository import NodeRepository
from tests.auth_test_helpers import override_as_admin, override_as_viewer


def test_favorites_migration_and_persistence(tmp_path):
    path = str(tmp_path / "legacy.db")
    with sqlite3.connect(path) as old:
        old.execute("""CREATE TABLE nodes (node_id TEXT PRIMARY KEY, long_name TEXT,
            short_name TEXT, hardware_model TEXT, firmware_version TEXT,
            protocol TEXT NOT NULL DEFAULT 'meshtastic', latitude REAL, longitude REAL,
            altitude REAL, last_heard TEXT NOT NULL, first_seen TEXT NOT NULL,
            packet_count INTEGER NOT NULL DEFAULT 0)""")
        old.execute("INSERT INTO nodes(node_id,last_heard,first_seen) VALUES(?,?,?)",
                    ("12345678", "2026-01-01T00:00:00+00:00", "2026-01-01T00:00:00+00:00"))
    async def run():
        db = DatabaseManager(path)
        await db.connect()
        repo = NodeRepository(db)
        assert not (await repo.get_by_id("12345678")).is_favorite
        assert await repo.set_favorite("12345678", True)
        assert not await repo.set_favorite("missing", True)
        await repo.upsert(Node("12345678", long_name="Updated"))
        await repo.upsert(Node("87654321", is_favorite=True))
        assert await repo.favorite_ids() == ["12345678"]
        assert (await repo.get_all_with_signal(1))[0]["is_favorite"] is True
        assert (await repo.get_all(1))[0].node_id == "12345678"
        await db.disconnect()
        await db.connect()
        assert await repo.favorite_ids() == ["12345678"]
        assert await repo.set_favorite("12345678", False)
        assert await repo.favorite_ids() == []
        await db.disconnect()
    asyncio.run(run())


def test_favorite_api_permissions_and_validation():
    app = FastAPI()
    app.include_router(nodes.router, dependencies=[Depends(require_auth)])
    repo = AsyncMock()
    repo.favorite_ids.return_value = ["12345678"]
    repo.set_favorite.return_value = True
    nodes.init_routes(repo, None)
    try:
        override_as_viewer(app)
        with TestClient(app) as client:
            assert client.get("/api/nodes/favorites").json() == {"favorites": ["12345678"]}
            assert client.put("/api/nodes/12345678/favorite", json={"is_favorite": True}).status_code == 403
            repo.set_favorite.assert_not_awaited()
        override_as_admin(app)
        with TestClient(app) as client:
            assert client.put("/api/nodes/12345678/favorite", json={"is_favorite": "true"}).status_code == 422
            assert client.put("/api/nodes/12345678/favorite", json={"is_favorite": True}).json() == {"node_id": "12345678", "is_favorite": True}
            repo.set_favorite.assert_awaited_once_with("12345678", True)
            repo.set_favorite.return_value = False
            assert client.put("/api/nodes/missing/favorite", json={"is_favorite": False}).status_code == 404
    finally:
        nodes.init_routes(None, None)
