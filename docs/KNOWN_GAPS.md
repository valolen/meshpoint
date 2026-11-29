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

## Resolved

Move entries here only after recording the fixing commit and verification results.
