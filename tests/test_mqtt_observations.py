"""MQTT history and local roster use real SQLite, without RF/PKI side effects."""
import sqlite3
import unittest
from datetime import datetime, timedelta, timezone

from src.models.node import Node
from src.models.packet import Packet, PacketType, Protocol
from src.storage.database import SCHEMA_SQL
from src.storage.node_repository import NodeRepository
from src.storage.packet_repository import PacketRepository


class Cursor:
    def __init__(self, cursor):
        self.cursor = cursor
        self.rowcount = cursor.rowcount

    async def close(self):
        self.cursor.close()


class LocalDB:
    def __init__(self):
        self.conn = sqlite3.connect(":memory:")
        self.conn.row_factory = sqlite3.Row
        self.conn.executescript(SCHEMA_SQL)
        self.conn.execute("ALTER TABLE nodes ADD COLUMN public_key TEXT")

    async def execute(self, query, params=()):
        return Cursor(self.conn.execute(query, params))

    async def commit(self):
        self.conn.commit()

    async def fetch_one(self, query, params=()):
        row = self.conn.execute(query, params).fetchone()
        return dict(row) if row is not None else None

    async def fetch_all(self, query, params=()):
        return [dict(row) for row in self.conn.execute(query, params).fetchall()]


class MqttObservationsTest(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.db = LocalDB()
        self.packets = PacketRepository(self.db)
        self.nodes = NodeRepository(self.db)
        self.now = datetime.now(timezone.utc)

    def packet(self, packet_id="12345678", source="mqtt"):
        return Packet(packet_id, "f9941b34", "ffffffff", Protocol.MESHTASTIC,
                      PacketType.POSITION, decoded_payload={"latitude": 1.0, "longitude": 2.0},
                      decrypted=True, via_mqtt=source == "mqtt", capture_source=source,
                      timestamp=self.now)

    async def test_mqtt_observation_is_unique_and_keeps_rf_copy(self):
        packet = self.packet()
        self.assertTrue(await self.packets.insert_mqtt_once(packet))
        self.assertFalse(await self.packets.insert_mqtt_once(packet))
        await self.packets.insert(self.packet(source="concentrator"))
        rows = await self.db.fetch_all("SELECT capture_source, via_mqtt, rssi, snr FROM packets ORDER BY id")
        self.assertEqual(len(rows), 2)
        self.assertEqual(rows[0], {"capture_source": "mqtt", "via_mqtt": 1, "rssi": None, "snr": None})
        self.assertEqual(rows[1]["capture_source"], "concentrator")

    async def test_topic_tracks_representative_packet_and_never_carries_over_to_rf(self):
        p = self.packet()
        p.mqtt_topic = "msh/UA_433/2/e/LongFast/!12345678"
        await self.packets.insert_mqtt_once(p)
        self.assertEqual((await self.packets.get_recent())[0].mqtt_topic, p.mqtt_topic)
        origin = await self.nodes.get_latest_packet_origin(p.source_id)
        self.assertEqual(origin, {"latest_capture_source": "mqtt", "latest_mqtt_topic": p.mqtt_topic})
        rf = self.packet("87654321", source="concentrator")
        rf.timestamp += timedelta(seconds=1)
        rf.mqtt_topic = p.mqtt_topic
        await self.packets.insert(rf)
        origin = await self.nodes.get_latest_packet_origin(p.source_id)
        self.assertEqual(origin, {"latest_capture_source": "concentrator", "latest_mqtt_topic": None})
        self.assertIsNone((await self.packets.get_recent())[0].mqtt_topic)

    async def test_topic_backfills_local_delivery_without_overwriting_or_duplicating(self):
        p = self.packet()
        self.assertTrue(await self.packets.insert_mqtt_once(p))
        self.assertIsNone((await self.nodes.get_latest_packet_origin(p.source_id))["latest_mqtt_topic"])
        p.mqtt_topic = "msh/EU_868/LT/2/e/Family/!12345678"
        self.assertFalse(await self.packets.insert_mqtt_once(p))
        first = p.mqtt_topic
        p.mqtt_topic = "msh/EU_868/2/e/Family/!87654321"
        self.assertFalse(await self.packets.insert_mqtt_once(p))
        rows = await self.packets.get_recent()
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0].mqtt_topic, first)
        self.assertEqual(rows[0].timestamp, self.now)

    async def test_mqtt_nodeinfo_position_and_map_coordinates(self):
        await self.packets.insert_mqtt_once(self.packet())
        await self.nodes.upsert_mqtt(Node("f9941b34", long_name="Online node", public_key="not-trusted"))
        await self.nodes.upsert_mqtt(Node("f9941b34", latitude=48.2, longitude=25.5))
        n = await self.nodes.get_by_id("f9941b34")
        self.assertEqual(n.long_name, "Online node")
        self.assertEqual((n.latitude, n.longitude), (48.2, 25.5))
        self.assertIsNone(n.public_key)
        self.assertEqual(n.packet_count, 2)
        mapped = await self.nodes.get_all_with_signal()
        self.assertEqual(mapped[0]["latest_capture_source"], "mqtt")
        self.assertIsNone(mapped[0]["latest_rssi"])
        self.assertTrue(mapped[0]["has_position"])
        await self.nodes.upsert_mqtt(Node("f9941b34", latitude=48.3, longitude=25.6))
        self.assertEqual((await self.nodes.get_by_id("f9941b34")).latitude, 48.3)

    async def test_rf_identity_and_coordinates_take_precedence(self):
        await self.packets.insert(self.packet(source="concentrator"))
        await self.nodes.upsert(Node("f9941b34", long_name="RF node", latitude=48.1,
                                    longitude=25.1, public_key="rf-key"))
        await self.nodes.upsert_mqtt(Node("f9941b34", long_name="Online rename",
                                        latitude=48.5, longitude=25.8, public_key="mqtt-key",
                                        last_heard=self.now + timedelta(seconds=5)))
        n = await self.nodes.get_by_id("f9941b34")
        self.assertEqual((n.long_name, n.latitude, n.longitude, n.public_key),
                         ("RF node", 48.1, 25.1, "rf-key"))

    async def test_mqtt_fills_missing_coordinates_of_rf_node(self):
        await self.packets.insert(self.packet(source="concentrator"))
        await self.nodes.upsert(Node("f9941b34", long_name="RF node"))
        await self.nodes.upsert_mqtt(Node("f9941b34", latitude=48.2, longitude=25.5))
        n = await self.nodes.get_by_id("f9941b34")
        self.assertEqual((n.latitude, n.longitude), (48.2, 25.5))
        self.assertEqual(n.long_name, "RF node")

    async def test_invalid_or_partial_position_not_plotted(self):
        await self.nodes.upsert_mqtt(Node("f9941b34", latitude=99, longitude=25))
        self.assertFalse((await self.nodes.get_by_id("f9941b34")).has_position)
        await self.nodes.upsert_mqtt(Node("f9941b34", latitude=48.2, longitude=25.5))
        await self.nodes.upsert_mqtt(Node("f9941b34", latitude=49.0))
        n = await self.nodes.get_by_id("f9941b34")
        self.assertEqual((n.latitude, n.longitude), (48.2, 25.5))

    async def test_reused_id_after_dedup_window_can_be_stored(self):
        p = self.packet()
        self.assertTrue(await self.packets.insert_mqtt_once(p))
        p.timestamp += timedelta(hours=2)
        self.assertTrue(await self.packets.insert_mqtt_once(p))

    async def observe_position(self, at, lat, lon, *, source="mqtt", via_mqtt=None,
                               packet_id="12345678", altitude=None):
        p = self.packet(packet_id, source)
        p.timestamp = at
        p.decoded_payload = {"latitude": lat, "longitude": lon, "altitude": altitude}
        if via_mqtt is not None:
            p.via_mqtt = via_mqtt
        await self.packets.insert(p)
        n = Node(p.source_id, latitude=lat, longitude=lon, altitude=altitude, last_heard=at)
        if p.via_mqtt or source == "mqtt":
            await self.nodes.upsert_mqtt(n)
        else:
            await self.nodes.upsert(n)
        return await self.nodes.get_by_id(p.source_id)

    async def test_rf_position_priority_expires_at_24_hours(self):
        rf_at = self.now - timedelta(days=1)
        await self.observe_position(rf_at, 54.0, 25.0, source="concentrator", altitude=150)
        n = await self.observe_position(self.now - timedelta(seconds=1), 48.0, 26.0)
        self.assertEqual((n.latitude, n.longitude, n.altitude), (54.0, 25.0, 150))
        n = await self.observe_position(self.now, 48.1, 26.1)
        self.assertEqual((n.latitude, n.longitude, n.altitude), (48.1, 26.1, None))
        n = await self.observe_position(self.now + timedelta(seconds=1), 48.2, 26.2)
        self.assertEqual((n.latitude, n.longitude), (48.2, 26.2))
        n = await self.observe_position(self.now - timedelta(seconds=2), 47.0, 24.0)
        self.assertEqual((n.latitude, n.longitude), (48.2, 26.2))
        n = await self.observe_position(self.now + timedelta(seconds=2), 54.1, 25.1,
                                        source="concentrator")
        self.assertEqual((n.latitude, n.longitude), (54.1, 25.1))
        n = await self.observe_position(self.now + timedelta(seconds=3), 48.3, 26.3)
        self.assertEqual((n.latitude, n.longitude), (54.1, 25.1))

    async def test_recent_non_position_rf_and_mqtt_echo_do_not_extend_priority(self):
        await self.observe_position(self.now - timedelta(days=2), 54.0, 25.0,
                                    source="concentrator")
        p = self.packet(source="concentrator")
        p.timestamp = self.now - timedelta(minutes=2)
        p.packet_type = PacketType.TELEMETRY
        await self.packets.insert(p)
        await self.nodes.upsert(Node(p.source_id, last_heard=p.timestamp))
        p.packet_type = PacketType.POSITION
        p.decoded_payload = {"latitude": 99, "longitude": 26}
        await self.packets.insert(p)
        n = await self.observe_position(self.now - timedelta(minutes=1), 48.1, 26.1,
                                        source="concentrator", via_mqtt=True)
        self.assertEqual((n.latitude, n.longitude), (48.1, 26.1))
        n = await self.observe_position(self.now, 48.2, 26.2)
        self.assertEqual((n.latitude, n.longitude), (48.2, 26.2))

    async def test_coordinator_routes_rf_mqtt_position_echo_through_freshness_policy(self):
        from src.config import AppConfig
        from src.coordinator import PipelineCoordinator

        coord = PipelineCoordinator(AppConfig())
        coord._node_repo = self.nodes
        coord._packet_repo = self.packets
        await self.observe_position(self.now, 54.0, 25.0, source="concentrator")
        p = self.packet("87654321", source="concentrator")
        p.timestamp = self.now + timedelta(minutes=1)
        p.via_mqtt = True
        p.decoded_payload = {"latitude": 48.0, "longitude": 26.0}
        before = await self.nodes.get_by_id(p.source_id)
        with self.assertNoLogs("src.coordinator", level="ERROR"):
            await coord._store_packet(p)
        n = await self.nodes.get_by_id(p.source_id)
        self.assertEqual(n.packet_count, before.packet_count + 1)
        self.assertEqual(n.last_heard, p.timestamp)
        self.assertEqual((n.latitude, n.longitude), (54.0, 25.0))
        self.assertNotIn(p.source_id, coord._last_node_update)

    async def test_coordinator_stores_rf_text_and_updates_roster(self):
        from src.config import AppConfig
        from src.coordinator import PipelineCoordinator

        coord = PipelineCoordinator(AppConfig())
        coord._node_repo = self.nodes
        coord._packet_repo = self.packets
        p = self.packet("87654321", source="concentrator")
        p.packet_type = PacketType.TEXT
        p.decoded_payload = {"text": "test"}
        with self.assertNoLogs("src.coordinator", level="ERROR"):
            await coord._store_packet(p)
        n = await self.nodes.get_by_id(p.source_id)
        self.assertIsNotNone(n)
        self.assertEqual(n.last_heard, p.timestamp)
        self.assertIn(p.source_id, coord._last_node_update)
