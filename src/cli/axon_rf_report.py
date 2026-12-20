"""Read-only summary of local RF observations, grouped by modem and frequency."""
from __future__ import annotations

import argparse
import sqlite3
from contextlib import closing
from datetime import datetime, timedelta, timezone
from pathlib import Path

from src.storage.rf_history import HISTORY_PATH


def summarize(path=HISTORY_PATH, hours=24):
    path = Path(path)
    if not path.exists():
        return []
    cutoff = (datetime.now(timezone.utc) - timedelta(hours=hours)).isoformat()
    with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)) as db:
        db.row_factory = sqlite3.Row
        return [dict(row) for row in db.execute("""
            SELECT mode, if_chain, frequency_hz, bandwidth_khz, spreading_factor, sync_word, preset,
                   count(*) AS windows, sum(packets) AS packets,
                   round(sum((julianday(observed_to)-julianday(observed_from))*86400), 1) AS seconds,
                   max(last_rx) AS last_rx, max(strongest_rssi) AS strongest_rssi
            FROM rf_observations WHERE observed_to >= ?
            GROUP BY mode, if_chain, frequency_hz, bandwidth_khz, spreading_factor, sync_word, preset
            ORDER BY packets DESC, frequency_hz
        """, (cutoff,))]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--hours", type=int, default=24)
    args = parser.parse_args()
    if not 1 <= args.hours <= 720:
        parser.error("--hours must be between 1 and 720")
    rows = summarize(hours=args.hours)
    print("Mode  IF  MHz       BW    SF    Sync  Preset          Packets  Observed(s)  Last RX (UTC)")
    for row in rows:
        sync = f"0x{row['sync_word']:02X}" if row["sync_word"] is not None else "?"
        bw = str(row["bandwidth_khz"] or "?")
        sf = str(row["spreading_factor"] or "Multi")
        print(f"{row['mode']:5} {row['if_chain']:2} {row['frequency_hz']/1e6:9.4f} {bw:5} {sf:5} {sync:5} "
              f"{row['preset'] or '-':15} {row['packets']:7} {row['seconds']:12.1f} "
              f"{row['last_rx'] or 'Never'}")
    if not rows:
        print("No stored observations yet.")


if __name__ == "__main__":
    main()
