"""Bounded local RF observation history, separate from the packet database."""
from __future__ import annotations

import sqlite3
from contextlib import closing
from datetime import datetime, timedelta, timezone
from pathlib import Path

HISTORY_PATH = Path("data/axon-rf-history.sqlite3")
RETENTION_DAYS = 30
SCHEMA = """
CREATE TABLE IF NOT EXISTS rf_observations (
    id INTEGER PRIMARY KEY,
    observed_from TEXT NOT NULL,
    observed_to TEXT NOT NULL,
    mode TEXT NOT NULL,
    if_chain INTEGER NOT NULL,
    frequency_hz INTEGER NOT NULL,
    bandwidth_khz INTEGER,
    spreading_factor INTEGER,
    sync_word INTEGER,
    preset TEXT,
    packets INTEGER NOT NULL,
    last_rx TEXT,
    strongest_rssi REAL,
    crc_bad INTEGER,
    no_crc INTEGER
);
CREATE INDEX IF NOT EXISTS rf_observations_time ON rf_observations(observed_to);
CREATE INDEX IF NOT EXISTS rf_observations_frequency ON rf_observations(frequency_hz, observed_to);
"""
FIELDS = ("observed_from", "observed_to", "mode", "if_chain", "frequency_hz",
          "bandwidth_khz", "spreading_factor", "sync_word", "preset", "packets",
          "last_rx", "strongest_rssi", "crc_bad", "no_crc")


def write_observations(rows, path=HISTORY_PATH):
    """One short transaction per observation window; no payloads or keys."""
    if not rows:
        return
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(path, timeout=2)) as db, db:
        db.executescript(SCHEMA)
        db.executemany(
            f"INSERT INTO rf_observations ({','.join(FIELDS)}) VALUES ({','.join('?' for _ in FIELDS)})",
            [tuple(row.get(field) for field in FIELDS) for row in rows],
        )
        cutoff = (datetime.now(timezone.utc) - timedelta(days=RETENTION_DAYS)).isoformat()
        db.execute("DELETE FROM rf_observations WHERE observed_to < ?", (cutoff,))


class LiveRFHistory:
    """Store per-IF deltas once per minute and at orderly shutdown/restart."""

    def __init__(self, path=HISTORY_PATH, interval=60):
        self.path = path
        self.interval = interval
        self.previous = None
        self.since = None
        self.tick = None

    def reset(self, snapshot, now, monotonic):
        self.previous = snapshot
        self.since = now
        self.tick = monotonic

    def sample(self, snapshot, now, monotonic, force=False):
        if not snapshot.get("started"):
            return
        if self.previous is None:
            self.reset(snapshot, now, monotonic)
            return
        if monotonic <= self.tick or (not force and monotonic - self.tick < self.interval):
            return
        prior = {ch["if_chain"]: ch for ch in self.previous.get("channels", [])}
        rows = []
        for ch in snapshot.get("channels", []):
            if not ch.get("enabled"):
                continue
            old = prior.get(ch["if_chain"], {})
            # A changed plan or reset requires a fresh baseline, not a false delta.
            if any(ch.get(k) != old.get(k) for k in ("frequency_hz", "bandwidth_khz", "spreading_factor")):
                continue
            count = ch.get("packets", 0) - old.get("packets", 0)
            if count < 0:
                continue
            rows.append(dict(
                observed_from=self.since.isoformat(), observed_to=now.isoformat(), mode="live",
                if_chain=ch["if_chain"], frequency_hz=ch["frequency_hz"],
                bandwidth_khz=ch.get("bandwidth_khz"), spreading_factor=ch.get("spreading_factor"),
                sync_word=(0x34 if ch["if_chain"] < 8 and snapshot.get("dual_sync")
                           else snapshot.get("service_syncword")),
                packets=count, last_rx=ch.get("last_rx") if count else None,
            ))
        write_observations(rows, self.path)
        self.reset(snapshot, now, monotonic)
