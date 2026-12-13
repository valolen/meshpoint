from src.decode.lorawan import decode_header


def test_join_request():
    raw = bytes.fromhex("00 0807060504030201 1817161514131211 3412 00000000")
    h = decode_header(raw)
    assert h["frame_type"] == "join_request"
    assert h["join_eui"] == "0102030405060708"
    assert h["dev_eui"] == "1112131415161718"
    assert h["dev_nonce"] == 0x1234
    assert h["mic_verified"] is False


def test_data_frame():
    h = decode_header(bytes.fromhex("40 78563412 00 3412 01 aabb 00000000"))
    assert h["frame_type"] == "unconfirmed_up"
    assert h["dev_addr"] == "12345678"
    assert h["fcnt16"] == 0x1234
    assert h["fport"] == 1
    assert h["encrypted_payload_size"] == 2


def test_bad_header():
    for raw in (b"", b"\x00", b"\x41" + bytes(20), b"\x40" + bytes(4)):
        assert decode_header(raw)["frame_type"] == "unknown"


def test_invalid_fopts_length():
    assert decode_header(bytes.fromhex("40 78563412 0f 3412 00000000"))["frame_type"] == "unknown"


def test_join_accept_is_opaque():
    h = decode_header(b"\x20" + bytes(16))
    assert h == {"frame_type": "join_accept", "mic_verified": False}


def test_rejoin_request():
    h = decode_header(bytes.fromhex("c0 00 010203 0807060504030201 0100 00000000"))
    assert h["dev_eui"] == "0102030405060708"
    assert h["rejoin_type"] == 0


def test_store_frame_returns_local_dashboard_record():
    import asyncio
    from datetime import datetime, timezone
    from types import SimpleNamespace
    from src.storage.database import DatabaseManager
    from src.decode.lorawan import store_frame

    async def run():
        db = DatabaseManager(":memory:")
        await db.connect()
        try:
            raw = SimpleNamespace(payload=bytes.fromhex("40 78563412 00 3412 01 aabb 00000000"),
                timestamp=datetime.now(timezone.utc), if_chain=4,
                signal=SimpleNamespace(frequency_mhz=868.3, spreading_factor=12,
                    bandwidth_khz=125, coding_rate="4/5", rssi=-100, snr=-5))
            frame = await store_frame(db, raw)
            assert frame["id"] == 1 and frame["header"]["dev_addr"] == "12345678"
            assert frame["header"]["mic_verified"] is False
            assert frame["raw_hex"] == raw.payload.hex().upper()
            assert (await db.fetch_one("SELECT COUNT(*) AS n FROM lorawan_frames"))["n"] == 1
            assert (await db.fetch_one("SELECT COUNT(*) AS n FROM packets"))["n"] == 0
            assert (await db.fetch_one("SELECT COUNT(*) AS n FROM nodes"))["n"] == 0
        finally:
            await db.disconnect()
    asyncio.run(run())
