import sqlite3
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

from src.storage.rf_history import LiveRFHistory, write_observations


class TestRFHistory(unittest.TestCase):
    def test_live_deltas_and_scan_in_same_db(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "history.sqlite3"
            now = datetime.now(timezone.utc)
            history = LiveRFHistory(path, interval=60)
            def snapshot(count):
                return {"started": True, "dual_sync": False, "service_syncword": 0x2b,
                        "channels": [{"if_chain": 8, "frequency_hz": 868125000,
                                      "enabled": True, "bandwidth_khz": 250, "spreading_factor": 11,
                                      "packets": count, "last_rx": now.isoformat()}]}
            history.reset(snapshot(0), now, 0)
            history.sample(snapshot(2), now + timedelta(seconds=30), 30)
            self.assertFalse(path.exists())
            history.sample(snapshot(5), now + timedelta(seconds=60), 60)
            history.sample(snapshot(7), now + timedelta(seconds=120), 120)
            history.sample(snapshot(7), now + timedelta(seconds=135), 135, force=True)
            write_observations([dict(observed_from=now.isoformat(), observed_to=now.isoformat(),
                                     mode="scan", if_chain=8, frequency_hz=869525000,
                                     packets=3, preset="LONG_FAST")], path)
            with sqlite3.connect(path) as db:
                rows = db.execute("SELECT mode, packets, frequency_hz, last_rx FROM rf_observations ORDER BY id").fetchall()
            self.assertEqual([(r[0], r[1], r[2]) for r in rows],
                             [("live", 5, 868125000), ("live", 2, 868125000),
                              ("live", 0, 868125000), ("scan", 3, 869525000)])
            self.assertIsNone(rows[2][3])
            from src.cli.axon_rf_report import summarize
            summary = summarize(path)
            self.assertEqual(summary[0]['packets'], 7)
            self.assertEqual(summary[0]['windows'], 3)
            self.assertEqual(summary[0]['seconds'], 135.0)
            self.assertEqual(summary[1]['mode'], 'scan')

    def test_retention(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "history.sqlite3"
            past = (datetime.now(timezone.utc) - timedelta(days=31)).isoformat()
            write_observations([dict(observed_from=past, observed_to=past, mode="scan",
                                     if_chain=8, frequency_hz=868125000, packets=0)], path)
            with sqlite3.connect(path) as db:
                self.assertEqual(db.execute("SELECT count(*) FROM rf_observations").fetchone()[0], 0)
