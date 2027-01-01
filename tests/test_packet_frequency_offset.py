"""AXON local diagnostics, based on parheliatech c3ab787 / 2273ee9."""
import asyncio
import sqlite3
from unittest.mock import MagicMock

from src.capture.concentrator_source import ConcentratorCaptureSource
from src.decode.lorawan import store_frame
from src.hal.sx1302_wrapper import BW_250KHZ, MOD_LORA, STAT_CRC_OK, SX1302Wrapper
from src.models.packet import Packet, PacketType, Protocol, RawCapture
from src.models.signal import SignalMetrics
from src.storage.database import DatabaseManager, SCHEMA_SQL
from src.storage.packet_repository import PacketRepository
from src.api.routes import packets as packet_routes


def test_hal_and_capture_keep_signed_offset():
    async def run():
        wrapper = SX1302Wrapper()
        wrapper._lib = MagicMock()
        wrapper._started = True

        def fill(_count, array):
            for i, offset in enumerate((1234, -4321, 0, 789)):
                pkt = array[i]
                pkt.size = 16
                pkt.status = STAT_CRC_OK
                pkt.modulation = MOD_LORA if i < 3 else 0x20
                pkt.freq_offset = offset
                pkt.freq_hz = 869525000
                pkt.datarate = 11
                pkt.bandwidth = BW_250KHZ
                pkt.if_chain = 8
                pkt.coderate = 1
            return 4

        wrapper._lib.lgw_receive.side_effect = fill
        frames = wrapper.receive()
        assert [p.freq_offset_hz for p in frames] == [1234, -4321, 0, None]
        source = ConcentratorCaptureSource()
        source._wrapper = MagicMock()
        source._wrapper.multi_sf_public = False
        source._running = True
        source._poll_interval = 0

        def poll():
            source._running = False
            return frames

        source._wrapper.receive.side_effect = poll
        captures = [raw async for raw in source.packets()]
        assert [raw.signal.frequency_offset_hz for raw in captures] == [1234, -4321, 0, None]

    asyncio.run(run())


def test_offset_roundtrip_and_legacy_migration(tmp_path):
    path = tmp_path / "old.db"
    with sqlite3.connect(path) as old:
        old.executescript(SCHEMA_SQL.replace("    frequency_offset_hz INTEGER,\n", ""))
        old.execute("""INSERT INTO packets
            (packet_id, source_id, destination_id, protocol, packet_type,
             capture_source, rssi, timestamp)
            VALUES ('old','node','ffffffff','meshtastic','text','concentrator',-80,
                    '2026-01-01T00:00:00+00:00')""")
        old.execute("""INSERT INTO lorawan_frames
            (timestamp, frame_type, header_json, payload)
            VALUES ('2026-01-01T00:00:00+00:00','unknown','{}',X'00')""")

    async def run():
        db = DatabaseManager(str(path))
        await db.connect()
        try:
            repo = PacketRepository(db)
            sig = SignalMetrics(869.525, 11, 250, rssi=-100, frequency_offset_hz=0)
            packet = Packet("new", "node", "ffffffff", Protocol.MESHTASTIC, PacketType.TEXT,
                            signal=sig, capture_source="concentrator")
            assert "frequency_offset_hz" not in sig.to_dict()
            assert "frequency_offset_hz" not in packet.to_dict()["signal"]
            await repo.insert(packet)
            assert packet.to_local_dict()["signal"]["frequency_offset_hz"] == 0
            sig.frequency_offset_hz = -2500
            packet.capture_source = "mqtt"
            packet.packet_id = "mqtt"
            await repo.insert_mqtt_once(packet)
            packet_routes.init_routes(repo)
            rows = {p["packet_id"]: p for p in await packet_routes.list_packets(20)}
            assert rows["new"]["signal"]["frequency_offset_hz"] == 0
            assert "frequency_offset_hz" not in rows["old"]["signal"]
            assert "frequency_offset_hz" not in rows["mqtt"]["signal"]
            raw = RawCapture(b"\x20" + bytes(16), sig, "concentrator", if_chain=4)
            frame = await store_frame(db, raw)
            assert frame["frequency_offset_hz"] == -2500
            assert (await db.fetch_one("SELECT frequency_offset_hz FROM lorawan_frames WHERE id=1"))["frequency_offset_hz"] is None
            assert (await db.fetch_one("SELECT frequency_offset_hz FROM lorawan_frames WHERE id=2"))["frequency_offset_hz"] == -2500
        finally:
            await db.disconnect()
        # A second open must not re-add either column.
        await db.connect()
        await db.disconnect()

    asyncio.run(run())
