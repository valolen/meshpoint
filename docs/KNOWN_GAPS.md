# AXON Meshpoint — Known gaps and backlog

Living register of defects, missing functionality and compatibility gaps discovered during development and field testing. Keep entries here until verified fixed; record source evidence, intended behavior, implementation commits and test results. This is separate from PROJECT_STATE.md, which tracks current deployment and development milestones. Priorities are not a release schedule.

## Open

### AXON-001 — Server-side Favorites and CLIENT_BASE
- Status: confirmed gap; planned.
- Evidence: frontend/js/meshpoint_node_favorites.js stores favorites in browser localStorage (meshpoint.nodeFavorites, maximum 200). Existing web stars are visual only and do not inform native relay. No persistent favorite field was found in the previously inspected NodeDB components.
- Expected: existing SQLite NodeDB is the canonical source; web, TCP and BLE share favorites; standard NodeInfo.is_favorite and authorized admin operations; migrate existing browser selections without losing or overwriting server data.
- Related but separate behavior: verify upstream CLIENT_BASE relay semantics and implement/test favorite-aware relay policy, including deduplication and duty-cycle safeguards. Do not equate role advertisement with implemented behavior.
- Acceptance: persistence after restart, cross-client synchronization, migration and controlled relay tests.

### AXON-002 — OK_TO_MQTT on own outgoing packets
- Status: confirmed serialization gap; planned.
- Evidence: src/transmit/meshtastic_builder.py::_serialize_data serializes portnum, payload and optional request_id but does not serialize Data.bitfield. src/relay/mqtt_publisher.py checks decoded ok_to_mqtt for foreign Meshtastic packets. No equivalent global configuration was found in the inspected configuration.
- Expected: an explicit configurable policy for whether other gateways may publish our own RF packets to MQTT, distinct from local MQTT enable and per-channel uplink/downlink. Verify upstream protobuf bit semantics and defaults before implementation. Apply consistently to applicable locally generated packets; do not alter foreign relayed packets or weaken private-channel safeguards.
- UI/API: web LoRa setting, truthful TCP/BLE config readback; config writes only after the agreed readback validation and authorization work.
- Acceptance: protobuf/encrypted round-trip tests for enabled/disabled, field verification with another gateway, privacy regression tests. Do not infer this setting from MQTT connection or uplink state.

### AXON-003 — Native Meshtastic device roles and rebroadcast policy
- Status: confirmed configuration gap for native gateway; planned.
- Evidence: inspected src/config.py (TransmitConfig and RelayConfig), src/api/routes/config_routes.py and src/transmit/nodeinfo_broadcaster.py. Native configuration exposes relay enabled, rate, burst and RSSI thresholds, but no configurable Meshtastic device role or rebroadcast_mode. Client API currently does not send DeviceConfig; MeshDeck displays default CLIENT / ALL, which are not evidence of actual configured policy.
- Expected: study upstream role and rebroadcast semantics; define supported roles and their actual behavior for SX1302 gateway; persist a single canonical configuration, expose it in web UI and report it via standard DeviceConfig and NodeInfo. Do not advertise roles whose behavior is not implemented. Preserve existing relay safeguards and provide explicit migration/default behavior.
- Related: AXON-001 covers server-side favorites and CLIENT_BASE favorite-aware relay behavior. Coordinate implementation with that item rather than duplicate it.
- Owner-approved initial role scope: CLIENT (normal relay behavior), CLIENT_MUTE (no forwarding of other nodes' packets), CLIENT_BASE (favorite-aware relay priority), ROUTER (priority relay behavior). Implement exactly these four initially; defer other roles. Verify each against upstream firmware semantics, including duplicate cancellation, hop handling, timing and duty-cycle constraints. CLIENT_BASE depends on AXON-001. No role should be advertised as supported until its behavior is implemented and tested.
- Acceptance: role-specific controlled relay tests, readback consistency and persistence; existing traffic and duty-cycle regression tests. Configuration writes from TCP/BLE remain deferred pending accurate readback and authorization.

## Resolved

Move entries here only after recording the fixing commit and verification results.
