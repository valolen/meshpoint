# AXON Meshpoint — Known gaps and backlog

Living register of defects, missing functionality and compatibility gaps discovered during development and field testing. Keep entries here until verified fixed; record source evidence, intended behavior, implementation commits and test results. This is separate from PROJECT_STATE.md, which tracks current deployment and development milestones. External port candidates are tracked separately in [TO_FORK.md](TO_FORK.md). Priorities are not a release schedule.

## Open

### AXON-001 — Server-side Favorites and CLIENT_BASE
- Status: server favorites deployed and core persistence field-verified on AXM1 (34 tests passed; add, restart persistence, remove confirmed). Cross-browser synchronization and TCP favorite readback still need field verification. CLIENT_BASE relay policy remains planned.
- Owner approved discarding legacy browser favorites, no import. SQLite nodes.is_favorite is canonical; admin-only updates, authenticated list, TCP snapshot readback. Browser uses memory only, refresh every existing 15-second dashboard cycle. Favorite filter is session-only. Favorite rows prioritized before list limits and excluded from phantom cleanup; explicit database wipe still removes them. BLE/client writes and live client updates remain deferred.
- Previous evidence: frontend/js/meshpoint_node_favorites.js stores favorites in browser localStorage (meshpoint.nodeFavorites, maximum 200). Existing web stars are visual only and do not inform native relay. No persistent favorite field was found in the previously inspected NodeDB components.
- Expected: existing SQLite NodeDB is the canonical source; web, TCP and BLE share favorites; standard NodeInfo.is_favorite and authorized admin operations; migrate existing browser selections without losing or overwriting server data.
- Field update (2026-12-06): owner confirmed that an external client correctly displays Favorite changes made in the Web GUI after reconnecting, but not while remaining connected. Live Favorite Sync (push updated `FromRadio.node_info` / `NodeInfo.is_favorite` to connected TCP/BLE clients after a Web GUI change) is not implemented. Status: deferred, need/priority undecided; not a committed roadmap feature. Current snapshot readback is sufficient for now. SQLite remains canonical, and external client writes remain unsupported. Any future live sync must verify client handling of both setting and clearing the flag without granting configuration-write access.
- Related but separate behavior: verify upstream CLIENT_BASE relay semantics and implement/test favorite-aware relay policy, including deduplication and duty-cycle safeguards. Do not equate role advertisement with implemented behavior.
- Acceptance: persistence after restart, cross-client synchronization, migration and controlled relay tests.

### AXON-002 — OK_TO_MQTT on own outgoing packets
- Status: source-implemented 2026-12-05; targeted tests passed and live private MQTT consent switching verified.
- Implementation: native builders emit optional Data.bitfield (bit 0 consent, bit 1 want_response), including explicit zero. transmit.config_ok_to_mqtt defaults false, persisted via admin Radio configuration and reported in native TCP LoRa config. New packets use current value without restart; foreign frames, local MQTT enable and channel settings unchanged. BLE and client config writes remain deferred.
- Evidence: src/transmit/meshtastic_builder.py::_serialize_data serializes portnum, payload and optional request_id but does not serialize Data.bitfield. src/relay/mqtt_publisher.py checks decoded ok_to_mqtt for foreign Meshtastic packets. No equivalent global configuration was found in the inspected configuration.
- Expected: an explicit configurable policy for whether other gateways may publish our own RF packets to MQTT, distinct from local MQTT enable and per-channel uplink/downlink. Verify upstream protobuf bit semantics and defaults before implementation. Apply consistently to applicable locally generated packets; do not alter foreign relayed packets or weaken private-channel safeguards.
- UI/API: web LoRa setting, truthful TCP/BLE config readback; config writes only after the agreed readback validation and authorization work.
- Verification: 71 targeted tests and 5 subtests passed on AXM1; AXM2 decoded successive own private MQTT trace requests from AXM1 with ok_to_mqtt true and false after hot configuration changes. Local MQTT remained operational. Independent RF gateway publication, legacy privacy test alignment and BLE readback remain outstanding.
- Acceptance: protobuf/encrypted round-trip tests for enabled/disabled, field verification with another gateway, privacy regression tests. Do not infer this setting from MQTT connection or uplink state.

### AXON-003 — Native Meshtastic device roles and rebroadcast policy
- Status: confirmed configuration gap for native gateway; planned.
- Evidence: inspected src/config.py (TransmitConfig and RelayConfig), src/api/routes/config_routes.py and src/transmit/nodeinfo_broadcaster.py. Native configuration exposes relay enabled, rate, burst and RSSI thresholds, but no configurable Meshtastic device role or rebroadcast_mode. Client API currently does not send DeviceConfig; MeshDeck displays default CLIENT / ALL, which are not evidence of actual configured policy.
- Expected: study upstream role and rebroadcast semantics; define supported roles and their actual behavior for SX1302 gateway; persist a single canonical configuration, expose it in web UI and report it via standard DeviceConfig and NodeInfo. Do not advertise roles whose behavior is not implemented. Preserve existing relay safeguards and provide explicit migration/default behavior.
- Related: AXON-001 covers server-side favorites and CLIENT_BASE favorite-aware relay behavior. Coordinate implementation with that item rather than duplicate it.
- Owner-approved initial role scope: CLIENT (normal relay behavior), CLIENT_MUTE (no forwarding of other nodes' packets), CLIENT_BASE (favorite-aware relay priority), ROUTER (priority relay behavior). Implement exactly these four initially; defer other roles. Verify each against upstream firmware semantics, including duplicate cancellation, hop handling, timing and duty-cycle constraints. CLIENT_BASE depends on AXON-001. No role should be advertised as supported until its behavior is implemented and tested.
- Acceptance: role-specific controlled relay tests, readback consistency and persistence; existing traffic and duty-cycle regression tests. Configuration writes from TCP/BLE remain deferred pending accurate readback and authorization.

### AXON-004 — Experimental MQTT traceroute gateway and direct replies
- Status: experiment active on AXM1 and AXM2; partially field-verified, not resolved.
- Started: 2026-12-01. Implementation: f08e7d9 (gateway route annotation), 8153c98 (own private traceroute replies); field results in PROJECT_STATE.md (654b852).
- Runtime: MESHPOINT_MQTT_TRACE_GATEWAY=1 in /etc/systemd/system/meshpoint.service.d/mqtt-trace.conf on both Bobcats. Gateway annotation is disabled by default in code. Removing this dedicated override and running systemctl daemon-reload followed by systemctl restart meshpoint disables annotation, but does not disable direct own private reply publication.
- Verified: AXM2 to autonomous RF-only 775f via AXM1, gateway present in both route directions, actual RF SNR and unknown MQTT SNR; direct private-channel MQTT replies received in both AXM1/AXM2 directions (1.8 s and 2.1 s, zero reported RF hops). Targeted 16-test suite passed on AXM1.
- 2026-12-03 field finding: a private traceroute response arrived via MQTT, then via RF with the same source/id and route, and was published back to MQTT. A stock-firmware control trace also produced unknown hops on a private channel, while a public-channel trace had identified hops; lack of the private key at intermediate relays is the leading explanation, not a Meshpoint UI defect.
- 2026-12-05 first dedup stage (03d1d782; MQTT-first field-verified): shared bounded 300-second/4096-entry cache for validated foreign directed private traceroutes, keyed by channel, source, packet ID and destination. MQTT acceptance reserves before scheduling; successful RF uplink reserves after broker-client enqueue. Suppress further RF uplinks and MQTT downlink echoes for the same identity, including RF-first and MQTT-first. Keep RF capture/storage/metrics and own trace publication unchanged. No general broadcast/other port dedup or inbound auto-reply dedup yet; competing-route selection remains open.
- Verification 2026-12-05: seven new tests passed; the selected regression suite had 64 passes and nine legacy privacy failures reproduced on the previous revision. Both Bobcats updated. Direct private MQTT traceroute works; mixed AXM2 test confirmed suppression of a second uplink after MQTT-first/RF-second reception while retaining RF metrics. RF-first and transit cases still await field verification.
- Remaining: repeat bidirectional and mixed RF/MQTT tests, verify actual envelope gateway IDs, duplicate suppression and competing route selection, loop prevention, hop budget and failure behavior, restart persistence and long-duration stability. Check compatibility against original Meshtastic firmware; do not make experimental annotation default until validated.
- Security: review AES-CTR nonce reuse inherent in re-encrypting modified traceroute metadata under the original packet source/id. Keep scope restricted to validated directed non-default PSK traceroutes; preserve all privacy and channel gates.
- Related gaps: channel 0 own traceroute MQTT publication remains unsupported; evaluate separately against upstream Uplink/Downlink and privacy semantics. Show MQTT rather than unknown SNR only where transport is established; retain unknown for ambiguous segments. Coordinate with AXON-002 for OK_TO_MQTT.
- Acceptance: documented repeatable tests, privacy regression coverage, explicit decision to retain, revise or retire the experimental flag, and verified rollback. Keep this entry open until that decision.

### AXON-005 — Native Ignore MQTT
- Status: source-implemented 2026-12-05; targeted tests passed, local and transit MQTT ON/OFF behavior field-observed.
- Upstream Router.cpp rejects via_mqtt packets before routing; config.proto LoRaConfig.ignore_mqtt field 104. Native AXON rejects Meshtastic RF frames marked via_mqtt before storage, callbacks, node updates or relay; also blocks direct broker ingress and rechecks scheduled downlink before dispatch. Independent of OK_TO_MQTT and local uplink. Defaults false, persisted via admin Radio, reported over native TCP. Already dispatched TX is not cancelled; existing bridge cache is not cleared when toggled. Does not change LoRaWAN or MeshCore, nor external meshtasticd settings.
- Verification: owner observed direct MQTT trace and transit trace through AXM1 blocked with Ignore MQTT enabled and restored when disabled, without restart. RF via_mqtt filtering and TCP readback passed automated coverage; independent RF field test and transit logs still pending.
- Acceptance: test RF and direct broker ingress with both settings, verify own MQTT uplink remains available, persistence and TCP readback. BLE/client writes deferred.

### AXON-007 — Private-channel DM over MQTT: follow-up interoperability and transport control
- Status: core feature implemented and field-verified 2026-12-06; follow-up remains open.
- Commits 25196c5, 47101af, c6ba88d, ce78931: selectable configured DM channel, default 0; own native PKI text published as original ciphertext on selected eligible private topic with Uplink; authenticated destination-only reception with Downlink and Ignore MQTT enforcement. No foreign DM forwarding or plaintext export.
- Verified: AXM1/AXM2 bidirectional private-channel MQTT DM without direct RF connectivity; Bobcat -> original Meshtastic node delivery confirmed by owner. Primary control did not deliver. Three focused tests passed before broadcast extension; four passed afterward.
- Remaining: ACK/retry, reverse original firmware/client interoperability, explicit MQTT-only sending if desired (current outgoing native path requires successful RF TX before publication), channel selection outside Web UI. Axon Mesh Control shows Primary for received PKI DM sent through private MQTT channel; separate project, investigate original API metadata before display fix.
- Security scope: private topic selection and routing policy complement PKI; topic metadata is visible and private-channel PSK does not additionally authenticate the MQTT envelope. No claim of RF silence or quantified security improvement.

### AXON-009 — Persistent message reception transport indicators
- Status: b39f750 deployed on both Bobcats; MQTT marker and refresh persistence verified on AXM1.
- Additive received_mqtt/received_rf columns; duplicate updates retain both flags; live WebSocket and API/UI expose MQTT and RF observations. Old MQTT provenance not reconstructed.
- Remaining: field verification of mixed MQTT/RF marker in both arrival orders, automated migration/repository/UI tests, wider rollout. Prior broadcast test verified one message with RF metrics after MQTT-first arrival, before indicator implementation.


### AXON-010 — Concentrator configuration and effective radio health
- Status: read-only accepted-config snapshot implemented (8dc07eb), moved to Configuration > Concentrator (2de2a51). AXM3/AXU1 initial views field-observed; final route verification pending.
- Planned: multichannel enable, RF0 offset 0/-75 kHz, mask, Multi-SF preamble, individual IFs; restart-only application, preserve existing overrides. Actual hardware health is not proven by a cached configuration.
- Acceptance: persistence and restart, verify actual HAL plan, no RX/TX regression, preserve board-specific overrides and rollback. No hot apply.

- Planned HAL Sync Mode addition (2026-12-14): compile/install separate Single Sync and Dual Sync libraries once; Web GUI selection under Configuration > Concentrator, selected library and Save & Restart, saved versus active mode. Independent of Multi-SF RX and RF0 offset; preserve existing tuning. Inspect loader/build first, validate Recovery and LoRaWAN compatibility, verify actual startup and automatically roll back to prior working mode on failure. No hot switching, implementation or hardware verification yet. See PROJECT_STATE.md.

- Preparation 2026-12-15: separate staging build flags and read-only library presence card implemented; actual selection, startup validation and automatic rollback remain planned. No hardware verification yet.

- 2026-12-15: AXM2 staged variants and marker checks passed; Live Output owner accepted. Two-file symlink selector and restart/rollback worker source implemented; actual RF startup, switch both ways, rollback, fresh installer and authorization tests pending.

- AXM2 false rollback diagnosed from startup logs: TX-gain startup bypassed ready marker. Shared startup marker and worker diagnostics implemented; repeat test and intentional failure rollback pending.

- 2026-12-15 AXM2 hardware verification after 33fe5a3: Web GUI Dual → Single at 13:03:58–13:04:12 (14 s), Single → Dual at 13:07:04–13:07:21 (17 s). Both worker logs explicitly confirmed the requested mode in a new systemd invocation and ended state=applied. Concentrator running in both modes; GUI showed IF0–IF7 0x2B in Single / 0x34 in Dual and IF8 0x2B in both; RF0 offset -75 kHz, mask 0xFE, preambles 16 and multichannel RX retained. Final mode Dual. Startup and mode switching verified, not RF reception or register readback. Persistence across update/reboot, intentional failure rollback, fresh installer and automated regression execution remain pending.

### AXON-011 — System Recovery over LoRa and MQTT
- Status: settings preview (1532850, 822e912, 2de2a51), both preferences default OFF, command console disabled. Mutual admin pairs persisted on AXM2/AXU1. Offline protocol 7d67b95: all eight settings/protocol tests passed on AXM2. Receive-only ingress isolates AXR1 from LoRaWAN, diagnostic authentication only; no live TX or execution. Nine focused settings/protocol/ingress tests passed on AXM2. TX-only HAL selector and persistent airtime reservation added as isolated infrastructure; new tests and actual C build pending. No active public-sync TX caller.
- Agreed: reuse existing Meshtastic PKI, maximum three manually entered strict Node ID + public key pairs; validate private-key possession, bind identities to authenticated packets, domain separation, durable replay protection and audit. No arbitrary shell, no response to unauthorized traffic.
- Planned IF4 868.300 MHz, BW125, public sync; independently accounted legal duty budget and safe shared HAL ownership. Optional separate MQTT root, QoS 1, reject retained commands, same authorization/replay state across transports. No normal mesh bridge. Independent recovery service remains a design task.
- Acceptance: AXM2/AXM3/AXU1 controlled tests of valid and mismatched pairs, crossed administrator identities, duplicate/replayed commands across transports, restart persistence, authenticated status replies, coexistence with normal Meshtastic. Start with ping/status/uptime only. Do not enable execution before security and radio validation.

### AXON-012 — Per-channel MQTT topic prefix
- Status: source-implemented 4f06c37; UI field observed; actual broker routing and focused tests pending.
- Verify isolated test prefixes, blank/global fallback, channel-specific uplink/downlink, mismatch rejection, unchanged map reporting and privacy policies. Restart required. Check compatibility of older configuration clients and invalid hand-edited settings.

### AXON-015 — Unified packet monitor verification
- Source implemented: 196f551 LoRaWAN dashboard integration, e0c191b MQTT ingress and independent transport filters, e07ba2b packet node labels. Owner screenshot confirms LoRaWAN history/LW filter; owner accepted node label UI. Fresh LoRaWAN WebSocket reception, MQTT end-to-end filtering/dedup and detail metadata, and new automated regression tests remain unverified. Additional MQTT ingress is live-only; separate LoRaWAN storage and monitor retained. See PROJECT_STATE milestone for exact scope and limitations.

## Resolved

### AXON-008 — MQTT broadcast TEXT missing from local Messages
- Fixed by 2d9fe74 on 2026-12-06. Historical versions inspected back to 2026-12-01 were RF-only for broadcast downlink.
- Accepted broadcast TEXT now delivered locally and forwarded over RF; existing MQTT dedup and Ignore MQTT preserved; local failure does not suppress RF attempt. Other packet types unchanged.
- Verified on AXM1: four focused tests passed; live same-ID LOCAL OK/TX OK, subsequent RF copy with real signal metrics and one UI message with x2 count. AXM2 subsequently updated. General multi-transport bridge dedup remains separate.

Move entries here only after recording the fixing commit and verification results.

### BLE fresh-device pairing (2026-12-07)

OZM1 fresh iPhone pairing remains under hardware validation. Capture showed SMP Pairing not supported while adapter Bondable was disabled. Pairing now enables both Discoverable and Pairable, exposes actual adapter state, logs agent callbacks without PINs, and treats repeated Enable requests during an active window as idempotent. Random PIN / authenticated GATT requirements remain unchanged. OZM1 live verification: numeric comparison succeeded when confirmed on iPhone first, then Web GUI; BlueZ reported Paired, Bonded and Connected; all 40 nodes loaded after enabling Discoverable (empty list was a Favorites filter). The PIN dialog is centered with explicit confirmation order. Permanent adapter discovery was tried and subsequently withdrawn: AXM2 reconnect and traceroute worked with Discoverable off and advertising active. Both adapter discovery and pairing are now limited to the 120-second window. Updated behavior, reconnect after restart, messaging and traceroute still need live verification.


### BLE TX responsiveness / Bobcat 285 reconnect (2026-12-07)
- OZM1 (BCM43430A1, kernel 6.18.4, BlueZ 5.66): intermittent remote-terminated links and advertising failures; changing advertising to 100–150 ms, LE-only, Debian BlueZ and reboot did not resolve TX-triggered disconnects. Web UI RF TX did not disconnect the connected iPhone; at least one BLE traceroute succeeded. Controller/driver issues remain possible.
- BLE packet writes now enqueue bounded (32 waiting) sequential TX work instead of awaiting radio transmission and message storage in the GATT callback. Existing ClientSession validation/dedup and authenticated GATT unchanged. Disconnect discards waiting work; an in-flight TX may finish, but its result is suppressed across generations. Shutdown cancels the worker. No TCP or OS configuration changes in this patch.
- Added regression test for nonblocking admission, sequential TX, stale-result suppression and shutdown. Tests and live OZM1 verification pending; do not mark resolved.

- AXM2 (295) has the same reported BCM43430A1 build 0106 and kernel as OZM1. Old 91b33a0 worked after client reconnect; 993e72b initially failed following Meshpoint-only restart. Local rollback of ble.py alone did not help. Restoring current code and stopping Meshpoint, restarting bluetooth, then starting Meshpoint restored bidirectional messaging and traceroute. Manual Discoverable off followed by reconnect/traceroute succeeded. OZM1 TCP works; BLE disabled pending further validation, including SocialMesh unsuccessful. Permanent Discoverable removed; automated and live validation of this latest change pending. Restart-related GATT state remains an open issue; no automatic Bluetooth restart added.

Recovery field checkpoint (2026-12-11): bidirectional IF4 PING/PONG 343/357 ms after matching Multi-SF preamble 16; basic STATUS 443/448 ms both directions; extended STATUS 1639 ms in one reported direction, 19 tests passed before 31f9906. Latest signal precision/counters pending test. Agreed remaining commands: RESTART/REBOOT/RAW API with system root authentication and no stored password, SEND, TRACE; same set on LoRa/MQTT, no bulk export or polling. RAW API limited to supported client commands, OK/FAILED response and local copyable API Reference. Privileged execution, MQTT transport and independent recovery service remain pending.

### AXON-013 — Own Meshtastic RF echoes in remote roster (upstream #200)

- Native local identity is registered before capture startup, independently of recovery or TX enablement; refreshed from TX identity when participant replies are configured.
- Drop decoded own-source Meshtastic echoes before storage, telemetry, callbacks, relay or uplink; defensive roster guard also prevents self upserts/counts. MeshCore unchanged.
- Existing remote roster rows are not deleted automatically. AXM1: 2 backend regression tests passed; live decoded own-source telemetry after update left existing self row unchanged, matching TX type/size/timing (RX packet ID not logged). Local card and drawer visually accepted. Frontend automated tests not run. Upstream #203 incorporated fixes with authorship preserved; maintainer reported matching-ID RF tests. Historical row cleanup remains separate.

### AXON-014 — Stale nodes in dashboard list and map
- Status: implemented and owner visually confirmed working 2026-12-13; automated JS tests not run.
- cf38bdb adds browser-persisted Online toggle; 0be87af compact signal-bars icon restores one-row controls; 5ad0b28 shares two-hour last-heard criterion between list and map and refreshes map on toggle. Own card and device marker remain independent; no DB deletion. Default off. No radio/backend changes.
- Online means recently heard, not guaranteed connectivity. Existing hop/radio filters still apply; Favorites and search remain list-only. Verify automated tests when a Node.js environment is available.
- Radio now hosts the existing read-only AXON Concentrator Diagnostics directly below Radio Configuration, collapsed by default; placement inspired by KMX415's upstream #217. Configuration → Concentrator retains HAL switching and System Recovery. Diagnostic and HAL status refreshes are independent. Hardware UI verification pending.
- AXON Radio concentrator panel placement visually confirmed on hardware by owner; compacted summary tiles, toolbar, table spacing and explanatory note. Compact layout hardware visual verification pending.
- Compact concentrator panel visually verified on AXON hardware. Radio now uses independent status and radio-detail columns on wide workspaces (1240px+), with the original single-column visual order on narrow workspaces. Layout-only change; wide/narrow device verification pending.
- Packet Detail From/To and traceroute forward/return chips and request target link to the existing node drawer for exact, known protocol-scoped IDs (including the local Meshtastic node). Broadcast, missing/unknown IDs and inferred relay bytes remain plain text; JSON export unchanged. Drawer ignores stale detail responses during navigation. Hardware UI verification pending.
- AXON gateway primary channel PSK is editable via Configuration → Channels (admin only). Base64 keys of 1/16/32 bytes are accepted; blank preserves the current PSK for older clients. Primary changes update runtime crypto, persist in local.yaml and request restart for all consumers; public export still uses the standard public key. Hardware UI verification pending.
- AXON experimental EU_868 plan accepts a custom primary frequency/preset. IF8 tracks the primary; RF1 retains five passive LoRaWAN channels, remaining fixed passive channels are enabled only within a conservative RF window. Original 869.525 MHz LongFast plan is unchanged. BW500 uses zero effective RF0 offset. Custom plan hardware RX/TX verification pending.
- AXON Concentrator diagnostics show CRC-valid packet count and last RX per active IF since HAL start, including traffic with unknown keys. Experimental opt-in Bobcat receive-only IF8 scanner runs as a separate systemd job, stops Meshpoint during scan, writes count/strength-only JSONL to data/axon-rf-scan.jsonl and requests service restoration on exit. It scans selected frequency/preset windows (not continuous spectrum or full protocol identification); hardware scan/recovery validation pending.

- Local RF history: `data/axon-rf-history.sqlite3` stores live per-IF one-minute deltas and scan windows, including empty intervals, with 30-day retention. No packet content or PSK is saved by this history. Read-only CLI summary: `venv/bin/python -m src.cli.axon_rf_report --hours 24`. Dashboard history integration and hardware validation pending.
