"""Persistent conservative airtime reservation for the proposed Recovery subband.

Not connected to live TX. Requires exclusive accounting of all transmissions
in the relevant subband, trustworthy wall clock, and verified legal parameters.
"""
import sqlite3
import time
from pathlib import Path

WINDOW_SECONDS = 3600
BUDGET_MS = 36000


class RecoveryDutyRejected(RuntimeError):
    pass


class RecoveryDutyLedger:
    def __init__(self, path: Path):
        self.path = path
        with sqlite3.connect(path) as db:
            db.execute("CREATE TABLE IF NOT EXISTS recovery_airtime (stamp INTEGER NOT NULL, airtime_ms INTEGER NOT NULL)")
            db.execute("CREATE TABLE IF NOT EXISTS recovery_duty_clock (id INTEGER PRIMARY KEY CHECK(id=1), highwater INTEGER NOT NULL)")
            db.execute("INSERT OR IGNORE INTO recovery_duty_clock VALUES (1, 0)")

    def reserve(self, airtime_ms: int, *, now: int | None = None) -> None:
        """Reserve before sending; never refund an uncertain or failed TX."""
        if type(airtime_ms) is not int or not 0 < airtime_ms <= BUDGET_MS:
            raise RecoveryDutyRejected("Invalid airtime")
        current = int(time.time()) if now is None else now
        try:
            with sqlite3.connect(self.path, timeout=5) as db:
                db.execute("BEGIN IMMEDIATE")
                highwater = db.execute("SELECT highwater FROM recovery_duty_clock WHERE id=1").fetchone()[0]
                if current < highwater:
                    raise RecoveryDutyRejected("Clock rollback")
                db.execute("UPDATE recovery_duty_clock SET highwater=? WHERE id=1", (current,))
                db.execute("DELETE FROM recovery_airtime WHERE stamp < ?", (current-WINDOW_SECONDS,))
                used = db.execute("SELECT COALESCE(SUM(airtime_ms),0) FROM recovery_airtime").fetchone()[0]
                if used + airtime_ms > BUDGET_MS:
                    raise RecoveryDutyRejected("Recovery airtime exhausted")
                db.execute("INSERT INTO recovery_airtime VALUES (?, ?)", (current, airtime_ms))
        except sqlite3.Error as exc:
            raise RecoveryDutyRejected("Airtime reservation failed") from exc

    def remaining_ms(self, *, now=None):
        current = int(time.time()) if now is None else now
        with sqlite3.connect(self.path, timeout=5) as db:
            highwater = db.execute("SELECT highwater FROM recovery_duty_clock WHERE id=1").fetchone()[0]
            if current < highwater:
                raise RecoveryDutyRejected("Clock rollback")
            used = db.execute("SELECT COALESCE(SUM(airtime_ms),0) FROM recovery_airtime WHERE stamp >= ?", (current-WINDOW_SECONDS,)).fetchone()[0]
            return max(0, BUDGET_MS-used)
