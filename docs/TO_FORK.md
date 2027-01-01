# AXON Meshpoint — TO FORK

Updated: 2027-01-01.

External development watchlist and selective integration ledger. This is NOT the AXON TODO: own inventions, planned features, and defects belong in PROJECT_STATE.md / KNOWN_GAPS.md. Record upstream repository, exact commit, implementation scope, validation, licensing/attribution, and AXON destination before a selective port. Do not merge unrelated code wholesale. A candidate is not an approved or completed port.

## Candidates to investigate / selectively port into AXON

| Priority | Feature | Source | Status |
|---|---|---|---|
| 1 | Per-packet frequency error | [parheliatech/meshpoint_mod c3ab787](https://github.com/parheliatech/meshpoint_mod/commit/c3ab787), [2273ee9](https://github.com/parheliatech/meshpoint_mod/commit/2273ee9) | Adapted in AXON; AXM1 field verified |
| 2 | Directed RF NodeInfo | [KMX415 a19dc45](https://github.com/KMX415/meshpoint/commit/a19dc45) | Adapted into AXON manual discovery; hardware check pending |
| 3 | Survey Controller | [parheliatech/meshpoint_mod 0587984](https://github.com/parheliatech/meshpoint_mod/commit/0587984) | Candidate, not ported |

### Per-packet frequency offset
- Source branch feat/packet-freq-offset, 2026-12-02. Carries SX1302 measured frequency error into SignalMetrics.frequency_offset_hz for plugins; upstream leaves it out of to_dict, so API/MQTT payloads are unchanged.
- Reported sign: receiver channel center minus transmitter; positive means transmitter below center. Author reports verification with known TX shifts. Not independently replicated by AXON.
- AXON implementation: existing signed HAL RX field, CRC_OK LoRa only; nullable local SQLite columns in packets and lorawan_frames; local Packet Detail (including RF packets marked Via MQTT). Zero is measured, legacy rows and non-measuring sources are unknown. No change to ctypes ABI, tuning, MQTT/upstream serialization or automatic correction. Sign follows parheliatech and upstream [#224](https://github.com/KMX415/meshpoint/pull/224); verify on Bobcat before treating it as calibrated. Mock HAL, migration, API and frontend tests passed locally. AXM1 live verification on 2027-01-01: SQLite and Meshtastic Packet Detail match (−685 Hz); JSON export includes −884 Hz; LoRaWAN Packet Detail displays +6 Hz. Independent calibration/sign verification remains outstanding.

### Directed NodeInfo
- Source feat/v0.8.1, 2026-11-29. Channel-encrypted directed native RF NodeInfo request/reply with correlation, cooldown and stale-response guards; no PKI-only or MQTT bridging in that feature. Author reports four public/private RF exchanges passed.
- AXON comparison: existing manual NodeInfo/Position already supported directed requests on the primary channel, a 10 s global cooldown and TX-only feedback. Adapted the useful #171 features into the existing API and drawer rather than importing a second action. Reviewed #164 guard fix [54fe07b](https://github.com/KMX415/meshpoint/commit/54fe07b): AXON checks active RF provenance and the captured decryption-key digest, then rechecks the configured key and radio context before queued/worker TX. Strict selection uses configured Meshtastic indices, not the combined Meshtastic/MeshCore crypto table. Correlation is local, RF-only, including Position (AXON extension); legacy untracked client replies outside active dashboard exchanges retain existing handling. No automatic Position reply, companion or MQTT bridging. See PROJECT_STATE.md for limits and validation.

### Survey Controller
- Source feat/survey-controller, 2026-12-02. Opt-in time-limited survey/park/discover jobs, per-step frequency/BW/SF/sync/dwell, authenticated raw-frame API/SSE including CRC states. Author reports TX blocked while job active and normal pipeline restored on completion/cancel/error/watchdog.
- Proposed AXON destination: optional diagnostics under Concentrator, not normal passive LoRaWAN capture. Temporarily interrupts regular Meshtastic reception; must not interrupt Recovery unexpectedly. Assess single HAL ownership, watchdog restoration, data minimization, duty/legal constraints, compatibility with dual sync and independent recovery design. Do not port until explicit decision.

## Already present in AXON — do not reimplement

- Traceroute History by node, including origin/target/transit, request/reply, timestamp, pagination/Show more. Confirmed AXU1 screenshot 2026-12-10. Upstream history commits 6ec6f26, f996888, ae6e618, 557c27a are reference only, not a missing feature.
- Read-only IF/RF channel view and LoRaWAN IF capture already present. javastraat [88a6fff](https://github.com/javastraat/meshpoint/commit/88a6fff) logs receive-channel tuning, keeps per-packet IF and validates explicit RF chains; compare only for missing metadata/validation before any port. No claim that every ordinary Meshtastic packet already persists IF.
- Native service preamble 16 and relay identity work already addressed in project history; compare exact behavior before importing upstream fixes.

## AXON-originated work adopted outside our fork

| AXON contribution | Destination | Evidence | Integration state |
|---|---|---|---|
| RF traceroute | KMX415/meshpoint feat/v0.8.1 | [8403f02](https://github.com/KMX415/meshpoint/commit/8403f02): explicitly credits valolen and retains authored commits | Present in RC; RF-only, not our MQTT extension |
| RF mapping | KMX415/meshpoint feat/164-rf-mapping | [16f44ec](https://github.com/KMX415/meshpoint/commit/16f44ec): builds on preserved valolen RF-mapping commits; [1601984](https://github.com/KMX415/meshpoint/commit/1601984) integration candidate | Separate candidate, not merged into main/RC as of reviewed head |
| Traceroute implementation in downstream | javastraat/meshpoint main/upstream-sync | [2d7a4b2](https://github.com/javastraat/meshpoint/commit/2d7a4b2) cites upstream v0.8.1 #170 | Indirect adoption via upstream; no assertion of direct AXON cherry-pick |

## Other observed external changes (watch only)
- KMX415 feat/v0.8.1 head 9866d0b (Dec 3): backup/restore and plugin persistence fixes. Main head 4e78804 (Nov 24). Assess applicable maintenance fixes independently.
- KMX415 feat/173-regions e68fd69: MY_919, JP, TW, TH; not current EU_868 priority.
- KMX415 feat/pimesh-device-roles cdb2d23 (Sep 26): PiMesh-specific roles, not proof of native SX1302 role parity.
- JoseJX/meshpoint meshcore_restart_delay 5ae9165 (Dec 8): configurable reset retry delay for MeshCore; not current focus.
- PhatGlitch main 4dbb5d1: own update URL. themcfarland main matches upstream main at reviewed head.
- javastraat main/upstream-sync a82f732 (Dec 1): active development including traceroute, RF mapping and UI polish.

Review scope: five recently active public forks plus selected upstream branches, not exhaustive enumeration of all forks. Commit descriptions and branch heads reviewed; full diffs and tests not independently audited. No external runtime code imported by this documentation change.

### Selective port — update reconnect (2026-12-15)
- KMX415/meshpoint [3ec6701b](https://github.com/KMX415/meshpoint/commit/3ec6701b): process boot token, reconnect gating, versioned bookmarked dashboard, targeted tests. Adapted into AXON without merging upstream; existing Live Output and Software/DOCS handling retained. Source implementation only; tests and hardware verification pending.

### Selective port — native duty airtime (2027-01-01)
- KMX415/meshpoint [#244](https://github.com/KMX415/meshpoint/pull/244), [c8787bd](https://github.com/KMX415/meshpoint/commit/c8787bd76f7853a609dc4863d0941a9a753b17ba): correct legacy SX1302 HAL LDRO airtime overestimation for native Meshtastic SF11/BW250, SF11/BW500 and SF12/BW500. Apply only when the HAL value matches the old formula and frame parameters match the native format. Leave already-corrected and other valid estimates intact; reject unavailable/invalid airtime rather than charging a guessed value. Duty limits, raw HAL completion timeout, Recovery and RF configuration unchanged. Local regression suite passed. AXM1 field verification on 2027-01-01: native relay of 45 bytes logged corrected 602 ms (legacy 641 ms); telemetry, MQTT downlink and traceroute TX succeeded. Independent RF-duration measurement and duty-limit saturation testing remain outstanding. See PROJECT_STATE.md for details.
