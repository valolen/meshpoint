# AXON / Bobcat — PROJECT_STATE

Updated: 2026-12-13. Living handover for the Bobcat ("Бобик") project.
Read this first when continuing in a new ChatGPT conversation. This is the AXON fork's state, not an upstream release announcement.

## 1. Working rules and source of truth
- Track newly discovered defects and missing functionality in [KNOWN_GAPS.md](KNOWN_GAPS.md); keep it updated alongside this handover, and distinguish confirmed gaps from hypotheses.
- Repository: https://github.com/valolen/meshpoint ; upstream: KMX415/meshpoint, base v0.8.0, AGPLv3.
- All current development stays in **axon-multichannel**. Do not create additional branches without explicit agreement; axon-client-api was briefly considered, then abandoned as the working branch.
- Latest source checkpoint before this documentation update: 4aeda29 (adaptive raised Nodes dashboard layout). Earlier sections are historical; prefer the latest dated milestone.
- Own roadmap and gaps stay in PROJECT_STATE and KNOWN_GAPS. External code candidates and upstream adoption are tracked separately in [TO_FORK.md](TO_FORK.md).
- GitHub connector can read and write this repository. Inspect actual source before implementing or claiming a feature is complete. A commit on GitHub does not mean it is deployed to Bobcat.
- Work in Russian with the owner, one executable shell command at a time; analyze its output before giving the next. Take initiative, warn immediately before a live change, preserve working functionality and local settings.
- Mark features as source-implemented, field-tested, or planned; distinguish test results from assumptions. Keep this document current after each meaningful milestone, including latest deployment/test results and next task.
- This is a public repository: no PSKs, API tokens, passwords, private coordinates, local databases, raw private packet contents or identity private keys. Local host addressing and individual device identifiers should be obtained from the owner/current host rather than published here.

## 2. Objective and hardware
Repurpose cheap Helium-era Bobcat Miner 300 units as AXON Meshtastic base stations, native RF transceivers, local network monitors, MQTT bridges and passive LoRaWAN monitors. Prefer local-first architecture, protocol isolation and independent multi-site operation. Native SX1302 operation does not require an external SX1262.
- Primary unit: Bobcat Miner 300 G295 (29X), Rockchip RK3566 aarch64, SX1302 concentrator; G295 guide lists 2 GB RAM and 64 GB eMMC. Wi-Fi and Ethernet available.
- First unit cost EUR 20; second unit purchased EUR 27 including delivery. Two units (AXM1 and AXM2) are now deployed and field-tested; five Bobcats total are available, four for the owner and one for a friend.
- Hostname bobcat-29x; recorded OS Armbian-unofficial 26.02 rolling, Debian 12 bookworm, kernel 6.18.4-current-rockchip64.
- SPI devices /dev/spidev5.0 and /dev/spidev5.1; concentrator on 5.0. Overlay spi5-m1. G295 GPIO 149 reset, 147 TX amplifier rail. Do not apply G285 wiring recipe to G295.
- G295 installation details: [BOBCAT-300.md](BOBCAT-300.md). The guide's upstream clone/update instructions must be adapted to AXON branch, not main.
- Keep linux-image-current-rockchip64, linux-dtb-current-rockchip64 and linux-u-boot-bobcat-29x-current held. Avoid generic apt upgrade and installer distro upgrades; preserve board-specific systemd drop-ins and SPI/GPIO preparation.
- Service meshpoint; install directory /opt/meshpoint, virtualenv /opt/meshpoint/venv, local configuration config/local.yaml. Web dashboard default port 8080.
- Setup wizard initially did not detect LoRa hardware; manual host/SPI preparation and libloragw HAL compilation were needed. Native SX1302 RX/TX subsequently worked. Fully automatic installation is not validated.
- Local node short name AXM1. Meshtastic region EU_868, active LongFast preset. Identity and coordinates configured locally. MeshRadar registration and MQTT configured.
- A meshtasticd installation was also explored via scripts/install_meshtasticd.sh with /etc/meshtasticd/config.yaml; do not assume it is the active native concentrator backend or that two services can safely own the same SPI hardware.

## 3. Native radio and multichannel
LongFast native TX/RX field-tested. HAL Meshtastic sync word 0x2B; active profile 869.525 MHz SF11 BW250. The original experimental private-sync multichannel plan documented in README:
| IF | RF | MHz | BW kHz | SF |
|---|---|---:|---:|---|
| 0 | 0 | 869.4625 | 125 | multi |
| 1 | 0 | 869.5875 | 125 | multi |
| 2 | 1 | 867.9 | 125 | multi |
| 3 | 1 | 868.1 | 125 | multi |
| 4 | 1 | 868.3 | 125 | multi |
| 5 | 1 | 868.5 | 125 | multi |
| 6 | 1 | 868.7 | 125 | multi |
| 7 | 0 | 869.0 | 125 | multi |
| 8 | 0 | 869.525 | 250 | 11 |
RF centers 869.525 and 868.300 MHz. Original opt-in environment MESHPOINT_MULTICHANNEL_RX=1, MESHPOINT_MULTISF_MASK=0xFE, MESHPOINT_DEBUG_RX=1. These are historical documented settings, not a guarantee of current effective configuration. The subsequent passive public-sync LoRaWAN mode is distinct; check live config/source before changing modes or assuming simultaneous reception. Additional IF private-sync detections were initially CRC failures, not identified traffic. Native TX uses active profile, not arbitrary independent service channels. Observe spectrum, power and duty-cycle rules.
Off-profile observations stay local; do not feed active mesh relay, MQTT, node updates or upstream.

## 4. Meshtastic, MQTT and privacy
Verified field work per AXON README dated 2026-11-27:
- Native RF TX/RX, private-channel messaging, public MQTT POSITION interoperability, direct/multihop native RF traceroute, private RF/MQTT traceroute bridging, local MQTT traceroute delivery.
- Per-channel Uplink, Downlink and own POSITION precision under Configuration > Channels; Save Channels persists channel and MQTT settings. Restart for MQTT policy changes. Global MQTT enable is separate.
- MQTT root msh, example region EU_868/LT. Downlink subscribes to msh/<region>/2/e/<channel>/+ for explicitly enabled channels. Validate envelope, channel/key; reject retained, own and looped messages; bounded queue and recent source/packet-ID cache; duty-cycle limited native RF.
- Foreign RF uplink requires OK_TO_MQTT; private eligible traffic preserves original ciphertext/source/packet ID. No private plaintext JSON or Home Assistant mirror. Eligible private traffic includes broadcast TEXT/POSITION/NODEINFO/TELEMETRY and channel-encrypted directed TRACEROUTE/ROUTING.
- Public own position precision capped at 15 bits; private 1–32 bits; 0 disables output. Private own positions generated independently, unique IDs, directly to MQTT. 32-bit publish accepted locally; independent receipt not yet verified. Official MapReport precision separate.
- Locally addressed MQTT packets delivered/stored locally with capture source mqtt, no fabricated RF metrics, no unnecessary RF retransmission. Own private traceroute sends original encrypted probe to MQTT as well as native RF attempt; echo suppression.
- MeshRadar allowlist separate from MQTT: Configuration > Advanced > MeshRadar public channels, default LongFast. Upstream requires native concentrator, broadcast, successful default public-key decode and matching allowed channel hash; private/unknown/direct/ambiguous excluded. Public-only packet statistics separate from local mixed roster. Remote log retrieval and remote apply-update handlers disabled. Device registration/basic heartbeat and official MQTT MapReport are separate paths.
- Private-channel exclusion and public text delivery field-tested. AES-CTR is not authenticated encryption; successful decoding/hash match is not sender authentication. Local MQTT client acceptance is not end-to-end delivery.
- Open: decoded-envelope downlink, broader directed TEXT/PKI MQTT interoperability, shared RF/MQTT dedup beyond tested paths, ACK/retry and public downlink interoperability, ongoing privacy validation. Own endpoint-only private-channel PKI DM is now implemented and field-tested; see the 2026-12-06 milestone below.

## 5. Traceroute, NodeDB, frontend and map
- Local SQLite NodeDB, web UI, MQTT, MeshRadar reported operational on Bobcat. Store true received coding rate, unknown for older captures; prefer actual RF observations for node signal display.
- Native traceroute channel selectable, hop limit 0–7; matches source/destination/request ID; forward/return routes, per-hop SNR (quarter dB converted to dB), unknown-hop placeholders, capture source, elapsed time including polling; searchable node drawer history including origin/target/transit.
- Dashboard: resizable map/node panel, local-node indicator, direct-hop display, packet-column filters, sender/relay filters, improved messaging layout. Map: node markers/names, stale styling, toggle topology and experimental coverage samples. Topology based on recent traceroute/neighbor observations, not proof of actual coverage. Mixed RF/MQTT attribution still needs tests.
- Latest source change 2026-11-29: compact **Msg | Map | Trace** quick actions directly on node cards, owner chose second compact layout. Icons and three equal columns. Message opens existing messaging; Map centers on known position; Trace uses existing traceroute. Map disabled if no position; Msg disabled for local node; Trace limited to remote Meshtastic 8-hex node ID. Clicks stop propagation so they don't open drawer. Existing detailed drawer remains. Files frontend/css/node_cards.css, frontend/js/app.js, frontend/js/node_cards.js. Commit c791c50. Browser/deployment validation not yet recorded.
- Documented API endpoints:
  - POST /api/messages/traceroute/{destination}?channel=1&hop_limit=4
  - GET /api/messages/channels
  - GET /api/packets/traceroutes/{node_id}?limit=10&offset=0
  - GET /api/analytics/topology?hours=24
  - PUT /api/config/channels/mqtt
  - PUT /api/config/upstream/channels

## 6. Passive LoRaWAN RF monitor — working on hardware
New local-only passive monitor after the README's 2026-11-27 status. Screenshot from owner 2026-11-29 shows real captured frames, not synthetic test data. Public sync 0x34; CRC accepted by radio. Do not confuse this monitor with an active LoRaWAN gateway/network server or with Meshtastic MQTT. No LoRaWAN TX, forwarding, MQTT or MeshRadar export in this passive path. Simultaneous private/public sync reception is not established by this screenshot.
- Source: src/decode/lorawan.py, src/decode/lorawan_networks.py, src/models/packet.py (Protocol.LORAWAN and RawCapture.if_chain).
- Local lorawan_frames table stores timestamp, IF, frequency, SF, BW, coding rate, RSSI, SNR, frame type, header JSON and raw payload. Periodic prune: 7 days or 20,000 retained frames. UI recent frames limited to latest 100.
- Decode visible structural headers only: join_request (JoinEUI, DevEUI, DevNonce), join_accept (opaque), data uplink/downlink (DevAddr, FCnt16, FOpts length, FPort if present, encrypted payload size), rejoin types, proprietary/unknown. Malformed structures become unknown. MIC not verified; application payload and join accept not decrypted. CRC_OK is not authentication.
- Device table aggregates observed DevEUI and DevAddr separately, first/last heard within retained data, frame counts, up/down/join counts, latest RSSI/SNR, frequency set and FPorts. No inferred DevEUI–DevAddr association, no verified unique physical device count, no location inferred. A join_accept has no exposed device identifier in this parser.
- Network / NetID labels from selected public DevAddr allocations, not authenticated operator identities. Registry includes Helium Foundation 00003C (78000000–79FFFFFF), Minol ZENNER Connect, Amazon, Semtech, SoftBank, Tektelic, Digita and Netmore. Unknown prefixes remain unknown.
- Screenshot checkpoint: 61 retained frames: 15 confirmed_up, 25 join_accept, 16 join_request, 5 unconfirmed_down; 11 observed identifiers (5 DevAddr, 6 DevEUI). All five displayed DevAddr match Helium allocation. All shown frames SF12/BW125/CR4/5. Uplink FPort 192. RSSI approximately -102 to -117 dBm; minimum displayed SNR -22.8 dB. Frequencies observed include 867.9, 868.1, 868.3, 868.5 and 868.7 MHz; consult live data for full channel list. Repeated joins are observations, not proof of device faults or identity relationships.
- Tests on Bobcat passed after pull:
  cd /opt/meshpoint && venv/bin/python -c 'import runpy; t=runpy.run_path("tests/test_lorawan_devices.py"); [(f(), print(n, "OK")) for n,f in t.items() if n.startswith("test_")]'
  test_identifiers_are_separate_and_retained_frames_aggregated OK
  test_network_prefix_matches OK
- Do not overinterpret RF capture direction as proof of the sender's location or network ownership. Further validation of mode switching, long-term capture and multi-concentrator operation remains useful.

## 7. Meshtastic client API / BLE / TCP — incomplete
Goal: connect standard Meshtastic iOS app directly to AXM1 via BLE and/or TCP port 4403, not simply access the web dashboard. Keep using axon-multichannel. BlueZ installed; hci0 reported BLE Central/Peripheral capability. nRF Connect on iPhone saw AXON-AXM1 and connected; GATT generic services 1800, 1801, 180A were observed. This does not demonstrate Meshtastic-specific GATT services or successful app handshake.
Implementation and field validation (2026-11-29):
- Shared client session in src/client_api/session.py; TCP framing/listener in src/client_api/tcp.py; lifecycle integrated in src/api/server.py with existing PipelineCoordinator, NodeRepository, TxService and ChannelHashResolver. No separate NodeDB or PKI. Meshtastic Python 2.7.11 confirmed on Bobcat.
- Commit 4399873: opt-in read-only TCP listener, ToRadio.want_config_id and FromRadio identity/config/node snapshot/config_complete_id. Enabled on Bobcat via /etc/systemd/system/meshpoint.service.d/client-api.conf (MESHPOINT_CLIENT_TCP=1). Port 4403 listening; MeshDeck connected, displayed local AXM1 and 104 nodes. Loading indicator was still visible in initial screenshot despite roster display.
- Commit fb10ef2: live decoded inbound traffic for local destination or known broadcast channels, richer NodeInfo, channel names and client cleanup. Both focused tests (test_client_api_tcp.py and test_client_api_rx.py) passed on Bobcat. MeshDeck screenshot after restart confirmed live POSITION_APP reception with real RF SNR/RSSI and hop fields; hardware, SNR, hops and battery appeared in node roster. No full regression test or iOS Meshtastic handshake yet. TCP is unauthenticated, opt-in and limited to private IPv4/loopback peers; use only trusted networks. Channel PSKs are intentionally not exported.
- Next agreed implementation: outbound messages and traceroute through existing TxService, preserving/correlating client packet IDs with on-air IDs, ACKs and request IDs; test MeshDeck end to end. Then complete configuration/management compatibility and shared BLE GATT transport; test official iPhone app. Do not claim sending works just because a client reports a request sent.
- Favorites and CLIENT_BASE (planned, not implemented): source inspection of frontend/js/meshpoint_node_favorites.js confirmed favorites are browser-local localStorage under meshpoint.nodeFavorites, capped at 200. No favorites field found in Node model, NodeRepository, SQLite schema or node routes. Existing web stars therefore do not influence server relay behavior. Checked RelayManager, native relay wiring, config and reply-hop policy: no explicit CLIENT_BASE/favorites handling found there. Role advertisement alone is not evidence of firmware-equivalent behavior.
- Future favorites work: make existing SQLite NodeDB the canonical persistent source; preserve/migrate browser favorites without losing existing selections or silently overwriting server state; expose authenticated web management and standard Meshtastic NodeInfo.is_favorite plus applicable admin commands over authorized TCP/BLE sessions; synchronize updates across clients. Confirm actual protobuf and client support before implementation. Separately study upstream CLIENT_BASE relay semantics and implement/test favorite-aware retransmission policy against them, including normal relay behavior, dedup and duty-cycle safeguards. Do not change relay policy merely by adding stars. Owner agreed to record this work but continue the previous Client API plan first.

## 8. Safe operational workflow
Read-only checks, one at a time as needed:
    cd /opt/meshpoint && git status --short --branch
    cd /opt/meshpoint && git log -1 --oneline
    systemctl status meshpoint --no-pager
    systemctl cat meshpoint
    journalctl -u meshpoint -n 100 --no-pager
    ls -l /dev/spidev*
    apt-mark showhold
Before changing software, check branch/origin and local modifications, back up configuration, identity and SQLite securely, keep board overrides. Do not blindly rerun install.sh. Source-only update:
    cd /opt/meshpoint && git pull --ff-only origin axon-multichannel
    cd /opt/meshpoint && venv/bin/python -m compileall -q src
    sudo systemctl restart meshpoint
Restart only when runtime code/config changes require it; documentation-only commits do not require restart. Hard-refresh browser after frontend changes. For HAL changes, inspect build requirements separately. Review logs and test real RF both ways after radio changes.
Existing focused 29-test suite for private position/broadcaster/resolver/MQTT passed before later downlink changes; not a current full regression suite. Separate local diagnostic monitor reported deployed, not supported installer component.

## 9. Next work / roadmap
1. Verify current Bobcat deployed commit, inspect quick actions in browser, verify Msg/Map/Trace and drawer behavior (no evidence of post-commit deployment yet).
2. Continue passive LoRaWAN monitoring and validate independent protocol paths, retention and classification; preserve local-only privacy.
3. Bring up second Bobcat using reproducible G295 procedure, then controlled extra IF and multi-site tests. Check actual board revision first.
4. Continue the active TCP/BLE Client API plan in section 7: outbound messaging and traceroute first, then configuration and BLE; verify with MeshDeck and real iPhone. Server-side favorites and CLIENT_BASE relay semantics are recorded follow-up work.
5. Improve shared RF/MQTT dedup, ACK/retry, mixed traceroutes and public downlink. Explore authenticated inter-concentrator service channel and unified private multi-site mapping. These are open goals, not delivered features.
Priority can be changed by owner; this ordering is a handover suggestion, not an agreed release schedule.

## 10. References and limitations of this handover
- [AXON README](../README.md): architecture, RF plan, MQTT/privacy details and field tests as of 2026-11-27.
- [Bobcat install guide](BOBCAT-300.md): board preparation and revision-specific notes.
- [LoRaWAN parser](../src/decode/lorawan.py), [allocation registry](../src/decode/lorawan_networks.py), [device tests](../tests/test_lorawan_devices.py).
- Milestone tags axon-traceroute-v1, axon-map-topology-v1, axon-radar-privacy-v1.
- Owner's earlier installation/development chat, pasted Bobcat test output and 2026-11-29 monitor screenshot are the basis for field notes. Some older details are from retained conversation summaries, not complete logs. Live SSH access, actual current config, exact current HAL mode, second unit and complete test suite were not inspected for this document. Never fill these gaps by guessing.

## 11. POSITION timestamp fix (2026-11-29)
T1000/iOS Position Log for AXM1 showed 55 points with visible timestamps at Unix epoch, alternating coordinate precision and historical altitude values 25/142 m. Source inspection confirmed the common RF/private MQTT POSITION builder omitted both time fields. Set Position.time and Position.timestamp from the same current Unix seconds in src/transmit/meshtastic_builder.py; add encrypted round-trip regression for default and explicit precision modes. No altitude or coordinate policy changes. **Verified on hardware (2026-11-29):** deployed commit 85b4790 to Bobcat, ran all four tests in test_private_position_builder.py (0.042 s, OK), restarted meshpoint, and owner confirmed that the timestamp issue in the T1000 app was corrected. Existing iOS history is not retroactively corrected. Inspect altitude provenance separately if new reports still disagree.

## 12. Mobile interface (2026-11-29)
Owner requested mobile usability improvements in axon-multichannel, no additional branch. Stage 1 source commit 5351fe8 adds phone-only CSS (max-width 767px) in frontend/css/responsive.css: dynamic viewport height, dashboard scroll and padding, two-row horizontally scrolling stats, bounded map/node/feed heights, larger touch controls, all packet columns reachable via local horizontal scrolling, full-width node drawer. Desktop styles and backend unchanged. Source change only; iPhone Safari and desktop regression checks pending. Next stages: bottom navigation, dedicated Nodes view, messaging, LoRaWAN, configuration, PWA. Update existing installation and hard-refresh; confirm whether service restart is necessary for asset cache behavior. Do not mark mobile UI as validated until owner tests it.

Mobile stage 1: iPhone screenshot after restart confirmed the two-row statistics and viewport width corrections. Map overlays still occupied much of the map; hamburger had a separate tall row. Follow-up makes legend toggleable/collapsed on phones, uses Leaflet's compact layers control on phones, adapts on breakpoint changes, enlarges touch targets, and combines hamburger with the topbar. Desktop legend/layers remain expanded. Follow-up visual validation pending.

Mobile map follow-up: owner confirmed the compact header/map improvement, but reported inability to close expanded legend on iPhone. The bottom-left legend toggle previously moved upward when opened; this is a plausible cause, not a confirmed browser diagnosis. Move the toggle below the scrollable legend content, keep its bottom anchor stable, show explicit Close legend × label, constrain content height and stop click propagation. Desktop legend remains visible with toggle hidden. Receiver/browser validation of this fix pending.

Mobile legend close fix confirmed by owner. Messages stage: owner screenshot showed conversation list restricted to upper portion and empty placeholder occupying remaining screen. Phone layout now switches between full-height conversation list and selected thread, with explicit back button. No autofocus on phone to avoid opening keyboard on thread selection; 16px compose/search input, touch controls. Back clears selection and draft; switching recipients clears previous draft to prevent accidental cross-recipient sending. Generation guards reject stale conversation/history fetch responses after switching. Desktop two-pane layout retained. Source committed; iPhone keyboard, list/thread navigation, send/read and desktop tests pending.

Mobile acceptance (2026-11-29, after commit 0fb5a3c): owner confirmed that Messages and the overall mobile interface are significantly improved; remaining sections are currently satisfactory. Legend close fix also confirmed. Pause further mobile redesign (bottom navigation, standalone Nodes, LoRaWAN cards, configuration redesign and PWA remain optional future work). No exhaustive keyboard/send or desktop regression test was reported; do not claim those separately verified. Shared viewport/header CSS likely contributed to improvements across sections.


### Client API text TX — source implementation
Native TEXT_MESSAGE_APP submission through existing TxService, with separate opt-in MESHPOINT_CLIENT_TCP_TX=1 (trusted LAN only), generated on-air IDs, bounded client-ID correlation for incoming direct routing ACKs, duplicate suppression, QueueStatus and existing MessageRepository storage. No client-supplied RF source/nonce, arbitrary ports, config writes or traceroute TX accepted. Existing native TX duty checks remain in force. Focused test added; hardware validation and broadcast ACK semantics pending. Client hop limit currently uses configured TX hop limit. BLE and traceroute remain next steps.


### Client API TX field checkpoint and traceroute extension
Owner confirmed after deploying 1c65060: TCP/RX/TX focused tests passed; personal messages and private-channel messages work in MeshDeck. Separate ACK indicator and web message persistence not explicitly confirmed. Source extension adds native TRACEROUTE_APP requests via existing TxService.send_traceroute, including its existing MQTT bridge, with allocated RF ID correlated to client request ID before transmission. Empty route request only; rejects broadcast and injected route content. No change to native trace construction or relay. Client zero hop field uses configured default. Focused test added; actual MeshDeck trace and return route pending. Favorites and CLIENT_BASE remain planned separately.


### Client traceroute field checkpoint and duplicate response fix
Owner confirmed TCP/RX/TX/TRACEROUTE focused tests passed on bc45375; MeshDeck displayed successful native traceroute results. Logs showed one transmitted request followed by direct and relayed return variants sharing the same request ID, for two targets. MeshDeck displayed the later variant as third-party traceroute after completing its pending request. ClientSession now suppresses additional local traceroute responses by original request ID, source and destination for a bounded 10-minute window. This is first-valid-response behavior at the client adapter only; alternative RF path collection, native relay, web trace history and MQTT are unchanged. Test extended; field validation pending. Final-hop SNR presentation in standard client remains a separate issue to verify.


### Client traceroute dedup field acceptance and final SNR
Owner verified dae718f with all four focused tests passing and two MeshDeck traces: exactly one result per request, both direct forward and return paths; forward SNR displayed, final return SNR Unknown. Client adapter now completes the last return SNR sample on its own RouteDiscovery protobuf copy when a local response has exactly one missing return sample and a finite measured RF SNR in quarter-dB range. MQTT and already-complete or incomplete-intermediate paths are not fabricated. Original payload, NodeDB, native trace, relay and web history untouched. Regression tests added; deployment/field validation pending.


### Client API configuration readback
Owner confirmed five focused tests passed on 744408f and MeshDeck displayed one direct trace result with both forward and return SNR. Multi-hop final SNR field verification still pending. Settings screenshot showed EU_868, 869.525 MHz, SF11/BW250/CR4/5 and hop limit 4 correctly, but TX power 22 instead of web-configured 27 and TX enabled unchecked. Source confirmed native TxService and web transmit route use config.transmit.tx_power_dbm, not config.radio.tx_power_dbm. Client LoRa readback now uses transmit power/enabled and matching preset metadata, with explicit modulation mode retained. No actual RF power or configuration writes changed. Test added; deployment verification pending. Remaining config sections require field-by-field mapping; unsupported features must not be presented as working, and secrets must not be exported over unauthenticated TCP.


### Channel configuration readback
Six focused Client API tests passed on b25bb91. Owner screenshot showed correct channel names but absent MQTT uplink/downlink and position precision. Extracted existing dashboard channel-policy calculation into src/relay/channel_policy.py and reused it in ClientSession, preserving public-key precision cap and legacy defaults. Private PSKs remain withheld on unauthenticated TCP; only the standard AQ== public key is advertised. Global LoRa OK_TO_MQTT is not mapped to MQTT enable: foreign packet publishing checks incoming decoded ok_to_mqtt; no equivalent global configuration was found. No writes or RF behavior changes. New focused test pending Bobcat execution. Continue accurate configuration readback before writes, per owner.


### Additional configuration readback
Owner confirmed channel settings correct in MeshDeck after f7c27cb, all seven focused tests passed. Added native User identity hardware model PORTDUINO (same constant as periodic NodeInfo broadcaster), local public PKI key from existing crypto service, and corrected remote NodeDB public-key decoding from hex. Firmware version remains in standard FromRadio.metadata; whether MeshDeck's User screen consumes metadata needs field verification. Added PositionConfig interval and fixed-position mode from existing broadcast config, GPS mode from active LocationSource and GPS update interval only for live source. Coordinates remain in local NodeInfo.position, not fabricated config fields. Bluetooth explicitly disabled until Meshtastic GATT exists. Added MQTT module config readback using configured broker/port/user/TLS/JSON and actual topic prefix helper; password withheld, global encryption switch not mapped because publisher uses mixed envelope types, proxy unsupported. No configuration writes. Test added; deployment and MeshDeck UI verification pending. AXON-001 and AXON-002 remain open.


### AXON offline RF diagnostic (2026-11-30)
Second Bobcat 29X installed with independent identity and dual-sync HAL. Owner confirmed normal LongFast message from AXM2 received by AXM1. Both observed passive LoRaWAN traffic. Controlled IF4 trials using static Semtech TX tool and standalone wrapper reported TX completion but no receiver evidence; cause unresolved. Added offline scripts/rf_test.py with dry-run default, single-shot TX, explicit gain/sync/SF/BW/preamble, Bobcat GPIO reset, service inactivity guard and tests; docs/RF_TEST.md describes control-first procedure. No hardware validation of new tool yet; no change to normal Meshpoint RF behavior.


### Multi-SF RX preamble experiment (2026-11-30)
RF diagnostic tests passed 4/4 on AXM2; control IF8 received CRC_OK, SF11/BW250, size 16, RSSI -67.4 dBm. No confirmed controlled extra-IF reception yet. Adapted upstream KMX415 cc959076 register write/readback into opt-in MESHPOINT_MULTISF_PREAMBLE (8/10/16/18), default untouched. Test on receiver only; compare public-sync TX with identical parameters before/after. LoRaWAN compatibility and hardware validation pending. Both service RX and TX preamble remain unchanged.


### Controlled dual-sync RF acceptance (2026-11-30)
AXM1 deployed 47cafd44 with a separate systemd preamble.conf setting MESHPOINT_MULTISF_PREAMBLE=16; startup verified both Multi-SF and service RX preambles at 16. AXM2 offline diagnostic from 48f8ad6, four software tests passed. Earlier IF4 SF11 BW125 public-sync TX with preamble 16 produced no RX evidence; subsequent trials after RX override yielded the following CRC_OK records (16-byte proprietary diagnostic frames, CR4/5, low gain, sequential transmissions, local timestamps EET):

| Time | ID | IF | MHz | SF | TX preamble | RSSI dBm | SNR dB |
|---|---:|---:|---:|---:|---:|---:|---:|
| 21:22:02 | 7 | 4 | 868.3000 | 11 | 16 | -64.4 | 5.8 |
| 21:23:13 | 8 | 0 | 869.4625 | 11 | 16 | -71.4 | 6.0 |
| 21:23:59 | 9 | 1 | 869.5875 | 11 | 16 | -70.4 | 7.0 |
| 21:24:47 | 10 | 2 | 867.9000 | 11 | 16 | -65.4 | 7.2 |
| 21:25:53 | 11 | 3 | 868.1000 | 11 | 16 | -62.4 | 7.0 |
| 21:26:58 | 12 | 5 | 868.5000 | 11 | 16 | -62.4 | 7.2 |
| 21:27:43 | 13 | 7 | 869.0000 | 11 | 16 | -67.4 | 6.0 |
| 21:28:53 | 14 | 4 | 868.3000 | 11 | 8 | -65.4 | 6.8 |
| 21:29:58 | 15 | 4 | 868.3000 | 12 | 8 | -65.4 | 6.0 |
| 21:31:04 | 16 | 4 | 868.3000 | 7 | 8 | -63.4 | 8.5 |

Ten reported single-shot tests yielded matching receiver metadata; IF0/1/7 on RF0 and IF2/3/4/5 on RF1. IF6 excluded by diagnostic sub-band guard. IF8 continued receiving ordinary Meshtastic CRC_OK traffic in the same service PID 21718. Earlier diagnostic IF8 control at 21:09:52 (before override) was SF11/BW250, CRC_OK, -67.4 dBm/+6.5 dB. Passive UI classified the first five extra-IF diagnostic frames as proprietary. RX payload IDs were not independently logged/compared; IDs in table denote intended TX trials, matched by time and RF metadata. No simultaneous-overlap, weak-signal sensitivity, SF5/6, complete SF sweep or long-duration LoRaWAN performance claim. The 8-symbol trials establish feasibility at tested strong signal levels, not general LoRaWAN qualification. No reverse A/B/A trial yet. New preamble software tests not yet executed. Restore AXM2 normal service after diagnostics; AXM1 experimental override remains enabled for observation unless removed.


### LoRaWAN native dashboard tab (2026-11-30)
Moved passive monitor into the existing hash router and themed dashboard shell. One fetch on entry, manual Refresh by default; optional 10-second Auto refresh starts only on explicit click, resets OFF on departure, skips hidden browser tabs, aborts in-flight requests on route exit. Legacy /lorawan redirects to /#/lorawan with existing authentication dependency. API queries and RF behavior unchanged. Browser deployment verification pending.


### Manual Meshtastic discovery (2026-12-01)
Added drawer-only Request NodeInfo / Request Position actions, admin-only POST /api/messages/discovery/{destination}/{kind}, native primary-channel unicast with want_response, shared TX/duty budget and a global 10-second manual discovery cooldown. NodeInfo carries own configured identity/public key; Position carries an empty payload (no local coordinates). No auto-discovery, automatic retries, MQTT injection, reply tracking, or automatic request replies added. RF validation on AXM2 pending.


Manual discovery RF check (2026-12-01, AXM2): tests/test_manual_discovery.py passed 2/2. NodeInfo requests transmitted and relayed, but no matching NodeInfo reply confirmed. Request 0000a314 to e1ca was followed by a directed NeighborInfo packet (causality/request ID not verified). Position request 0000a315 transmitted 15:57:45, 436 ms; e1ca sent directed Position to AXM2 at 15:57:46, followed by relayed copies. Strong practical evidence of working position request; exact protobuf request_id correlation still pending. Drawer actions changed to compact two-column layout with icons and separate full-width status, cache-busted CSS/JS; browser verification pending.


### Experimental MQTT traceroute gateway (2026-12-01)
Controlled Family trace: AXM2 request 00009d07 transmitted RF and MQTT, AXM1 MQTT downlink TX at 22:20:41, direct 775f response at 22:20:42 (-11 dB), AXM2 received MQTT then e1ca RF variant with added return hop. Second trace 00009d08 MQTT monitor confirmed AXM1 published response f746eb92. Opt-in MESHPOINT_MQTT_TRACE_GATEWAY=1 adds transit node to validated directed private-channel traceroute only, with unknown SNR (-128) for MQTT ingress and measured RF SNR for uplink. Downlink consumes one hop; local delivery unchanged. Existing privacy gates unchanged. Like firmware, re-encrypting modified traceroute under original source/id nonce inherits AES-CTR nonce reuse risk; no other payloads mutated. Experimental, disabled by default; tests and RF verification pending. No cross-transport dedup or UI route selection changes yet.

2026-12-01 live validation: both Bobcats passed 14 targeted tests. AXM1 experimental gateway trace 00009d0d / c83e5394 succeeded: RF downlink 40 bytes/600 ms, return RF 55 bytes at -12.8 dB, gateway appears in both directions. Both nodes enabled experimental flag. Inter-Bobcat requests succeeded intermittently via MQTT with RF return relay. Added direct own private traceroute reply publication using existing encrypted request publisher; unique matching private channel required, no public/PKI expansion. Targeted tests and live validation of direct reply pending.


### Live validation: direct MQTT traceroute replies (2026-12-01)
Commit 8153c98: AXM1 targeted suite 16 passed in 1.74 s; both Bobcats updated. Family (channel 1, hash 0x9d) live traces: AXM1→AXM2 at 22:54:33 local, 1.8 s; AXM2→AXM1 at 22:55:14 local, 2.1 s. Both received replies via MQTT, zero reported RF hops, empty forward/return routes and SNR arrays, successful decryption, ok_to_mqtt=false on own replies. Consistent with direct MQTT exchange; exact envelope publishers and repeated-run reliability not yet independently logged for these two traces. Channel 0 remains RF-only for own traceroute publication; no public-channel privacy policy change. UI should label confirmed MQTT segments rather than treating every missing SNR as MQTT. Gateway annotation remains experimental opt-in on both nodes.

2026-12-01: traceroute UI labels missing final return SNR as MQTT only for actual MQTT capture, with tooltip noting unknown gateway identity; likely forward MQTT segment marked MQTT? (inferred), other unknown SNR remains ? dB. No radio/backend behavior changes. Exact gateway persistence remains open in AXON-004. Frontend regression test added; execution pending.


### Private traceroute bridge deduplication (2026-12-05)
Field tests on December 3 showed a duplicate foreign response received first via MQTT and next via RF, then republished by the receiving Bobcat. Independent stock-firmware control traces reproduced unknown hops on the private channel but not the public test; unknown hop IDs were already in the received protobuf. Do not invent missing relay IDs. Added shared bounded (300 seconds, 4096 entries) bridge history for validated foreign directed private traceroutes, with channel/source/packet ID/destination identity. MQTT-first reserves before local/RF scheduling; RF-first reserves on successful MQTT client enqueue. Duplicate bridge actions are logged, and RF capture/storage/signal metrics remain untouched. Existing private-key, OK_TO_MQTT and channel gates remain in place. Own request/reply MQTT publication and other packet types unchanged. First eligible bridge copy wins during the cache window; no best-route selection or inbound auto-reply dedup in this stage. In-memory history clears on restart. Seven targeted regression tests added; run on AXM2 before restarting the service and repeat mixed RF/MQTT field traces. No hardware verification yet.

2026-12-05 live validation (commit 03d1d782): targeted suite 64 passed, 9 failed; all seven new bridge dedup tests passed. A separate detached worktree at the previous revision reproduced the same 9 failures in test_mqtt_privacy.py (41 passed), so no new failures were observed in the selected suite. Legacy privacy expectations need separate review, without weakening current privacy policy. Both Bobcats updated and restarted. AXM1 direct private MQTT traceroute to AXM2 returned in approximately one second with matching request_id. AXM2 mixed trace at 21:07 local: MQTT response followed two seconds later by identical RF response; RF RSSI -25.4 dBm and SNR +7.2 dB preserved; log explicitly confirmed MQTT trace duplicate suppressed direction=rf-to-mqtt, with no second uplink in the supplied log. MQTT-first/RF-second bridge suppression field-verified. RF-first and transit cases covered by automated tests but still need field validation; automatic response dedup, route selection and broader packet types remain separate work.


### Native OK_TO_MQTT consent (2026-12-05)
Verified upstream Router.cpp/Router.h and mesh.proto: optional Data.bitfield field 9, bit 0 config_ok_to_mqtt and bit 1 mirrors want_response. Native builder emits both flags before channel or PKI encryption; covers text, nodeinfo, position, telemetry, routing ACK, discovery and traceroute. Explicit false default preserves previous effective consent; YAML non-boolean values fail closed. Admin Configuration > Radio checkbox persists transmit.config_ok_to_mqtt and is read for new packets without restart; TCP LoRa config reports it. Local MQTT settings and foreign forwarding/privacy gates unchanged. Applies globally to own native packets including private channels; not an enforcement mechanism on remote gateways. No BLE or client configuration writes added. Targeted tests added; execution, UI and second-gateway RF validation pending.


### Native Ignore MQTT (2026-12-05)
Separate transmit.ignore_mqtt boolean defaults false. Matches upstream Router.cpp via_mqtt rejection and LoRaConfig.ignore_mqtt field 104. Native capture drops flagged Meshtastic RF frames before storage, callbacks, node/telemetry changes, relay or uplink; direct broker downlink rejected before scheduling, with rechecks at dispatch and local delivery. Does not disable own MQTT uplink, alter OK_TO_MQTT, or affect MeshCore/LoRaWAN. Radio checkbox persists via admin transmit endpoint, hot reload for new traffic, TCP LoRa config readback. Already dispatched RF transmissions cannot be recalled; existing dedup history stays intact. External firmware config, BLE and client writes unchanged. Tests added; execution and field verification pending.

2026-12-05 live validation (71ecee0, 5ba40f1): AXM1 targeted suite 71 passed, 5 subtests passed. Both Radio controls visible. AXM1 own private traceroute received and decoded on AXM2 via MQTT with ok_to_mqtt=true and false on consecutive requests after changing the web setting without service restart; local MQTT continued working in both states. Owner reported direct MQTT traceroute to AXM1 blocked with Ignore MQTT on and restored with it off. Owner also reported transit trace to autonomous RF-only node via AXM1 blocked with Ignore MQTT on and restored with it off. These are functional ON/OFF observations; detailed gateway logs for the transit test and independent on-air via_mqtt filtering remain unverified. TCP readback and RF capture filtering covered by automated tests; BLE/client writes remain deferred. No change to deployment defaults.


### Server-owned Favorites (2026-12-05)
Owner explicitly declined legacy localStorage migration. Added additive SQLite nodes.is_favorite default false; only explicit admin operation updates it, ordinary RF upserts cannot overwrite it. Authenticated GET /api/nodes/favorites, admin PUT /api/nodes/{node_id}/favorite, readback in node/map objects and TCP NodeInfo snapshot. Browser removes obsolete favorites keys, keeps display cache in RAM and refreshes with existing 15-second dashboard polling. Cards/drawer/map share cache; no optimistic writes. Favorites prioritized in limited node queries and protected from phantom cleanup; explicit database wipe still deletes them. No inter-device synchronization, BLE/client writes, live TCP updates or CLIENT_BASE logic in this stage. Tests and deployment pending.

2026-12-05 AXM1 validation of 00a7e03: targeted server favorites, node repository, DB migration, TCP configuration and viewer permission suites passed (34 tests). Service restarted successfully. Owner starred a real node in Web UI, confirmed SQLite is_favorite=1, confirmed persistence after restart, then removed the star and confirmed is_favorite=0. Cross-browser synchronization and actual TCP favorite readback have not yet been field-tested. CLIENT_BASE implementation remains next.

2026-12-05 shared display settings: dashboard.sidebar_custom_text (empty defaults to Meshpoint), temperature_unit (celsius), distance_unit (metric) stored on device via authenticated GET/admin PUT /api/config/display. System form applies immediately, tab title retains live telemetry, existing radio identity unchanged. Old browser unit preference discarded; no conversion of stored telemetry. Other sessions refresh with existing 15-second dashboard cycle. Tests/deployment pending.

2026-12-05 System display form: owner requested a single Save button for sidebar text and both units. Draft remains local in memory until one combined PUT; periodic refresh and failed saves preserve unsaved input. Backend unchanged. UI test added; deployment pending.

2026-12-05 Bobcat installer guard: confirmed AXM1 Device Tree model Bobcat 29x, compatible bobcat,29x, Armbian BOARD=bobcat-29x. Fresh installs skip full apt-get upgrade when explicit Bobcat identity matches; existing upgrade-mode behavior unchanged. Package index refresh and required package installs remain enabled. Kernel package holds still recommended; no modification to OS auto-update timers. Detection test added, live installer not executed.

2026-12-05 Relay stage 1: AXM1 log showed direct T1000 POSITION at strong RSSI without RELAY and moderate RSSI with RELAY. Meshtastic RSSI filtering is now opt-in via relay.rssi_filter_enabled (default false); existing min/max keys alone do not enable it. Non-Meshtastic behavior, packet type filtering, deduplication, hop/rate/duty guards unchanged. Test added; deployment and RF verification pending. Roles and expanded packet types remain separate work.

2026-12-05: AXM1 deployed RSSI opt-in fix and test fixture correction; all 12 native relay tests passed, service restarted, RF confirmation still pending. Owner requested Transmit card controls for RSSI enable/min/max, one existing Save and normal restart (no hot reload). Both relay configuration APIs accept and validate RSSI settings, GET exposes them. Relay engine unchanged. UI/API tests and deployment pending.

2026-12-05 validation checkpoint (13e2cc7): AXM1 pulled the Transmit RSSI controls update successfully. Python compileall passed and all 12 native relay unit tests passed (0.272 s). JavaScript syntax check could not run because Node.js is not installed; no additional packages installed. Post-update service restart, browser rendering, API save/readback, persistence across restart, and actual over-the-air relay behavior with RSSI filtering enabled/disabled are not yet confirmed. Owner explicitly requested recording this as implemented but not field-tested. Continue with controlled daytime RF verification; do not mark complete or roll out to other units on this evidence alone.


### BLE first milestone (2026-12-05)
BlueZ 5.66 on AXM1 exposes GattManager1 and LEAdvertisingManager1, peripheral role supported; dbus-next 0.2.3 installed by owner. Added opt-in MESHPOINT_CLIENT_BLE=1 BlueZ GATT advertising and configuration-only ToRadio/FromRadio/FromNum transport using existing ClientSession. Encrypted GATT read/write, single peer, no private keys, live RX or TX/admin writes. Pairing agent and iPhone field validation pending; current adapter was not pairable. TCP independent. BLE TX not implemented in this milestone. No configuration sync push yet.

2026-12-05 BLE field checkpoint: official iOS app discovers AXON-AXM1; encrypted pairing/bonding succeeded using temporary bluetoothctl DisplayYesNo agent. App received metadata version 0.8.0 and blocked normal UI (requires >=2.5.14). Owner selected experimental client compatibility identifier 2.7.26 for shared TCP/BLE metadata only; actual Meshpoint release unchanged. Full compatibility not established; no firmware upgrade via client is supported. Permanent pairing agent, complete snapshot and live RX/TX remain pending.

2026-12-05 iOS field checkpoint: after deleting stale bond and re-pairing, owner confirmed connection and visible nodes with compatibility version 2.7.26. ATT Invalid Handle 0x001c observed after service restart; stable handles/cache invalidation still pending. Added experimental BLE live RX and opt-in TX/traceroute via ClientSession, authenticated GATT permissions, permanent DisplayYesNo agent and admin-only 120s pairing window with PIN popup (authenticated polling, no broadcast to viewers). Fixed PIN not implemented: BlueZ DisplayPasskey is stack-assigned and numeric comparison cannot set a fixed PIN. No admin client writes. Hardware validation and regression tests pending.


## 2026-12-06 — Private-channel Direct Messages over MQTT and local broadcast reception

**Field milestone:** b39f750, deployed on both AXM1 and AXM2. This is a tested development checkpoint, not a fully qualified release.

### New feature: selectable channel for private Direct Messages
- Web Messages now provides a channel selector for Meshtastic DMs, using configured channels and defaulting to channel 0. Broadcast and MeshCore behavior unchanged. Commits 25196c5 and 47101af (input binding correction).
- c6ba88d adds endpoint-only native PKI TEXT over an explicitly selected private secondary MQTT channel. The selected channel determines the encrypted MQTT topic; the original PKI ciphertext, source, destination and packet ID are preserved, with pki_encrypted=true and on-air hash 0x00. Private channel selection does not replace end-to-end PKI encryption with the channel PSK.
- Security/privacy benefit: explicit private-channel routing, configured Uplink/Downlink, non-default full-length nonzero PSK eligibility, authenticated PKI payload validation and destination-only local delivery. No global PKI topic, no plaintext JSON, no MeshRadar export and no new permission to forward foreign/transit DMs. Existing general MQTT privacy gate remains intact. Channel name and packet metadata are visible to the broker; channel selection is not an additional cryptographic authentication layer or proof of broker access control. No quantified security multiplier is claimed.
- Useful for communication between sites outside direct RF range, or where users prefer MQTT as the inter-site transport. Current native send path still attempts RF first and publishes the DM after successful native TX; it does not offer a dedicated MQTT-only/no-RF-transmission mode. Receiving Bobcat delivers addressed MQTT DMs locally without retransmitting them over RF. Ignore MQTT blocks ingress, not own uplink.
- Verification: three focused tests passed after test fixture fix ce78931; AXM1 -> AXM2 and AXM2 -> AXM1 private-channel DM delivery confirmed by owner without direct RF connectivity. AXM1 broker-client publication explicitly logged. Owner also confirmed Bobcat -> original Meshtastic/Raspberry Pi node private-channel DM delivery, while the same experiment through Primary did not deliver. The receiving Axon Mesh Control application displayed channel 0 despite the successful selected-private-channel delivery. Its channel attribution is a separate project task; inspect original API data before changing display. Reverse original-firmware DM with selected private channel, ACK/retry and wider client compatibility remain unverified. No private channel names or message contents recorded here.

### Incoming MQTT broadcast TEXT
- Historical source comparison (f08e7d9, 8153c98, 03d1d782, 8063dfa) confirmed broadcast MQTT downlink was RF-only, not a regression from the DM feature.
- 2d9fe74 delivers accepted MQTT broadcast TEXT through the existing local callback as well as native RF TX. One bounded pending slot and existing MQTT dedup reservation; RF forwarding still attempted if local delivery fails. Ignore MQTT preserved. Other packet types and directed DM/traceroute behavior unchanged.
- AXM1: all four tests in tests/test_mqtt_private_dm.py passed (1.72 s). Live private broadcast logged LOCAL OK then TX OK for the same packet ID; a later RF copy updated RSSI/SNR; one message remained in the UI with count x2. This confirms MQTT-first/RF-second message-level dedup, not general bridge dedup for all traffic.

### Message transport indicators
- b39f750 adds additive SQLite received_mqtt and received_rf flags, monotonic duplicate updates and WebSocket/API propagation. MQTT-only messages show a green MQTT label; mixed reception is intended to show MQTT plus RF signal metrics. Existing history is preserved; older MQTT provenance is not reconstructed. Historical messages with RSSI are marked as RF by migration.
- AXM1 owner confirmed MQTT marker visible and persistent after page refresh. AXM2 updated to same revision. Mixed-marker rendering in both arrival orders and automated migration/UI regression tests remain unverified; do not confuse earlier dedup field test with full validation of the new markers.
- Remaining rollout: preserve local config/identity/database and board-specific settings; verify new units on this branch before wider deployment. No full regression suite or new-board fresh install performed at this checkpoint.


2026-12-06 BLE field checkpoint: owner reports successful traceroutes from the official iPhone Meshtastic client after the BLE RX/TX update. Text messaging has not been tested; do not mark text RX/TX or message ACK verified. Random PIN popup and restart/reconnect behavior not explicitly confirmed in this report; fixed PIN remains outstanding. No claim about specific RF versus MQTT paths or hop counts without logs.


2026-12-06 BLE security decision (owner-approved): drop Fixed PIN from planned scope; do not implement No PIN. Retain authenticated encrypted GATT, administrator-opened 120-second pairing window, stack-generated random passkey and administrator-only Web GUI confirmation/display. Owner also reports successful reconnection with existing bonding data after the update; this is one field observation, not proof of stable GATT handles across all restarts. New-device PIN popup and text RX/TX/ACK still need field verification. Paired-device management and revocation remain planned. No runtime changes in this documentation update.

2026-12-06 BLE channel messaging: owner confirmed messages arrive on Family in both directions. AXM1 RF logs show native IDs 00007af0 and 00007af2 returning with one hop consumed and relay byte 0x5f; iOS showed duplicate own texts and Sending status. Shared ClientSession now converts matching own broadcast RF rebroadcast into a single local ROUTING_APP success correlated to original client ID; suppresses matching duplicate copies, does not ACK MQTT echoes, unrelayed copies, mismatched payload/channel or unrelated packets. No changes to RF IDs, transmission, storage or explicit DM ACK path. Regression test added; iOS status and duplicate behavior await field verification. Separate TCP/BLE sessions still have independent correlation; cross-session and reconnect ACK behavior not addressed.

2026-12-06 client field results: all 10 Client API regression tests passed on AXM1. Family Ok3/Ok5 generated correlated implicit ACK after real RF relay; Ok4 TX completed but no RF return was observed, so no false ACK was generated. Reliable retries/timeout remain outstanding. MeshDeck showed duplicate incoming AXM2 texts; logs show MQTT local delivery followed by RF downlink and returned RF copy via relay byte 0x5f (MQTT IDs 00004943 and 00004944). Owner reports native Web GUI displays correctly. Added bounded per-ClientSession text dedup by source and native ID, 600s/4096 entries, after own implicit ACK handling; BLE disconnect clears cache. Capture history and RF/MQTT processing unchanged. TCP and BLE share implementation but keep separate caches. Added regression test; new test and field validation pending. Existing TCP sessions share a session cache; per-connection replay behavior not changed.


2026-12-06 client interoperability checkpoint: owner reports SocialMesh connects to AXON Meshpoint over BLE and confirms traceroute and messaging work. Three clients now have owner-confirmed connection, messaging and traceroute: MeshDeck (TCP), official Meshtastic iOS (BLE), SocialMesh (BLE). SocialMesh ACK/status behavior, detailed message direction and pairing popup were not separately verified. All 11 Client API tests passed on AXM1 after text dedup change. MeshDeck duplicate text disappeared after closing the application and reconnecting with one TCP socket; the earlier two simultaneous sockets were observed, but subsequent manual reconnect and Meshpoint restart each produced one socket, so the duplicate-connection trigger remains unconfirmed. Reliable delivery retries and timeout remain outstanding. Documentation only.

2026-12-06 Meshhessen interoperability: screenshots from Meshhessen Client v1.6.2 show TCP connection to AXM1, node list, successful traceroute to Axon 775f (14.4 km displayed), and Family channel message TX with an AXM2 reply marked MQTT. No duplicate visible in this exchange. Four clients now have basic connection, messaging and traceroute field checks. README updated to reflect these results and remaining limitations. No runtime changes.

2026-12-06 owner clarification: external Meshtastic clients over TCP/BLE have partial read-only configuration access. They cannot modify or persist node configuration. Native Web GUI remains the configuration management interface. Full external client configuration writes are an undecided design choice, not a committed feature; security and operational impact must be evaluated before implementation. This restriction does not prevent supported messaging or traceroute operations. Documentation only.


## 2026-12-10 — Concentrator, System Recovery preparation and external review

- AXM3 (G285): native SPI1 and dual-sync HAL verified in owner-supplied output; IF8 private Meshtastic sync 0x2B, IF0–IF7 public sync 0x34. Real LoRaWAN joins and Meshtastic traceroute observed. Not a complete sensitivity/concurrency test.
- AXU1 (290-series test board): online, native concentrator power/reset and SPI detection changes at a62d89d. Owner screenshot confirms all nine IFs enabled and existing Meshtastic PKI available. Automatic install coverage across board revisions is not established.
- AXM3 and AXU1 use zero RF0 offset in observed plan. Existing AXM1/AXM2 offsets were previously set to -75 kHz. Preserve current per-device settings; no offset experiment authorized here.
- Owner's test plan: AXM2, AXM3 and AXU1; AXM1 remains stable for now. Verify deployed commits and physical proximity before radio tests.
- 8dc07eb: authenticated read-only concentrator snapshot endpoint GET /api/concentrator/channels; accepted HAL configuration, not hardware register readback. IF0–IF8, RF centers, dual sync, multichannel, mask and preambles. AXM3 screenshot confirmed the view.
- 4f06c37: per-Meshtastic-channel MQTT topic prefix override, blank inherits global prefix; exact topic construction/subscription and ingress prefix check. Configuration > Channels; restart required. MapReport global topic unchanged. UI seen; focused tests and end-to-end isolated-topic verification pending.
- 1532850: inactive System Recovery configuration preview, GET/PUT /api/config/recovery restricted to web admin, persisted in config/local.yaml. Maximum three distinct manually entered Node ID + base64 X25519 public key pairs, duplicate IDs/keys rejected. Existing Meshtastic PKI reused; no new identity generated. LoRa and MQTT preferences default OFF, IF4 planned, root axon/recovery, preferred transport Auto. Command console disabled; runtime_available false. AXU1 screenshot verified initial rendering and PKI availability, not save/restart persistence. Added focused validation tests, not run.
- 822e912: moved Recovery styling to existing cfg-card, cfg-field, ch-table, ch-table__toggle and terminal-button components; avoid duplicate design system.
- 2de2a51: moved former Status > Concentrator Channels to Configuration > Concentrator (after Channels); route #/configuration/concentrator, old hash redirected, sidebar/command palette and admin section metadata updated. LoRaWAN stays under Status. No radio/runtime changes. Final browser navigation and authorization visibility still to verify.
- Traceroute History is already implemented, including node drawer origin/target/transit records, timestamps, request/reply and Show more. AXU1 screenshot confirms transit history. Do not schedule a duplicate implementation.
- External review: upstream KMX415 integrated AXON-authored RF traceroute work into v0.8.1 and built on AXON RF mapping in a separate candidate branch. External port candidates (frequency offset, directed NodeInfo, survey controller) and exact references are recorded in TO_FORK.md, separate from own roadmap.

### Agreed next work (own roadmap)
- Concentrator Settings in the same Configuration > Concentrator page: Multichannel RX, RF0 offset 0/-75 kHz, Multi-SF preamble and mask, individual IF enable. Persist, apply on service restart only; do not silently change existing configurations. Actual HAL health reporting remains pending.
- System Recovery: dedicated authenticated LoRa request/reply planned on IF4, 868.300 MHz, BW125, public sync 0x34. Validate legal power/airtime and RF modem compatibility before TX. Separate duty accounting and isolation from normal relay/MQTT/MeshRadar; no arbitrary shell.
- Optional independent MQTT transport, own topic root and request/response subscriptions, QoS 1, no retained commands. Same authenticated protocol, replay protection and authorization across both transports. No ordinary mesh bridging.
- Existing X25519 PKI, domain-separated key derivation and authenticated encryption; bind source and destination identities, authenticate possession of the private key. Strict same-record Node ID AND public key authorization, at most three manually trusted pairs, no automatic trust from NodeDB. Persistent replay protection; unauthorized traffic silent. Actual crypto/protocol not implemented.
- Initial tests ping/PONG, status, uptime; then fixed allowlisted Linux status/recovery commands, audit and verified completion. No system execution before authentication/replay tests. Long-term independence from Meshpoint requires a single safe SX1302 owner; do not run two HAL owners. UI preview is not an operational recovery service.

## 2026-12-11 — Live System Recovery milestone
- f46f807: PING and basic STATUS operational on AXM2/AXU1. Dual-sync HAL rebuilt on both, ordinary traceroute passed; matching Multi-SF preamble 16 resolved initial asymmetric Recovery reception. Bidirectional PING 343/357 ms and basic STATUS 443/448 ms; 17 focused tests passed on both.
- 72fb0a9: extended STATUS (sampled CPU, TCP reachability, gateway/MAC, MeshRadar, airtime remaining and signal in both directions). User reported 19 passing tests and one successful extended STATUS (1639 ms).
- 31f9906: RSSI one decimal, SNR two decimals with version 3 wire precision; three uint16 node counts, unknown sentinel, bounded read-only SQL. Direct count means unique Meshtastic sources with retained non-MQTT RF packets, RSSI and known zero hops in last 24 hours; excludes unknown hop-start and does not establish every direct neighbor. Latest revision not yet tested on hardware or by pytest. New receiver accepts STATUS v1/v2/v3; update both peers for v3 replies. No HAL or RF offset change.
- Agreed final command set: PING, STATUS, RESTART, REBOOT, SEND, TRACE, RAW API. Same command set on LoRa/MQTT. Root password confirmation for RESTART/REBOOT/RAW API, no storage; authentication design and secure password transport require validation before execution. RAW API restricted to supported Meshtastic Client API commands with compact OK/FAILED response; local GUI API Reference with copyable syntax/examples. No bulk node/history export, arbitrary shell, background polling or automatic repeated execution. MQTT and independent service remain pending.

## 2026-12-12/13 — Node UI, privacy feedback and update dashboard
- Own Meshtastic echoes (#200): c7e09f1 backend drop before remote storage/callbacks, a3f363d independent pinned local card, e53d93b local drawer without self-directed actions. AXM1 backend tests 2 passed; live own-source decoded telemetry observed after TX with matching size/timing (RX packet ID not logged), existing self row unchanged. UI visually accepted. Historical self rows not deleted. Frontend automated tests not run on Bobcat (Node.js absent).
- Upstream accepted stricter MQTT consent through #201 and own-node fixes through #203 into feat/v0.8.1; maintainer reported live RF verification and preserved AXON authorship. AXON remains on its own branch; no upstream merge performed here. AI-assisted implementation and human-led hardware validation acknowledged in README (da566e7).
- Database reference: [DATABASE_SCHEMA.md](DATABASE_SCHEMA.md), observed AXM1 SQLite schema, path and reusable read-only queries (34abc5e). Consult before asking owner to dump schema again.
- Online filter: cf38bdb, d7cdc0c, 0be87af, 5ad0b28. Compact four signal bars beside Favorites; existing two-hour recently-heard criterion shared by node list and map, browser-persisted preference, independent of hop and favorite filters. Default off; local card and device marker remain visible. Dashboard refresh cycle 15 seconds; toggle refreshes map immediately. No data deletion or RF/backend changes. Owner confirmed shared filter works on 2026-12-13. Automated JS tests added but not run. Map uses existing hop/radio filters; Favorites/search are list-only. Online is last-heard heuristic, not a live connectivity probe.
- Update dashboard: 4448079 distinguishes Markdown documentation-only commits from software changes, neutral DOCS marker and no software-update cue when only docs pending. Uncertain classification treated as software. Apply mechanism unchanged: manual apply still restarts even for docs-only updates. Live docs-only classification verified on 2026-12-13: 0 software / 1 docs, DOCS marker and green status. Apply button base styling corrected to neutral unless a successful check of the selected branch reports software changes; visual verification of this final styling and automated tests pending.

## 2026-12-13 — Unified dashboard packet monitor
- 3f2e3d8: Apply update button uses neutral styling unless a successful check of the selected branch reports software changes. Docs-only classification already field-confirmed; final button styling not separately confirmed.
- 196f551: passive LoRaWAN observations integrated into Dashboard > Packets alongside mesh traffic. Separate local WebSocket event lorawan_frame; initial/reconnect snapshot of 50 frames from existing authenticated API, merged by timestamp, dedup by retained frame row ID. Dynamic LW pill; full DevEUI/DevAddr, direction-aware Source/Dest, FCnt16/FPort/IF/size, RF metrics, packet detail header and raw PHY HEX (MIC not verified). Dedicated LoRaWAN monitor retained. No schema change, no mesh NodeDB/relay/MQTT/MeshRadar insertion. Owner screenshot confirmed historical rows and LW filter; fresh live event and backend tests still to verify.
- e0c191b: accepted Meshtastic MQTT downlink observed after existing validation, policy and dedup gates, separate local mqtt_packet event; independent RF/MQTT transport pills and green MQTT label, topic/gateway/channel in details. Merge duplicate MQTT observations and local delivery rows in browser; RF copies distinct. MQTT not inferred from on-air via_mqtt bit. Additional observed ingress is live-only, not separately persisted; existing local delivery persistence unchanged. No extra RF metrics invented in table, no schema change or expansion of ingress policy. MQTT end-to-end verification pending. MQTT frames without known RF modem cannot match LF or other specific presets; ALL + MQTT is the useful combination for those frames.
- e07ba2b: resolve packet Source/Dest labels using existing NodeDB full protocol+ID lookup, short names in list, long names/full IDs in packet detail, relay inference only for unique matching Meshtastic last byte; ambiguous bytes explicitly labeled, unknown IDs retained. Hide redundant self-relay arrow for known zero-hop frames; traceroute labels also use lookup. Names escaped for display. Owner visually accepted on 2026-12-13. Added JS regression test, not yet run. No backend/radio/DB changes.
- Product direction: unified dashboard is the primary local multi-protocol/transport packet monitor; specialized LoRaWAN monitor remains available for detailed device/network analysis. Do not mix underlying protocol processing or broaden privacy policy to achieve display integration.

### Packet JSON export — 2026-12-13
- 4ebfa27: Copy JSON and Save JSON in Packet Detail, local browser export using axon.packet-export.v1 with the original packet object and separate display labels. No server request or database change.
- A small feature made especially for ChatGPT, at Valerij's initiative :) — so our AI-assisted development workflow can use exact machine-readable packet data instead of screenshots, avoid transcription errors and diagnose real radio traffic more efficiently.
- Owner confirmed Copy JSON works by sharing a real Meshtastic position packet export. Save JSON and automated JS tests remain unverified. Export may contain decrypted payloads and private coordinates; share selectively.

### Adaptive dashboard layout — 2026-12-13
- 4aeda29: raise the Nodes panel alongside the stat counters when the actual dashboard width can accommodate all visible counters, the selected Nodes width and splitter. The map stays below the counters; Packets spans the full width. Existing counter fonts and sizes, saved splitter width and narrow/mobile layout are retained by design. ResizeObserver and font readiness trigger layout recalculation.
- Owner screenshot confirms the raised layout on a wide desktop: all 11 counters visible and Nodes begins at counter height. Owner accepted this layout. Narrow-window fallback, splitter dragging across the threshold and mobile regression checks remain pending; do not mark those verified.
- Frontend-only change in frontend/index.html; if necessary revert 4aeda29 specifically, retaining the preceding packet monitor and JSON export work.
