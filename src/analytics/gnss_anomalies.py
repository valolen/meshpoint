"""Retrospective GNSS position consistency diagnostics; no live tracking."""
from __future__ import annotations

import json
import math
import sqlite3
from collections import defaultdict
from contextlib import closing
from datetime import datetime, time, timedelta, timezone
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

BASELINE_AGE = timedelta(hours=24)
BASELINE_CONFIRM_KM = 20
BASELINE_CONFIRM_SECONDS = 60
MAX_SPEED_KMH = 1200
MIN_JUMP_KM = 50
MAX_ROWS = 250_000
CELL_LAT_DEGREES = 0.1
CELL_CENTER_MAX_KM = 10
MIN_CELL_NODES = 2
RECENT_CELL_LIMIT = 30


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


def _unit_vector(lat, lon):
    lat, lon = math.radians(lat), math.radians(lon)
    c = math.cos(lat)
    return c * math.cos(lon), c * math.sin(lon), math.sin(lat)


@lru_cache(maxsize=1)
def _place_catalog():
    """Public Natural Earth populated places; no network lookup."""
    try:
        raw = json.loads(Path(__file__).with_name("gnss_places.json").read_text(encoding="utf-8"))
        return tuple((city, country, lat, lon, _unit_vector(lat, lon))
                     for city, country, lat, lon in raw)
    except (OSError, TypeError, ValueError):
        return ()


def nearest_place(lat, lon):
    catalog = _place_catalog()
    if not catalog:
        return None
    x, y, z = _unit_vector(lat, lon)
    city, country, city_lat, city_lon, _ = max(
        catalog, key=lambda row: x * row[4][0] + y * row[4][1] + z * row[4][2])
    return {"city": city, "country": country,
            "distance_km": round(distance_km((lat, lon), (city_lat, city_lon)))}


@dataclass
class Baseline:
    observed_at: datetime
    position: tuple[float, float]
    anchor_at: datetime
    anchor: tuple[float, float]
    confirmed: bool = False


def summarize(db_path, days=7, now=None):
    if not 1 <= days <= 30:
        raise ValueError("days must be between 1 and 30")
    now = now or datetime.now(timezone.utc)
    # Completed calendar days only. The newest day is omitted, to avoid
    # turning historical diagnostics into a real-time interference monitor.
    end = now.astimezone(timezone.utc).date() - timedelta(days=1)
    start = end - timedelta(days=days)
    lower = datetime.combine(start, time.min, timezone.utc)
    upper = datetime.combine(end, time.min, timezone.utc)
    db_path = Path(db_path)
    result = {}
    for i in range(days):
        day = (start + timedelta(days=i)).isoformat()
        result[day] = {"date": day, "positions": 0, "comparable": 0,
                       "suspected": 0}
    baseline = {}
    cell_counts = defaultdict(int)
    cell_nodes = defaultdict(set)
    cell_last_day = {}
    cell_daily_counts = defaultdict(lambda: defaultdict(int))
    cell_daily_nodes = defaultdict(lambda: defaultdict(set))
    pending = defaultdict(list)
    unknown_origin = 0

    def add_origin(node, day, cell):
        cell_counts[cell] += 1
        cell_nodes[cell].add(node)
        cell_daily_counts[cell][day] += 1
        cell_daily_nodes[cell][day].add(node)
        cell_last_day[cell] = max(day, cell_last_day.get(cell, day))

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
            day = t.astimezone(timezone.utc).date().isoformat()
            item = result.get(day)
            if item is not None:
                item["positions"] += 1
            previous = baseline.get(node)
            if previous is None or t-previous.observed_at > BASELINE_AGE:
                baseline[node] = Baseline(t, p, t, p)
                pending.pop(node, None)
                continue
            elapsed = (t-previous.observed_at).total_seconds()
            if elapsed <= 0:
                continue
            if item is not None:
                item["comparable"] += 1
            km = distance_km(previous.position, p)
            if km >= MIN_JUMP_KM and km * 3600 / elapsed > MAX_SPEED_KMH:
                if item is not None:
                    item["suspected"] += 1
                    cell = cell_for_position(previous.position)
                    if previous.confirmed:
                        add_origin(node, day, cell)
                    else:
                        unknown_origin += 1
                        pending[node].append((day, cell))
                # Do not promote an implausible position to a baseline.
                continue

            # A repeated nearby observation (including a return after a
            # rejected jump) corroborates the earlier reported region.
            # A plausible relocation starts a new, unconfirmed region.
            if distance_km(previous.anchor, p) > BASELINE_CONFIRM_KM:
                baseline[node] = Baseline(t, p, t, p)
                pending.pop(node, None)
            else:
                previous.observed_at = t
                previous.position = p
                if (not previous.confirmed
                        and (t-previous.anchor_at).total_seconds() >= BASELINE_CONFIRM_SECONDS):
                    previous.confirmed = True
                    for event_day, cell in pending.pop(node, []):
                        add_origin(node, event_day, cell)
                        unknown_origin -= 1
    cells = []
    for cell, count in sorted(cell_counts.items()):
        if len(cell_nodes[cell]) < MIN_CELL_NODES:
            continue
        # Apply the distinct-source threshold independently to daily details.
        # Do not expose IDs, exact times or individual jump endpoints.
        daily = [{"date": day, "observations": value}
                 for day, value in sorted(cell_daily_counts[cell].items())
                 if len(cell_daily_nodes[cell][day]) >= MIN_CELL_NODES]
        cells.append({"south": cell[0], "west": cell[1], "north": cell[2], "east": cell[3],
                      "observations": count, "distinct_sources": len(cell_nodes[cell]),
                      "daily_observations": daily,
                      "daily_withheld": count - sum(d["observations"] for d in daily)})
    recent = []
    ordered = sorted(cells, key=lambda c: (
        cell_last_day[(c["south"], c["west"], c["north"], c["east"])],
        c["observations"]), reverse=True)
    for c in ordered[:RECENT_CELL_LIMIT]:
        cell = (c["south"], c["west"], c["north"], c["east"])
        place = nearest_place((cell[0]+cell[2])/2, (cell[1]+cell[3])/2)
        recent.append({**c, "last_detected": cell_last_day[cell], "place": place})
    mapped_count = sum(c["observations"] for c in cells)
    return {"days": list(result.values()), "timezone": "UTC", "recent_cells": recent,
            "origin_cells": cells, "unknown_origin": unknown_origin,
            "below_map_threshold": sum(cell_counts.values()) - mapped_count,
            "cell_center_max_km": CELL_CENTER_MAX_KM, "min_cell_nodes": MIN_CELL_NODES,
            "min_jump_km": MIN_JUMP_KM, "max_speed_kmh": MAX_SPEED_KMH,
            "baseline_hours": 24}
