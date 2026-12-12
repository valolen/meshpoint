# Meshpoint SQLite schema — diagnostic reference

Verified directly on bobcat-axm1 on 2026-12-12. Installation: /opt/meshpoint.
Observed database: /opt/meshpoint/data/concentrator.db (other deployments may
override storage.database_path). This is an observed schema snapshot, not a
migration or installation script. Refresh this document when migrations change.
Use read-only connections for diagnostics.

## Tables

```sql
CREATE TABLE lorawan_frames (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    timestamp TEXT NOT NULL,
    if_chain INTEGER,
    frequency_mhz REAL,
    spreading_factor INTEGER,
    bandwidth_khz REAL,
    coding_rate TEXT,
    rssi REAL,
    snr REAL,
    frame_type TEXT NOT NULL,
    header_json TEXT NOT NULL,
    payload BLOB NOT NULL
);
CREATE TABLE messages (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    direction TEXT NOT NULL,
    text TEXT NOT NULL,
    node_id TEXT NOT NULL,
    node_name TEXT,
    protocol TEXT NOT NULL,
    channel INTEGER NOT NULL DEFAULT 0,
    timestamp TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'sent',
    packet_id TEXT,
    rssi REAL,
    snr REAL,
    rx_count INTEGER NOT NULL DEFAULT 1,
    heard_repeats INTEGER,
    heard_paths TEXT,
    received_mqtt INTEGER NOT NULL DEFAULT 0,
    received_rf INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE nodes (
    node_id TEXT PRIMARY KEY,
    long_name TEXT,
    short_name TEXT,
    hardware_model TEXT,
    firmware_version TEXT,
    protocol TEXT NOT NULL DEFAULT 'meshtastic',
    role TEXT,
    latitude REAL,
    longitude REAL,
    altitude REAL,
    last_heard TEXT NOT NULL,
    first_seen TEXT NOT NULL,
    packet_count INTEGER NOT NULL DEFAULT 0,
    public_key TEXT,
    is_favorite INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE packets (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    packet_id TEXT NOT NULL,
    source_id TEXT NOT NULL,
    destination_id TEXT NOT NULL,
    protocol TEXT NOT NULL,
    packet_type TEXT NOT NULL,
    hop_limit INTEGER DEFAULT 0,
    hop_start INTEGER DEFAULT 0,
    channel_hash INTEGER DEFAULT 0,
    want_ack INTEGER DEFAULT 0,
    via_mqtt INTEGER DEFAULT 0,
    relay_node INTEGER DEFAULT 0,
    decoded_payload TEXT,
    decrypted INTEGER DEFAULT 0,
    rssi REAL,
    snr REAL,
    frequency_mhz REAL,
    spreading_factor INTEGER,
    bandwidth_khz REAL,
    capture_source TEXT,
    timestamp TEXT NOT NULL,
    coding_rate TEXT
);
CREATE TABLE sqlite_sequence(name,seq);
CREATE TABLE telemetry (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    node_id TEXT NOT NULL,
    battery_level REAL,
    voltage REAL,
    temperature REAL,
    humidity REAL,
    barometric_pressure REAL,
    channel_utilization REAL,
    air_util_tx REAL,
    uptime_seconds INTEGER,
    timestamp TEXT NOT NULL,
    FOREIGN KEY (node_id) REFERENCES nodes(node_id)
);
```

## Indexes

```sql
CREATE INDEX idx_lorawan_timestamp ON lorawan_frames(timestamp);
CREATE INDEX idx_messages_direction ON messages(direction);
CREATE INDEX idx_messages_node ON messages(node_id);
CREATE INDEX idx_messages_timestamp ON messages(timestamp);
CREATE INDEX idx_packets_packet_id ON packets(packet_id, protocol);
CREATE INDEX idx_packets_protocol ON packets(protocol);
CREATE INDEX idx_packets_source ON packets(source_id);
CREATE INDEX idx_packets_timestamp ON packets(timestamp);
CREATE INDEX idx_packets_type ON packets(packet_type);
CREATE INDEX idx_telemetry_node ON telemetry(node_id);
CREATE INDEX idx_telemetry_timestamp ON telemetry(timestamp);
```

No explicit triggers or views appeared in the supplied sqlite_master dump.
SQLite implicit indexes are not included in that dump.

## Table purpose

- nodes: remote node roster, identity, location, first/last heard, favorites.
- packets: captured packet history and radio metadata; source_id is sender,
  destination_id is recipient. Packet IDs are not globally unique.
- messages: conversations and transport indicators (received_mqtt/received_rf).
- telemetry: measurements by node ID and timestamp.
- lorawan_frames: passive LoRaWAN captures, including IF, PHY and raw payload.
- sqlite_sequence: SQLite internal autoincrement bookkeeping.

The Recovery replay database, if configured, is separate from this snapshot.

## Read-only diagnostics

Use Python from the installed venv; no sqlite3 CLI dependency.

```bash
cd /opt/meshpoint && venv/bin/python -c 'import sqlite3; c=sqlite3.connect("file:data/concentrator.db?mode=ro", uri=True); print("\n".join(str(r) for r in c.execute("SELECT name FROM sqlite_master WHERE type=\x27table\x27 ORDER BY name")))'
```

Example SQL (bind :node_id to the actual local or remote ID, without the
leading exclamation mark; do not assume one Bobcat's ID applies to another).

```sql
SELECT node_id, long_name, first_seen, last_heard, packet_count
FROM nodes WHERE protocol='meshtastic' AND lower(ltrim(node_id,'!'))=lower(:node_id);

SELECT id, timestamp, packet_id, source_id, destination_id, packet_type,
       hop_limit, hop_start, relay_node, rssi, snr, capture_source
FROM packets
WHERE protocol='meshtastic' AND lower(ltrim(source_id,'!'))=lower(:node_id)
ORDER BY id DESC LIMIT 20;

SELECT capture_source, COUNT(*), MAX(timestamp)
FROM packets GROUP BY capture_source;

SELECT id, timestamp, packet_id, direction, received_rf, received_mqtt, rx_count
FROM messages WHERE node_id=:node_id ORDER BY id DESC LIMIT 20;

SELECT timestamp, voltage, battery_level, temperature, uptime_seconds
FROM telemetry WHERE node_id=:node_id ORDER BY id DESC LIMIT 20;

SELECT timestamp, if_chain, frequency_mhz, spreading_factor, bandwidth_khz,
       frame_type, rssi, snr
FROM lorawan_frames ORDER BY id DESC LIMIT 20;
```

For own-echo regression (#200), record the existing self row and newest own
capture before a test, then compare after independently confirming a neighbour
rebroadcast. A stale historical row is not evidence of a new regression.
An empty query alone does not establish that an echo reached the receiver.
Do not delete existing rows as part of verification.
