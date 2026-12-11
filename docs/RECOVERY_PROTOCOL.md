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
