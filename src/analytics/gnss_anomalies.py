"""Retrospective GNSS position consistency diagnostics; no live tracking."""
from __future__ import annotations

import csv
import io
import os
import tempfile
import json
import math
import sqlite3
from collections import defaultdict
from contextlib import closing
from datetime import datetime, time, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

KYIV = ZoneInfo("Europe/Kyiv")
BASELINE_AGE = timedelta(hours=24)
MAX_SPEED_KMH = 1200
MIN_JUMP_KM = 50
MAX_ROWS = 250_000
CELL_LAT_DEGREES = 0.1
CELL_CENTER_MAX_KM = 10
MIN_CELL_NODES = 2
MAX_ALERT_CSV_SIZE = 256_000


def distance_km(a, b):
    lat1, lon1, lat2, lon2 = map(math.radians, (*a, *b))
    h = math.sin((lat2-lat1)/2)**2 + math.cos(lat1)*math.cos(lat2)*math.sin((lon2-lon1)/2)**2
    return 6371.0088 * 2 * math.asin(math.sqrt(max(0, min(1, h))))


def coordinates(payload):
    try:
        obj = json.loads(payload)
        lat, lon = obj["latitude"], obj["longitude"]
        if isinstance(lat, bool) or isinstance(lon, bool):
            return None
        if not isinstance(lat, (int, float)) or not isinstance(lon, (int, float)):
            return None
        if not (-90 <= lat <= 90 and -180 <= lon <= 180) or (lat, lon) == (0, 0):
            return None
        return float(lat), float(lon)
    except (TypeError, ValueError, KeyError):
        return None


def daily_alerts(path, start, end):
    """Optional offline CSV of *daily* durations; absent dates remain unknown."""
    values = {}
    if not path.is_file():
        return values
    with path.open(encoding="utf-8-sig", newline="") as f:
        for row in csv.DictReader(f):
            try:
                day = datetime.strptime(row["date"], "%Y-%m-%d").date()
                seconds = int(row["alert_seconds"])
                if start <= day < end and 0 <= seconds <= 90000:
                    values[day.isoformat()] = seconds
            except (KeyError, TypeError, ValueError):
                continue
    return values


def import_daily_alerts(db_path, contents, now=None):
    """Replace the optional daily-only archive atomically; never retain raw input."""
    if len(contents) > MAX_ALERT_CSV_SIZE:
        raise ValueError("CSV too large")
    now = now or datetime.now(timezone.utc)
    end = now.astimezone(KYIV).date() - timedelta(days=1)
    reader = csv.DictReader(io.StringIO(contents.lstrip("\ufeff")))
    if not reader.fieldnames or not {"date", "alert_seconds"} <= set(reader.fieldnames):
        raise ValueError("CSV requires date and alert_seconds")
    values = {}
    for row in reader:
        try:
            day = datetime.strptime(row["date"], "%Y-%m-%d").date()
            seconds = int(row["alert_seconds"])
            start = datetime.combine(day, time.min, KYIV).astimezone(timezone.utc)
            stop = datetime.combine(day+timedelta(days=1), time.min, KYIV).astimezone(timezone.utc)
            if not 0 <= seconds <= (stop-start).total_seconds():
                raise ValueError
        except (KeyError, TypeError, ValueError, OverflowError):
            raise ValueError("Invalid daily duration") from None
        if day >= end:
            continue
        key = day.isoformat()
        if key in values and values[key] != seconds:
            raise ValueError("Conflicting dates")
        values[key] = seconds
    if not values:
        raise ValueError("No eligible historical dates")
    path = Path(db_path).parent / "gnss-alert-daily.csv"
    with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", newline="", dir=path.parent,
                                     prefix=".gnss-alert-", delete=False) as f:
        tmp = Path(f.name)
        try:
            writer = csv.writer(f)
            writer.writerow(["date", "alert_seconds"])
            writer.writerows(sorted(values.items()))
            f.flush()
            os.fsync(f.fileno())
            os.replace(tmp, path)
        finally:
            tmp.unlink(missing_ok=True)
    return len(values)


def cell_for_position(p):
    """Return historical aggregate grid bounds, not the individual position.

    Latitude bands are 0.1 degrees. Divide each band into equal longitude
    sectors, using the largest cosine in the band to bound its width.
    Each side is at most about 11.12 km; the center is within 10 km of
    every point in the cell, including near the poles/antimeridian.
    """
    lat, lon = p
    band = min(1799, max(0, math.floor((lat + 90) * 10)))
    south = round(band / 10 - 90, 1)
    north = round(south + CELL_LAT_DEGREES, 1)
    nearest_equator = 0 if south <= 0 <= north else min(abs(south), abs(north))
    sectors = max(1, math.ceil(360 * math.cos(math.radians(nearest_equator)) / CELL_LAT_DEGREES))
    index = min(sectors - 1, max(0, math.floor((lon + 180) * sectors / 360)))
    west = -180 + index * 360 / sectors
    east = -180 + (index + 1) * 360 / sectors
    return south, west, north, east


def summarize(db_path, days=7, now=None):
    if not 1 <= days <= 30:
        raise ValueError("days must be between 1 and 30")
    now = now or datetime.now(timezone.utc)
    # Completed calendar days only. The newest day is omitted, to avoid
    # turning historical diagnostics into a real-time interference monitor.
    end = now.astimezone(KYIV).date() - timedelta(days=1)
    start = end - timedelta(days=days)
    lower = datetime.combine(start, time.min, KYIV).astimezone(timezone.utc)
    upper = datetime.combine(end, time.min, KYIV).astimezone(timezone.utc)
    db_path = Path(db_path)
    alerts = daily_alerts(db_path.parent / "gnss-alert-daily.csv", start, end)
    result = {}
    for i in range(days):
        day = (start + timedelta(days=i)).isoformat()
        result[day] = {"date": day, "positions": 0, "comparable": 0,
                       "suspected": 0, "alert_seconds": alerts.get(day)}
    baseline = {}
    cell_counts = defaultdict(int)
    cell_nodes = defaultdict(set)
    with closing(sqlite3.connect(db_path.resolve().as_uri() + "?mode=ro", uri=True, timeout=3)) as db:
        rows = db.execute(
            """SELECT source_id, timestamp, decoded_payload
               FROM packets WHERE packet_type='position' AND protocol='meshtastic'
               AND decrypted=1 AND timestamp>=? AND timestamp<?
               ORDER BY timestamp,id LIMIT ?""",
            ((lower-BASELINE_AGE).isoformat(), upper.isoformat(), MAX_ROWS+1),
        )
        for count, (node, stamp, payload) in enumerate(rows, 1):
            if count > MAX_ROWS:
                raise ValueError("Too many position rows; choose a shorter period")
            p = coordinates(payload)
            if p is None or not node:
                continue
            try:
                t = datetime.fromisoformat(stamp)
                if t.tzinfo is None:
                    t = t.replace(tzinfo=timezone.utc)
            except (ValueError, TypeError):
                continue
            node = node.lower().removeprefix("!")
            day = t.astimezone(KYIV).date().isoformat()
            item = result.get(day)
            if item is not None:
                item["positions"] += 1
            previous = baseline.get(node)
            if previous is None or t-previous[0] > BASELINE_AGE:
                baseline[node] = (t, p)
                continue
            elapsed = (t-previous[0]).total_seconds()
            if elapsed <= 0:
                continue
            if item is not None:
                item["comparable"] += 1
            km = distance_km(previous[1], p)
            if km >= MIN_JUMP_KM and km * 3600 / elapsed > MAX_SPEED_KMH:
                if item is not None:
                    item["suspected"] += 1
                    cell = cell_for_position(p)
                    cell_counts[cell] += 1
                    cell_nodes[cell].add(node)
                # Do not promote an implausible position to a baseline.
                continue
            baseline[node] = (t, p)
    cells = [{"south": cell[0], "west": cell[1], "north": cell[2], "east": cell[3],
              "observations": count}
             for cell, count in sorted(cell_counts.items())
             if len(cell_nodes[cell]) >= MIN_CELL_NODES]
    return {"days": list(result.values()), "timezone": "Europe/Kyiv",
            "reported_cells": cells, "cell_center_max_km": CELL_CENTER_MAX_KM, "min_cell_nodes": MIN_CELL_NODES,
            "min_jump_km": MIN_JUMP_KM, "max_speed_kmh": MAX_SPEED_KMH,
            "baseline_hours": 24}
