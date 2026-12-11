"""Durable, bounded replay admission shared by all Recovery transports."""
from __future__ import annotations

import sqlite3
import time
from pathlib import Path

from src.recovery_protocol import MAX_AGE, MAX_FUTURE, RecoveryPacket, RecoveryRejected


class RecoveryReplayLedger:
    def __init__(self, path: Path, capacity: int = 4096):
        if capacity < 1:
            raise ValueError("Invalid replay capacity")
        self.path = path
        self.capacity = capacity
        with sqlite3.connect(path) as db:
            db.execute("CREATE TABLE IF NOT EXISTS recovery_seen (source INTEGER, kind INTEGER, nonce BLOB, expires INTEGER NOT NULL, PRIMARY KEY(source, kind, nonce))")
            db.execute("CREATE TABLE IF NOT EXISTS recovery_clock (id INTEGER PRIMARY KEY CHECK(id=1), highwater INTEGER NOT NULL)")
            db.execute("INSERT OR IGNORE INTO recovery_clock VALUES (1, 0)")

    def admit(self, packet: RecoveryPacket, *, now: int | None = None) -> None:
        """Call only after AEAD authentication. Commit before any execution.

        A crash after admission may lose a response, but cannot repeat execution.
        Never evict unexpired entries to make room. Fail closed on clock rollback,
        database failure, or saturation. Use one persistent file per local identity.
        """
        current = int(time.time()) if now is None else now
        if not current - MAX_AGE <= packet.timestamp <= current + MAX_FUTURE:
            raise RecoveryRejected("Expired packet")
        try:
            with sqlite3.connect(self.path, timeout=5) as db:
                db.execute("BEGIN IMMEDIATE")
                highwater = db.execute("SELECT highwater FROM recovery_clock WHERE id=1").fetchone()[0]
                if current < highwater:
                    raise RecoveryRejected("Clock rollback")
                db.execute("UPDATE recovery_clock SET highwater=? WHERE id=1", (current,))
                db.execute("DELETE FROM recovery_seen WHERE expires < ?", (current,))
                if db.execute("SELECT COUNT(*) FROM recovery_seen").fetchone()[0] >= self.capacity:
                    raise RecoveryRejected("Replay ledger full")
                db.execute("INSERT INTO recovery_seen VALUES (?, ?, ?, ?)",
                           (packet.source, int(packet.kind), packet.nonce, packet.timestamp + MAX_AGE))
        except sqlite3.Error as exc:
            raise RecoveryRejected("Replay admission failed") from exc
