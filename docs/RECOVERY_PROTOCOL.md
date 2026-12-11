# Recovery protocol v1 — offline prototype

No live transport or command execution enabled. Existing settings remain inert.
The codec accepts an existing MeshpointKeypair and validated RecoverySettings.
It never loads, creates or exports an identity. Integration must pass the
already loaded identity and rebuild trust on configuration changes.

Binary network-order header: magic AXR1 (4), kind (1), source (4),
destination (4), Unix seconds (8), random nonce (12). AES-256-GCM tag 16
bytes; entire header authenticated. Request PING is one byte (50 bytes total);
response includes request nonce, command byte and PONG (66 bytes total).
HKDF-SHA256 domain separates from Meshtastic, binds ordered IDs and public keys,
and separates directions and request/response. Static X25519 has no forward
secrecy; compromise of an identity compromises its recovery trust.

Only manually configured exact ID/key peers accepted. Both sides need trust.
Timestamp window -120/+15 seconds; synchronized UTC clocks required.
Persistent SQLite replay ledger shared across transports; authenticated
admission before action, no eviction of unexpired entries, fail closed on
capacity/storage/clock rollback. The database must not be deleted or restored
from stale backup while old frames remain valid. No exactly-once response
guarantee; duplicates are rejected, not re-executed. Integration must handle
clock health, rate limiting, pending response lifetime and audit without
logging keys or private data. No transport-specific relay or duty handling yet.

Offline PING/PONG only; STATUS and UPTIME reserved, not implemented.
Run: venv/bin/python -m pytest -q tests/test_recovery_settings.py tests/test_recovery_protocol.py

## Receive-only ingress checkpoint
Reserved AXR1 frames from the native public-sync capture are intercepted before passive LoRaWAN storage, even if disabled or malformed. Diagnostic authentication is restricted to IF4, 868.300 MHz, SF7/BW125/CR4/5 and enabled LoRa preference. Uses the loaded local PKI and current manually configured trust. No response, replay admission, execution or transmit path is active. Debug-only observation is not a command acceptance or delivery guarantee. Public-sync TX selection and durable subband duty accounting still require implementation and verification.

## TX infrastructure checkpoint
A new patch_hal.sh TX-only selector is optional at runtime. It selects public peaks 6/8 for an individual lgw_send and restores the default selector immediately, under the existing TX and HAL locks. No RX register writes are added. Old HAL builds continue ordinary TX but reject requests for public override. The new C patch is not yet compiled or hardware-validated. The isolated SQLite airtime reservation prototype uses a conservative rolling 36,000 ms/hour cap and reserves before TX, including failures; not yet wired to live sends. Actual jurisdiction, antenna ERP, TX LUT, subband sharing, trustworthy clock and full airtime accounting must be verified before enabling. No public TX caller, API command or automatic reply is enabled in this commit. Existing RF0 offsets remain unchanged.

## Experimental live PING
LoRa-only PING/PONG is wired through the native TX lock and public-sync selector. Default OFF plus explicit service environment MESHPOINT_RECOVERY_ERP_CONFIRMED=1 required after verifying actual antenna ERP, exclusive subband accounting and applicable local rules. Fixed 12 dBm is the lowest existing TX LUT entry (not a measured power guarantee); use RF0 TX, IF4 RX. Normal native EU_868 TX at 869.525 MHz required. No MQTT, STATUS, UPTIME or standalone recovery yet. Admin-only POST /api/config/recovery/ping and console; one pending PING, 15 s response timeout, no automatic retry. Physical TX remains unverified.

## Field checkpoint 2026-12-11
AXM2 and AXU1: 14 focused tests each; rebuilt HAL, normal Meshtastic traceroute passed. Initial AXM2 PING reached AXU1 and PONG transmitted but not received. Setting AXM2 Multi-SF RX preamble to 16 resolved bidirectional exchange: 343 ms AXM2→AXU1, 357 ms reverse. Recovery readiness now requires configured preamble 16. RF0 offsets unchanged.
STATUS combines host uptime, runtime uptime, lifetime-average CPU, CPU/SoC temperature when exposed, RAM, database filesystem disk usage, concentrator started state, actual MQTT connected state, route-selected IPv4/interface. No external probe; Internet explicitly not tested. Missing measurements are unknown. Binary versioned STATUS response is 49+13+WIRE.size bytes. No arbitrary commands or restarts added.

## Extended STATUS checkpoint (2026-12-11)
72fb0a9 adds STATUS v2, sampled CPU, fixed TCP probe to 1.1.1.1:443, actual MeshRadar connection, gateway/MAC, remaining duty before response TX and request/response RSSI/SNR. Basic STATUS worked both ways (443/448 ms); extended STATUS observed once (1639 ms); user reported 19 passing tests. 31f9906 adds v3: SNR hundredths, three 16-bit counters (total Meshtastic nodes, last-heard within 24h, unique direct RF sources within 24h with known zero hops and RSSI, excluding MQTT). Unknown counts 65535. Bounded read-only database query; counts reflect retained records, not exhaustive discovery. New decoder accepts v1/v2/v3, older decoders cannot read v3, so update both ends. Latest v3 tests/field verification pending. v3 status payload 79 bytes (51-byte base status plus 22-byte extension plus 6-byte counters), plus 13-byte correlation and 49-byte AEAD frame overhead = 141 bytes. No change to radio parameters.
