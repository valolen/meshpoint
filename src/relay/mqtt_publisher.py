"""MQTT publisher with two-gate privacy model.

Gate 1: mqtt.enabled must be true (off by default).
Gate 2: only packets from channels listed in publish_channels are published.

Ordinary packet publishing retains the destination privacy gate. A separate packet copy
applies location privacy before protobuf, JSON, or Home Assistant output.

Supports dual-protocol publishing (Meshtastic + MeshCore) with optional
JSON mirror for Home Assistant and Node-RED consumers.
"""

from __future__ import annotations

import json
import asyncio
from collections import OrderedDict
import base64
from dataclasses import replace
import logging
import os
import struct
import time
from datetime import datetime, timezone
from typing import Callable, Optional

from src.config import MqttConfig
from src.models.packet import Packet, PacketType, Protocol
from src.relay.channel_resolver import ChannelResolver, _DEFAULT_PSK, _expand_key, _xor_hash, STANDARD_PRESETS
from src.relay.channel_policy import normalize_topic_prefix
from src.relay.mqtt_privacy import is_broadcast, prepare_packet
from src.relay.map_report import MapReportData, build_map_report_message
from src.relay.mqtt_formatter import (
    MeshCoreMqttFormatter,
    MeshtasticMqttFormatter,
    MqttMessage,
)

logger = logging.getLogger(__name__)

try:
    import paho.mqtt.client as paho_mqtt
    from paho.mqtt.client import CallbackAPIVersion
    PAHO_AVAILABLE = True
except ImportError:
    paho_mqtt = None
    CallbackAPIVersion = None
    PAHO_AVAILABLE = False


class MqttPublisher:
    """Publishes decoded packets to an MQTT broker.

    Enforces a two-gate safety model:
      1) MQTT must be explicitly enabled in config
      2) Only packets from whitelisted channels are published
    """

    # Match the native RF relay dedup window; bound gateway memory use.
    _TRACE_BRIDGE_TTL = 300.0
    _TRACE_BRIDGE_MAX = 4096

    def __init__(
        self,
        config: MqttConfig,
        device_name: str,
        channel_keys: Optional[dict[str, str]] = None,
        node_id: int | None = None,
        ignore_mqtt: Optional[Callable[[], bool]] = None,
    ):
        self._config = config
        self._ignore_mqtt = ignore_mqtt or (lambda: False)
        self._node_id = f'{node_id:08x}' if node_id is not None else None
        self._gateway_id = _resolve_gateway_id(config.gateway_id, device_name)
        self._client: Optional[paho_mqtt.Client] = None
        self._connected = False
        self._publish_count = 0
        self._blocked_destination_count = 0
        self._last_privacy_log_monotonic = None
        self._disconnect_count = 0
        self._last_connect_rc: int | None = None
        self._last_disconnect_rc: int | None = None
        self._last_publish_monotonic: float | None = None
        self._last_map_report_monotonic: float | None = None
        self._connected_since_monotonic: float | None = None

        self._allowed_channels = set(
            ch.lower() for ch in config.publish_channels
        )

        self._channel_keys = dict(channel_keys or {})
        self._channel_policies = {name: dict(policy) for name, policy in config.channel_settings.items()}
        self._channel_resolver = ChannelResolver(channel_keys=channel_keys)
        self._channel_prefixes = {}
        for name, policy in self._channel_policies.items():
            prefix = normalize_topic_prefix(policy.get("topic_prefix", ""))
            if prefix:
                self._channel_prefixes[name] = prefix

        self._mt_formatter = MeshtasticMqttFormatter(
            topic_root=config.topic_root,
            region=config.region,
            gateway_id=self._gateway_id,
            location_precision="exact",  # One shared policy is applied before formatting.
            channel_resolver=self._channel_resolver,
            channel_prefixes=self._channel_prefixes,
        )
        self._mc_formatter = MeshCoreMqttFormatter(
            topic_root=config.topic_root,
            region=config.region,
            gateway_id=self._gateway_id,
            location_precision="exact",
        )
        self._ha_discovery: Optional[HomeAssistantDiscovery] = None
        self._topic_prefix = self._resolve_topic_prefix()
        self._downlink_loop = None
        self._downlink_tx = None
        self._downlink_local = None
        self._downlink_observer = None
        self._downlink_primary = None
        self._downlink_seen = OrderedDict()
        self._own_trace_ids = OrderedDict()
        self._own_private_broadcast_ids: OrderedDict[tuple[str, int], float] = OrderedDict()
        self._private_dm_crypto = None
        # Shared RF/MQTT history for validated foreign directed private traces.
        self._trace_bridge_seen: OrderedDict[tuple[str, int, int, int], float] = OrderedDict()
        self._trace_gateway_enabled = os.getenv('MESHPOINT_MQTT_TRACE_GATEWAY', '0') == '1'
        self._downlink_pending = 0


    def set_local_node_id(self, node_id: int) -> None:
        """Bind MQTT-originated packets to the TxService's resolved identity."""
        if not 0 < int(node_id) < 0xFFFFFFFF:
            raise ValueError("local node_id must be a non-reserved 32-bit value")
        self._node_id = f"{int(node_id) & 0xFFFFFFFF:08x}"

    @property
    def gateway_id(self) -> str:
        return self._gateway_id

    @property
    def connected(self) -> bool:
        return self._connected

    @property
    def publish_count(self) -> int:
        return self._publish_count

    def get_runtime_status(self) -> dict:
        """Live broker connection stats for the Configuration dashboard."""
        return {
            "connected": self._connected,
            "publish_count": self._publish_count,
            "blocked_destination_count": self._blocked_destination_count,
            "disconnect_count": self._disconnect_count,
            "last_connect_rc": self._last_connect_rc,
            "last_disconnect_rc": self._last_disconnect_rc,
            "last_publish_at": _iso_from_monotonic(self._last_publish_monotonic),
            "last_map_report_at": _iso_from_monotonic(
                self._last_map_report_monotonic
            ),
            "connected_since": _iso_from_monotonic(self._connected_since_monotonic),
            "topic_prefix": self._topic_prefix,
            "gateway_id": self._gateway_id,
            "broker_host": self._config.broker,
            "broker_port": self._config.port,
        }

    def connect(self) -> bool:
        if not PAHO_AVAILABLE:
            logger.error(
                "paho-mqtt not installed. Run: "
                "sudo /opt/meshpoint/venv/bin/pip install paho-mqtt"
            )
            return False

        try:
            session_id = f"meshpoint-{self._gateway_id[1:]}"
            self._client = paho_mqtt.Client(
                CallbackAPIVersion.VERSION1,
                client_id=session_id,
                protocol=paho_mqtt.MQTTv311,
            )
            self._client.on_connect = self._on_connect
            self._client.on_disconnect = self._on_disconnect
            self._client.on_message = self._on_downlink_message

            if self._config.username:
                self._client.username_pw_set(
                    self._config.username, self._config.password
                )

            if self._config.tls_enabled:
                ca_path = (self._config.tls_ca_cert or "").strip()
                if ca_path:
                    self._client.tls_set(ca_certs=ca_path)
                else:
                    self._client.tls_set()
                logger.info("MQTT TLS enabled for %s:%d", self._config.broker, self._config.port)

            self._client.connect(
                self._config.broker, self._config.port, keepalive=60
            )
            self._client.loop_start()
            logger.info(
                "MQTT connecting to %s:%d as %s",
                self._config.broker, self._config.port, self._gateway_id,
            )
            logger.info(
                "MQTT topic prefix resolved: %s",
                self._topic_prefix,
            )
            return True
        except Exception:
            logger.exception("MQTT connection failed")
            return False

    def disconnect(self) -> None:
        if self._client:
            self._client.loop_stop()
            self._client.disconnect()
            self._connected = False
            logger.info("MQTT disconnected")

    def _trace_bridge_duplicate(self, identity: tuple[str, int, int, int]) -> bool:
        now = time.monotonic()
        while self._trace_bridge_seen:
            if now - next(iter(self._trace_bridge_seen.values())) < self._TRACE_BRIDGE_TTL:
                break
            self._trace_bridge_seen.popitem(last=False)
        return identity in self._trace_bridge_seen

    def _remember_trace_bridge(self, identity: tuple[str, int, int, int]) -> None:
        self._trace_bridge_seen[identity] = time.monotonic()
        self._trace_bridge_seen.move_to_end(identity)
        while len(self._trace_bridge_seen) > self._TRACE_BRIDGE_MAX:
            self._trace_bridge_seen.popitem(last=False)

    def publish(self, packet: Packet) -> bool:
        """Publish a packet if it passes the two-gate safety check."""
        if not self._connected or not self._client:
            return False

        if not self._passes_safety_gates(packet):
            return False

        original = packet
        name = self._resolve_channel_name(packet)
        policy = self._channel_policies.get(name, {})
        precision = policy.get("position_precision", self._config.location_precision)
        own = packet.source_id.lower().lstrip("!") == (self._node_id or self._gateway_id.lower().lstrip("!"))
        if own and packet.packet_type == PacketType.TRACEROUTE:
            published_at = self._own_trace_ids.get(int(packet.packet_id, 16))
            if published_at is not None and time.monotonic() - published_at < 600:
                return False
        if packet.protocol == Protocol.MESHTASTIC and not own:
            if (packet.decoded_payload or {}).get("ok_to_mqtt") is not True:
                return False
        private = packet.protocol == Protocol.MESHTASTIC and name in self._channel_keys
        if private:
            # Never reconstruct or mirror private payloads as plaintext.
            if not self._private_packet_allowed(packet, name):
                return False
            own_broadcast = (name, int(packet.packet_id, 16)) if (
                own and packet.packet_type in (PacketType.TEXT, PacketType.NODEINFO, PacketType.TELEMETRY)
                and is_broadcast(packet)
            ) else None
            if own_broadcast is not None and self._own_private_broadcast_recent(own_broadcast):
                return False
            trace_identity = None
            if packet.packet_type == PacketType.TRACEROUTE and not own and not is_broadcast(packet):
                try:
                    trace_identity = (name, int(packet.source_id, 16),
                                      int(packet.packet_id, 16), int(packet.destination_id, 16))
                except (ValueError, TypeError):
                    return False
                if self._trace_bridge_duplicate(trace_identity):
                    logger.info("MQTT trace duplicate suppressed direction=rf-to-mqtt id=%s", packet.packet_id)
                    return False
            encrypted = replace(packet, encrypted_payload=packet.raw_radio_packet[16:],
                                remote_channel_name=name)
            if (self._trace_gateway_enabled and packet.packet_type == PacketType.TRACEROUTE
                    and not own and not is_broadcast(packet) and self._node_id
                    and packet.destination_id.lower().lstrip('!') != self._node_id):
                try:
                    from src.relay.mqtt_trace_gateway import transform_trace
                    key = _expand_key(base64.b64decode(self._channel_keys[name], validate=True))
                    body = transform_trace(
                        encrypted.encrypted_payload, key, int(packet.source_id, 16),
                        int(packet.destination_id, 16), int(packet.packet_id, 16),
                        int(self._node_id, 16), packet.hop_start, packet.hop_limit,
                        packet.signal.snr if packet.signal else None,
                    )
                    encrypted = replace(encrypted, encrypted_payload=body)
                    logger.info('MQTT trace uplink gateway appended id=%s', packet.packet_id)
                except Exception:
                    logger.warning('MQTT trace uplink mutation skipped id=%s', packet.packet_id, exc_info=True)
                    return False
            msg = self._mt_formatter._format_encrypted(encrypted)
            if msg is None:
                return False
            result = self._client.publish(msg.topic, msg.payload, qos=1)
            if result.rc == paho_mqtt.MQTT_ERR_SUCCESS:
                if trace_identity is not None:
                    self._remember_trace_bridge(trace_identity)
                if own_broadcast is not None:
                    self._remember_own_private_broadcast(own_broadcast)
                    if packet.packet_type == PacketType.TEXT:
                        logger.info("MQTT own private TEXT published via RF channel=%s id=%s", name, packet.packet_id)
                self._publish_count += 1
                self._last_publish_monotonic = time.monotonic()
                if packet.packet_type == PacketType.TRACEROUTE:
                    logger.info('MQTT private traceroute published channel=%s id=%s gateway=%s', name, packet.packet_id, self._gateway_id)
                return True
            return False
        if packet.protocol == Protocol.MESHTASTIC:
            # Public plaintext output requires default-key provenance.
            if packet.capture_source == "concentrator" and (
                packet.matched_channel_index != 0
                or name not in STANDARD_PRESETS
                or packet.channel_hash != _xor_hash(name, _DEFAULT_PSK)
            ):
                return False
            precision = min(15, max(0, precision)) if own and type(precision) is int else (0 if own and precision == "none" else 15)
        packet = prepare_packet(packet, precision)
        # Only preserve original RF ciphertext for known non-position broadcasts.
        # Do not bypass the shared location filter for POSITION or unknown types.
        if (
            original.protocol == Protocol.MESHTASTIC
            and original.packet_type in (PacketType.NODEINFO, PacketType.TELEMETRY)
            and original.decrypted
            and original.raw_radio_packet
            and len(original.raw_radio_packet) > 16
            and original.decoded_payload == packet.decoded_payload
        ):
            packet.encrypted_payload = original.raw_radio_packet[16:]
        messages = self._format_packet(packet)
        published = False
        for msg in messages:
            result = self._client.publish(msg.topic, msg.payload, qos=1)
            logger.debug("MQTT pub rc=%d topic=%s size=%d", result.rc, msg.topic, len(msg.payload))
            if result.rc == paho_mqtt.MQTT_ERR_SUCCESS:
                published = True

        if published:
            self._publish_count += 1
            self._last_publish_monotonic = time.monotonic()
            logger.debug("MQTT published %s (%s)", packet.packet_id, packet.packet_type.value)
        if self._ha_discovery:
            if published:
                self._ha_discovery.announce_node(packet)
                self._ha_discovery.publish_state(packet)
            # A suppressed POSITION may have no standard MQTT outputs, but
            # its old retained HA coordinates must not remain current.
            if packet.packet_type == PacketType.POSITION and not (
                packet.decoded_payload and packet.decoded_payload.get("latitude") is not None
                and packet.decoded_payload.get("longitude") is not None
            ):
                self._ha_discovery.clear_position(packet.source_id)

        return published

    def private_position_targets(self) -> list[tuple[int, str, int]]:
        """Private channels eligible for this node's MQTT POSITION.

        The returned channel index matches TxService's channel numbering:
        primary is 0 and configured private channels start at 1.
        """
        if (
            not self._config.enabled
            or not self._connected
            or not self._client
            or self._node_id is None
        ):
            return []

        targets: list[tuple[int, str, int]] = []
        for channel_index, (name, key_b64) in enumerate(
            self._channel_keys.items(), start=1
        ):
            policy = self._channel_policies.get(name)
            if not policy or policy.get("uplink_enabled") is not True:
                continue
            bits = policy.get("position_precision", 0)
            if type(bits) is not int or not 1 <= bits <= 32:
                continue
            try:
                key = _expand_key(base64.b64decode(key_b64, validate=True))
            except (ValueError, TypeError):
                continue
            if key == _DEFAULT_PSK or len(key) not in (16, 32) or not any(key):
                continue
            targets.append((channel_index, name, bits))
        return targets

    def configure_private_dm(self, crypto) -> None:
        """Bind native PKI crypto for endpoint-only private MQTT text."""
        self._private_dm_crypto = crypto

    def _private_dm_channel_allowed(self, name: str, direction: str) -> bool:
        # A named private secondary channel is a routing policy, not PKI
        # authentication. Never use public/default channels or the global PKI topic.
        if (not name or name == "PKI" or any(c in name for c in "/+#")
                or name not in self._channel_keys
                or self._channel_policies.get(name, {}).get(direction) is not True):
            return False
        try:
            key = base64.b64decode(self._channel_keys[name], validate=True)
        except (ValueError, TypeError):
            return False
        return len(key) in (16, 32) and any(key) and key != _DEFAULT_PSK

    def _decode_private_dm(self, ciphertext: bytes, pid: int, source: int, peer: int):
        """Authenticate the original PKI ciphertext; never fall back to PSK."""
        from meshtastic.protobuf.mesh_pb2 import Data
        crypto = self._private_dm_crypto
        if crypto is None or not crypto.has_pki():
            return None
        peer_key = crypto.lookup_public_key(peer)
        if not peer_key:
            return None
        plain = crypto.decrypt_meshtastic_pki(ciphertext, pid, source, peer_key)
        if plain is None:
            return None
        data = Data.FromString(plain)
        if data.portnum != 1 or not data.payload or len(data.payload) > 228:
            return None
        if not data.payload.decode("utf-8").strip():
            return None
        return data

    def publish_own_private_dm(self, raw: bytes, channel: int) -> bool:
        """Publish only original, locally generated PKI text on the selected topic."""
        if not self._config.enabled or not self._connected or not self._client:
            return False
        names = list(self._channel_keys)
        if not 1 <= channel <= len(names) or not 28 < len(raw) <= 255:
            return False
        name = names[channel - 1]
        if not self._private_dm_channel_allowed(name, "uplink_enabled"):
            return False
        try:
            from meshtastic.protobuf.mqtt_pb2 import ServiceEnvelope
            dest, source, pid = struct.unpack("<III", raw[:12])
            flags, channel_hash = raw[12:14]
            if (f"{source:08x}" != self._node_id or not pid or channel_hash != 0
                    or flags & 0x10 or not 0 < dest < 0xffffffff or dest == source
                    or (flags & 7) > ((flags >> 5) & 7)):
                return False
            if self._decode_private_dm(raw[16:], pid, source, dest) is None:
                return False
            packet = Packet(packet_id=f"{pid:08x}", source_id=f"{source:08x}",
                            destination_id=f"{dest:08x}", protocol=Protocol.MESHTASTIC,
                            packet_type=PacketType.TEXT, hop_limit=flags & 7,
                            hop_start=(flags >> 5) & 7, want_ack=bool(flags & 8),
                            channel_hash=0, encrypted_payload=raw[16:],
                            remote_channel_name=name, capture_source="mqtt_local")
            msg = self._mt_formatter._format_encrypted(packet)
            if msg is None:
                return False
            env = ServiceEnvelope.FromString(msg.payload)
            env.packet.pki_encrypted = True
            if self._client.publish(msg.topic, env.SerializeToString(), qos=1).rc != 0:
                return False
            self._publish_count += 1
            self._last_publish_monotonic = time.monotonic()
            logger.info("MQTT own private DM published channel=%s id=%08x dest=%08x", name, pid, dest)
            return True
        except Exception:
            logger.exception("MQTT own private DM publish failed")
            return False

    def _own_private_broadcast_recent(self, identity: tuple[str, int]) -> bool:
        seen = self._own_private_broadcast_ids.get(identity)
        return seen is not None and time.monotonic() - seen < 600

    def _remember_own_private_broadcast(self, identity: tuple[str, int]) -> None:
        self._own_private_broadcast_ids[identity] = time.monotonic()
        self._own_private_broadcast_ids.move_to_end(identity)
        while len(self._own_private_broadcast_ids) > 1024:
            self._own_private_broadcast_ids.popitem(last=False)

    def publish_own_private_text(self, raw: bytes, channel: int) -> bool:
        """Publish own native broadcast TEXT without waiting for an RF echo."""
        if not self._config.enabled or not self._connected or not self._client:
            return False
        names = list(self._channel_keys)
        if not 1 <= channel <= len(names) or not 16 < len(raw) <= 255:
            return False
        name = names[channel - 1]
        if (not name or name == "PKI" or any(c in name for c in "/+#")
                or self._channel_policies.get(name, {}).get("uplink_enabled") is not True):
            return False
        try:
            key = _expand_key(base64.b64decode(self._channel_keys[name], validate=True))
            if key == _DEFAULT_PSK or len(key) not in (16, 32) or not any(key):
                return False
            dest, source, pid = struct.unpack("<III", raw[:12])
            flags, channel_hash = raw[12:14]
            if (dest != 0xffffffff or f"{source:08x}" != self._node_id or not pid
                    or channel_hash != _xor_hash(name, key)
                    or flags & 0x10 or (flags & 7) > ((flags >> 5) & 7)):
                return False
            from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
            from meshtastic.protobuf.mesh_pb2 import Data
            decryptor = Cipher(algorithms.AES(key), modes.CTR(struct.pack("<QI", pid, source) + bytes(4))).decryptor()
            data = Data.FromString(decryptor.update(raw[16:]) + decryptor.finalize())
            if data.portnum != 1 or not data.payload or not data.payload.decode("utf-8").strip():
                return False
            identity = (name, pid)
            if self._own_private_broadcast_recent(identity):
                return False
            packet = Packet(packet_id=f"{pid:08x}", source_id=f"{source:08x}",
                            destination_id="ffffffff", protocol=Protocol.MESHTASTIC,
                            packet_type=PacketType.TEXT, hop_limit=flags & 7,
                            hop_start=(flags >> 5) & 7, want_ack=bool(flags & 8),
                            channel_hash=channel_hash, encrypted_payload=raw[16:],
                            remote_channel_name=name, capture_source="mqtt_local")
            msg = self._mt_formatter._format_encrypted(packet)
            if msg is None or self._client.publish(msg.topic, msg.payload, qos=1).rc != 0:
                return False
            self._remember_own_private_broadcast(identity)
            self._publish_count += 1
            self._last_publish_monotonic = time.monotonic()
            logger.info("MQTT own private TEXT published channel=%s id=%08x", name, pid)
            return True
        except Exception:
            logger.exception("MQTT own private TEXT publish failed")
            return False

    def publish_own_private_trace(self, raw: bytes, channel: int) -> bool:
        """Publish an original locally generated traceroute without RF loopback."""
        if not self._config.enabled or not self._connected or not self._client:
            return False
        names = list(self._channel_keys)
        if not 1 <= channel <= len(names) or not 16 < len(raw) <= 255:
            return False
        name = names[channel - 1]
        if self._channel_policies.get(name, {}).get("uplink_enabled") is not True:
            return False
        try:
            key = _expand_key(base64.b64decode(self._channel_keys[name], validate=True))
            if key == _DEFAULT_PSK or len(key) not in (16, 32) or not any(key):
                return False
            dest, source, pid = struct.unpack("<III", raw[:12])
            flags, channel_hash = raw[12:14]
            if (f"{source:08x}" != self._node_id or channel_hash != _xor_hash(name, key)
                    or flags & 0x10 or not 0 < dest < 0xffffffff):
                return False
            from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
            from meshtastic.protobuf.mesh_pb2 import Data
            decryptor = Cipher(algorithms.AES(key), modes.CTR(struct.pack("<QI", pid, source) + bytes(4))).decryptor()
            data = Data.FromString(decryptor.update(raw[16:]) + decryptor.finalize())
            if data.portnum != 70:
                return False
            packet = Packet(packet_id=f"{pid:08x}", source_id=f"{source:08x}",
                            destination_id=f"{dest:08x}", protocol=Protocol.MESHTASTIC,
                            packet_type=PacketType.TRACEROUTE, hop_limit=flags & 7,
                            hop_start=(flags >> 5) & 7, want_ack=bool(flags & 8),
                            channel_hash=channel_hash, encrypted_payload=raw[16:],
                            remote_channel_name=name, capture_source="mqtt_local")
            msg = self._mt_formatter._format_encrypted(packet)
            if msg is None or self._client.publish(msg.topic, msg.payload, qos=1).rc != 0:
                return False
            self._publish_count += 1
            self._last_publish_monotonic = time.monotonic()
            self._own_trace_ids[pid] = time.monotonic()
            while len(self._own_trace_ids) > 1024:
                self._own_trace_ids.popitem(last=False)
            logger.info("MQTT own traceroute published channel=%s id=%08x kind=%s", name, pid, "reply" if data.request_id else "request")
            return True
        except Exception:
            logger.exception("MQTT own traceroute publish failed")
            return False

    def _private_status_key(self, name: str) -> bytes | None:
        """Only explicit, non-public secondary-channel uplinks."""
        if (not name or name == "PKI" or any(c in name for c in "/+#")
                or self._channel_policies.get(name, {}).get("uplink_enabled") is not True):
            return None
        try:
            key = _expand_key(base64.b64decode(self._channel_keys[name], validate=True))
        except (KeyError, ValueError, TypeError):
            return None
        return key if len(key) in (16, 32) and any(key) and key != _DEFAULT_PSK else None

    def private_status_targets(self) -> list[tuple[int, str]]:
        """Secondary channels eligible for locally generated identity/device metrics."""
        if not self._config.enabled or not self._connected or not self._client or self._node_id is None:
            return []
        return [(index, name) for index, name in enumerate(self._channel_keys, start=1)
                if self._private_status_key(name) is not None]

    def publish_own_private_status(self, raw: bytes, *, channel_name: str, kind: str) -> bool:
        """Publish own NODEINFO or device TELEMETRY without an RF transmission."""
        if not self._config.enabled or not self._connected or not self._client:
            return False
        if kind not in ("nodeinfo", "telemetry") or not 16 < len(raw) <= 255:
            return False
        key = self._private_status_key(channel_name)
        if key is None:
            return False
        try:
            dest, source, pid = struct.unpack("<III", raw[:12])
            flags, channel_hash = raw[12:14]
            if (dest != 0xffffffff or f"{source:08x}" != self._node_id or not pid
                    or channel_hash != _xor_hash(channel_name, key)
                    or flags & 0x10 or (flags & 7) > ((flags >> 5) & 7)):
                return False
            from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
            from meshtastic.protobuf.mesh_pb2 import Data, User
            from meshtastic.protobuf.telemetry_pb2 import Telemetry
            decryptor = Cipher(algorithms.AES(key), modes.CTR(struct.pack("<QI", pid, source) + bytes(4))).decryptor()
            data = Data.FromString(decryptor.update(raw[16:]) + decryptor.finalize())
            if not data.payload or data.want_response or data.request_id or data.reply_id:
                return False
            if kind == "nodeinfo":
                if data.portnum != 4:
                    return False
                user = User.FromString(data.payload)
                if user.id != f"!{source:08x}":
                    return False
                packet_type = PacketType.NODEINFO
            else:
                if data.portnum != 67 or not Telemetry.FromString(data.payload).HasField("device_metrics"):
                    return False
                packet_type = PacketType.TELEMETRY
            identity = (channel_name, pid)
            if self._own_private_broadcast_recent(identity):
                return False
            packet = Packet(packet_id=f"{pid:08x}", source_id=f"{source:08x}",
                            destination_id="ffffffff", protocol=Protocol.MESHTASTIC,
                            packet_type=packet_type, hop_limit=flags & 7,
                            hop_start=(flags >> 5) & 7, want_ack=bool(flags & 8),
                            channel_hash=channel_hash, encrypted_payload=raw[16:],
                            remote_channel_name=channel_name, capture_source="mqtt_local")
            msg = self._mt_formatter._format_encrypted(packet)
            if msg is None or self._client.publish(msg.topic, msg.payload, qos=1).rc != 0:
                return False
            self._remember_own_private_broadcast(identity)
            self._publish_count += 1
            self._last_publish_monotonic = time.monotonic()
            logger.info("MQTT own private %s published channel=%s id=%08x", kind.upper(), channel_name, pid)
            return True
        except Exception:
            logger.exception("MQTT own private %s publish failed", kind.upper())
            return False

    def publish_own_private_position(
        self,
        raw_radio_packet: bytes,
        *,
        channel_name: str,
        precision_bits: int,
    ) -> bool:
        """Publish a locally generated private POSITION as ciphertext only."""
        if (
            not self._config.enabled
            or not self._connected
            or not self._client
            or self._node_id is None
            or len(raw_radio_packet) <= 16
        ):
            return False

        policy = self._channel_policies.get(channel_name)
        if (
            not policy
            or policy.get("uplink_enabled") is not True
            or policy.get("position_precision") != precision_bits
        ):
            return False

        key_b64 = self._channel_keys.get(channel_name)
        if not key_b64:
            return False
        try:
            key = _expand_key(base64.b64decode(key_b64, validate=True))
        except (ValueError, TypeError):
            return False
        if key == _DEFAULT_PSK or len(key) not in (16, 32) or not any(key):
            return False

        try:
            destination, source, packet_id = struct.unpack(
                "<III", raw_radio_packet[:12]
            )
        except struct.error:
            return False
        if destination != 0xFFFFFFFF or f"{source:08x}" != self._node_id:
            return False

        flags = raw_radio_packet[12]
        channel_hash = raw_radio_packet[13]
        expected_hash = _xor_hash(channel_name, key)
        if channel_hash != expected_hash:
            return False

        packet = Packet(
            packet_id=f"{packet_id:08x}",
            source_id=f"{source:08x}",
            destination_id="ffffffff",
            protocol=Protocol.MESHTASTIC,
            packet_type=PacketType.POSITION,
            hop_limit=flags & 0x07,
            hop_start=(flags >> 5) & 0x07,
            want_ack=bool(flags & 0x08),
            via_mqtt=False,
            channel_hash=channel_hash,
            encrypted_payload=raw_radio_packet[16:],
            raw_radio_packet=raw_radio_packet,
            decrypted=False,
            remote_channel_name=channel_name,
            capture_source="mqtt_local",
        )
        msg = self._mt_formatter._format_encrypted(packet)
        if msg is None:
            return False
        result = self._client.publish(msg.topic, msg.payload, qos=1)
        if result.rc != paho_mqtt.MQTT_ERR_SUCCESS:
            return False

        self._publish_count += 1
        self._last_publish_monotonic = time.monotonic()
        logger.info(
            "MQTT own private POSITION published: channel=%s bits=%d id=%08x",
            channel_name,
            precision_bits,
            packet_id,
        )
        return True

    def publish_map_report(self, report: MapReportData) -> bool:
        """Publish this Meshpoint's opt-in, MQTT-only map report."""
        if not self._connected or not self._client:
            return False

        try:
            message = build_map_report_message(
                report,
                topic_root=self._config.topic_root,
                mqtt_region=self._config.region,
            )
            result = self._client.publish(
                message.topic, message.payload, qos=1
            )
        except Exception:
            logger.exception("MQTT map report build/publish failed")
            return False

        if result.rc != 0:
            logger.warning("MQTT map report publish failed rc=%d", result.rc)
            return False

        self._publish_count += 1
        self._last_publish_monotonic = time.monotonic()
        self._last_map_report_monotonic = self._last_publish_monotonic
        logger.info(
            "MQTT map report published for !%08x to %s",
            report.node_id & 0xFFFFFFFF,
            message.topic,
        )
        return True

    def _passes_safety_gates(self, packet: Packet) -> bool:
        if not self._config.enabled or packet.via_mqtt:
            return False
        private_trace = (
            packet.protocol == Protocol.MESHTASTIC
            and packet.packet_type in (PacketType.TRACEROUTE, PacketType.ROUTING)
            and self._resolve_channel_name(packet) in self._channel_keys
        )
        if not is_broadcast(packet) and not private_trace:
            self._blocked_destination_count += 1
            now = time.monotonic()
            if self._last_privacy_log_monotonic is None or now - self._last_privacy_log_monotonic >= 60:
                logger.info(
                    "MQTT privacy: blocked direct-message or unrecognized destination "
                    "(%d total); broadcasts remain eligible",
                    self._blocked_destination_count,
                )
                self._last_privacy_log_monotonic = now
            return False
        if packet.packet_type == PacketType.ENCRYPTED:
            return False

        if not packet.decrypted and packet.encrypted_payload:
            return False

        channel_name = self._resolve_channel_name(packet)
        policy = self._channel_policies.get(channel_name)
        allowed = policy.get("uplink_enabled") is True if policy is not None else channel_name.lower() in self._allowed_channels
        if not allowed:
            logger.debug(
                "MQTT gate 2 blocked: channel '%s' not in allowed list", channel_name
            )
            return False

        return True

    def _private_packet_allowed(self, packet: Packet, name) -> bool:
        if not packet.decrypted or packet.capture_source != "concentrator":
            return False
        if not packet.raw_radio_packet or len(packet.raw_radio_packet) <= 16:
            return False
        if packet.packet_type not in (PacketType.TEXT, PacketType.NODEINFO, PacketType.TELEMETRY, PacketType.POSITION, PacketType.TRACEROUTE, PacketType.ROUTING):
            return False
        try:
            key = _expand_key(base64.b64decode(self._channel_keys[name], validate=True))
            if key == _DEFAULT_PSK or len(key) not in (16, 32) or not any(key):
                return False
            if packet.channel_hash != _xor_hash(name, key):
                return False
            # Verify against the captured ciphertext, not mutable key indices.
            from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
            from meshtastic.protobuf.mesh_pb2 import Data
            nonce = int(packet.packet_id, 16).to_bytes(8, "little") + int(packet.source_id, 16).to_bytes(4, "little") + bytes(4)
            decryptor = Cipher(algorithms.AES(key), modes.CTR(nonce)).decryptor()
            data = Data.FromString(decryptor.update(packet.raw_radio_packet[16:]) + decryptor.finalize())
            from src.relay.mqtt_formatter import PORTNUM_MAP
            if data.portnum != PORTNUM_MAP.get(packet.packet_type) or data.payload != packet.raw_app_payload:
                return False
            return True
        except Exception:
            return False

    def _resolve_channel_name(self, packet: Packet) -> str:
        if packet.protocol == Protocol.MESHTASTIC and packet.remote_channel_name:
            return packet.remote_channel_name
        return self._channel_resolver.resolve(
            packet.channel_hash, packet.protocol
        )

    def _format_packet(self, packet: Packet) -> list[MqttMessage]:
        messages: list[MqttMessage] = []

        if packet.protocol == Protocol.MESHTASTIC:
            msg = self._mt_formatter.format(packet)
            if msg:
                messages.append(msg)
            if self._config.publish_json:
                json_msg = self._mt_formatter.format_json(packet)
                if json_msg:
                    messages.append(json_msg)

        elif packet.protocol == Protocol.MESHCORE:
            msg = self._mc_formatter.format(packet)
            if msg:
                messages.append(msg)

        return messages

    def configure_downlink(self, tx_service, primary_name: str, primary_key: str, local_receive=None, observer=None) -> None:
        """Bind native TX on the asyncio thread, before accepting MQTT input."""
        self._downlink_loop = asyncio.get_running_loop()
        self._downlink_tx = tx_service
        self._downlink_local = local_receive
        self._downlink_observer = observer
        self._downlink_primary = (primary_name, primary_key)
        if self._connected and self._client:
            self._subscribe_downlink(self._client)

    def _downlink_keys(self) -> dict:
        if self._downlink_tx is None or self._downlink_primary is None:
            return {}
        keys = {self._downlink_primary[0]: self._downlink_primary[1]}
        keys.update(self._channel_keys)
        return {name: key for name, key in keys.items()
                if self._channel_policies.get(name, {}).get("downlink_enabled") is True
                and name and not any(c in name for c in "/+#")}

    def _subscribe_downlink(self, client) -> None:
        for name in self._downlink_keys():
            prefix = self._channel_prefixes.get(name, self._topic_prefix)
            topic = f"{prefix}/2/e/{name}/+"
            rc, _ = client.subscribe(topic, qos=1)
            logger.info("MQTT downlink subscribe: %s rc=%s", topic, rc)

    def _on_downlink_message(self, client, userdata, message) -> None:
        if message.retain or len(message.payload) > 4096:
            return
        loop = self._downlink_loop
        if loop is not None and not loop.is_closed():
            try:
                loop.call_soon_threadsafe(self._accept_downlink, message.topic, bytes(message.payload))
            except RuntimeError:
                pass

    def _accept_downlink(self, topic: str, payload: bytes) -> None:
        """Validate envelopes before scheduling bounded native RF transmission."""
        if self._ignore_mqtt():
            return
        try:
            from meshtastic.protobuf.mqtt_pb2 import ServiceEnvelope
            from meshtastic.protobuf.mesh_pb2 import Data
            from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
            from google.protobuf.message import DecodeError
            keys = self._downlink_keys()
            parts = topic.rsplit("/", 2)
            if len(parts) != 3:
                return
            prefix, name, gateway = parts
            expected = self._channel_prefixes.get(name, self._topic_prefix)
            if (prefix != f"{expected}/2/e" or name not in keys
                    or not gateway or gateway == self._gateway_id):
                return
            env = ServiceEnvelope.FromString(payload)
            if env.channel_id != name or env.gateway_id != gateway or not env.HasField("packet"):
                return
            pkt = env.packet
            source = getattr(pkt, "from")
            if (not 0 < source < 0xffffffff or not pkt.id or
                    f"{source:08x}" == self._node_id or pkt.via_mqtt or
                    not 0 < pkt.to <= 0xffffffff or pkt.hop_limit > 7 or
                    pkt.hop_start > 7 or pkt.hop_limit > pkt.hop_start):
                return
            key = _expand_key(base64.b64decode(keys[name], validate=True))
            if len(key) not in (16, 32) or not any(key):
                return
            channel_hash = _xor_hash(name, key)
            # Initially accept encrypted broadcast only; never re-encrypt an
            # altered decoded payload under an existing source/id nonce.
            if not pkt.HasField("encrypted") or not pkt.encrypted:
                return
            if pkt.pki_encrypted:
                # Endpoint-only DM: no MQTT-to-RF forwarding, even for known peers.
                if (pkt.channel != 0 or f"{pkt.to:08x}" != self._node_id
                        or self._downlink_local is None
                        or not self._private_dm_channel_allowed(name, "downlink_enabled")
                        or not 12 < len(pkt.encrypted) <= 239):
                    return
                data = self._decode_private_dm(pkt.encrypted, pkt.id, source, source)
                if data is None:
                    return
                channel_hash = 0
            else:
                if pkt.channel != channel_hash:
                    return
                nonce = struct.pack("<QI", pkt.id, source) + bytes(4)
                decryptor = Cipher(algorithms.AES(key), modes.CTR(nonce)).decryptor()
                data = Data.FromString(decryptor.update(pkt.encrypted) + decryptor.finalize())
                if pkt.to == 0xffffffff:
                    if data.portnum not in (1, 3, 4, 67):
                        return
                elif (name not in self._channel_keys or key == _DEFAULT_PSK
                      or data.portnum not in (5, 70)):
                    return
            trace_identity = None
            if data.portnum == 70 and pkt.to != 0xffffffff:
                trace_identity = (name, source, pkt.id, pkt.to)
                if self._trace_bridge_duplicate(trace_identity):
                    logger.info("MQTT trace duplicate suppressed direction=mqtt-to-local-or-rf id=%08x", pkt.id)
                    return
            hop_limit = pkt.hop_limit
            body = pkt.encrypted
            if (self._trace_gateway_enabled and data.portnum == 70
                    and pkt.to != 0xffffffff and self._node_id
                    and f'{pkt.to:08x}' != self._node_id):
                if hop_limit == 0:
                    return
                from src.relay.mqtt_trace_gateway import transform_trace
                body = transform_trace(body, key, source, pkt.to, pkt.id,
                                       int(self._node_id, 16), pkt.hop_start, hop_limit, None)
                hop_limit -= 1
                logger.info('MQTT trace downlink gateway appended id=%08x', pkt.id)
            flags = hop_limit | (pkt.hop_start << 5) | (0x08 if pkt.want_ack else 0) | 0x10
            raw = struct.pack("<IIIBBBB", pkt.to, source, pkt.id, flags,
                              channel_hash, 0, 0) + body
            if not 16 < len(raw) <= 255 or self._downlink_pending >= 4:
                return
            now = time.monotonic()
            while self._downlink_seen:
                if len(self._downlink_seen) < 4096 and now - next(iter(self._downlink_seen.values())) < 3600:
                    break
                self._downlink_seen.popitem(last=False)
            identity = (source, pkt.id)
            if identity in self._downlink_seen:
                return
            self._downlink_seen[identity] = now
            # Reserve before scheduling: an RF copy can arrive while delivery
            # or native TX is pending. The packet is already present on MQTT.
            if trace_identity is not None:
                self._remember_trace_bridge(trace_identity)
            self._downlink_pending += 1
            # Observe once after existing policy, validation and dedup gates.
            # Monitoring failures must never interfere with delivery.
            if self._downlink_observer is not None:
                try:
                    self._downlink_observer(raw, name, data, topic, gateway)
                except Exception:
                    logger.exception("MQTT dashboard observation failed")
            if f"{pkt.to:08x}" == self._node_id:
                asyncio.create_task(self._deliver_local_downlink(raw, name, pkt.id, data))
            elif pkt.to == 0xffffffff and data.portnum == 1 and self._downlink_local is not None:
                asyncio.create_task(self._deliver_broadcast_text(raw, name, pkt.id, data))
            else:
                asyncio.create_task(self._transmit_downlink(raw, name, pkt.id))
        except (ValueError, TypeError, AttributeError, DecodeError):
            logger.debug("MQTT downlink rejected malformed envelope")

    async def _deliver_broadcast_text(self, raw, name, packet_id, data):
        """One reserved downlink slot; display locally and retain native RF TX."""
        try:
            if not self._ignore_mqtt():
                await self._downlink_local(raw, name, data)
                logger.info("MQTT downlink LOCAL OK channel=%s id=%08x", name, packet_id)
        except Exception:
            logger.exception("MQTT broadcast local delivery failed")
        finally:
            # RF forwarding keeps its original independent error handling,
            # Ignore MQTT check and pending-slot release.
            await self._transmit_downlink(raw, name, packet_id)

    async def _deliver_local_downlink(self, raw, name, packet_id, data):
        try:
            if self._ignore_mqtt():
                return
            if self._downlink_local is not None:
                await self._downlink_local(raw, name, data)
                logger.info("MQTT downlink LOCAL OK channel=%s id=%08x", name, packet_id)
        except Exception:
            logger.exception("MQTT local delivery failed")
        finally:
            self._downlink_pending -= 1

    async def _transmit_downlink(self, raw: bytes, name: str, packet_id: int) -> None:
        try:
            if self._ignore_mqtt():
                return
            result = await self._downlink_tx.send_mqtt_downlink(raw)
            logger.info("MQTT downlink %s channel=%s id=%08x",
                        "TX OK" if result.success else "TX blocked", name, packet_id)
        except Exception:
            logger.exception("MQTT downlink TX failed")
        finally:
            self._downlink_pending -= 1

    def _on_connect(self, client, userdata, flags, rc) -> None:
        self._last_connect_rc = rc
        if rc == 0:
            self._connected = True
            self._connected_since_monotonic = time.monotonic()
            logger.info("MQTT publisher started as %s", self._gateway_id)
            logger.debug("MQTT connected to broker=%s", self._config.broker)
            self._subscribe_downlink(client)
            if self._config.homeassistant_discovery and self._client:
                self._ha_discovery = HomeAssistantDiscovery(self._client, self._gateway_id)
        else:
            self._connected = False
            logger.warning("MQTT connection refused (rc=%d)", rc)

    def _on_disconnect(self, client, userdata, rc) -> None:
        self._connected = False
        self._last_disconnect_rc = rc
        self._connected_since_monotonic = None
        if rc != 0:
            self._disconnect_count += 1
            logger.warning("MQTT unexpected disconnect (rc=%d), auto-reconnecting", rc)

    def _resolve_topic_prefix(self) -> str:
        root = (self._config.topic_root or "").strip().strip("/")
        region = (self._config.region or "").strip().strip("/")
        if not root and not region:
            return "msh/US"
        if not region:
            return root
        if not root:
            return region
        root_lower = root.lower()
        region_lower = region.lower()
        if root_lower == region_lower or root_lower.endswith(f"/{region_lower}"):
            return root
        return f"{root}/{region}"


class HomeAssistantDiscovery:
    """Publishes HA auto-discovery configs for mesh node sensors."""

    DISCOVERY_PREFIX = "homeassistant"

    def __init__(self, client: paho_mqtt.Client, gateway_id: str):
        self._client = client
        self._gateway_id = gateway_id
        self._announced_nodes: set[str] = set()

    def announce_node(self, packet: Packet) -> None:
        if not packet.decoded_payload:
            return

        node_id = packet.source_id
        if node_id in self._announced_nodes:
            return

        payload = packet.decoded_payload
        sensors = []

        if payload.get("battery_level") is not None:
            sensors.append(self._battery_config(node_id))
        if payload.get("temperature") is not None:
            sensors.append(self._temperature_config(node_id))
        if payload.get("latitude") is not None:
            sensors.append(self._gps_tracker_config(node_id))

        for topic, config_payload in sensors:
            self._client.publish(topic, config_payload, qos=1, retain=True)

        if sensors:
            self._announced_nodes.add(node_id)

    def publish_state(self, packet: Packet) -> None:
        """Publish retained state for Home Assistant discovery topics."""
        if not packet.decoded_payload or not packet.source_id:
            return

        node_id = packet.source_id
        payload = packet.decoded_payload

        if packet.packet_type == PacketType.TELEMETRY:
            state = {
                key: payload[key]
                for key in (
                    "battery_level",
                    "temperature",
                    "voltage",
                    "humidity",
                    "barometric_pressure",
                    "channel_utilization",
                    "air_util_tx",
                )
                if key in payload and payload[key] is not None
            }
            if state:
                topic = f"meshpoint/{node_id}/telemetry"
                self._client.publish(
                    topic,
                    json.dumps(state),
                    qos=1,
                    retain=True,
                )
            return

        if packet.packet_type == PacketType.POSITION:
            lat = payload.get("latitude")
            lon = payload.get("longitude")
            if lat is None or lon is None:
                return
            position = {
                "latitude": lat,
                "longitude": lon,
            }
            alt = payload.get("altitude")
            if alt is not None:
                position["altitude"] = alt
            topic = f"meshpoint/{node_id}/position"
            self._client.publish(
                topic,
                json.dumps(position),
                qos=1,
                retain=True,
            )

    def clear_position(self, node_id: str) -> None:
        if node_id:
            self._client.publish(f"meshpoint/{node_id}/position", b"", qos=1, retain=True)

    def _device_block(self, node_id: str) -> dict:
        return {
            "identifiers": [f"meshpoint_{node_id}"],
            "name": f"Mesh Node {node_id[-4:]}",
            "manufacturer": "Meshtastic",
            "via_device": self._gateway_id,
        }

    def _battery_config(self, node_id: str) -> tuple[str, str]:
        import json
        topic = f"{self.DISCOVERY_PREFIX}/sensor/meshpoint_{node_id}/battery/config"
        config = {
            "name": "Battery",
            "unique_id": f"meshpoint_{node_id}_battery",
            "device": self._device_block(node_id),
            "state_topic": f"meshpoint/{node_id}/telemetry",
            "value_template": "{{ value_json.battery_level }}",
            "unit_of_measurement": "%",
            "device_class": "battery",
        }
        return topic, json.dumps(config)

    def _temperature_config(self, node_id: str) -> tuple[str, str]:
        import json
        topic = f"{self.DISCOVERY_PREFIX}/sensor/meshpoint_{node_id}/temperature/config"
        config = {
            "name": "Temperature",
            "unique_id": f"meshpoint_{node_id}_temperature",
            "device": self._device_block(node_id),
            "state_topic": f"meshpoint/{node_id}/telemetry",
            "value_template": "{{ value_json.temperature }}",
            "unit_of_measurement": "°C",
            "device_class": "temperature",
        }
        return topic, json.dumps(config)

    def _gps_tracker_config(self, node_id: str) -> tuple[str, str]:
        import json
        topic = f"{self.DISCOVERY_PREFIX}/device_tracker/meshpoint_{node_id}/config"
        config = {
            "name": "Location",
            "unique_id": f"meshpoint_{node_id}_tracker",
            "device": self._device_block(node_id),
            "json_attributes_topic": f"meshpoint/{node_id}/position",
            "source_type": "gps",
        }
        return topic, json.dumps(config)


def _iso_from_monotonic(monotonic_at: float | None) -> str | None:
    if monotonic_at is None:
        return None
    elapsed = time.monotonic() - monotonic_at
    return datetime.fromtimestamp(
        time.time() - elapsed, tz=timezone.utc
    ).isoformat()


def _resolve_gateway_id(override: Optional[str], device_name: str) -> str:
    """Use explicit config override or derive from device name."""
    if override:
        raw = override.strip()
        if raw.startswith("!"):
            return raw.lower()
        return f"!{raw.lower()}"
    return _generate_gateway_id(device_name)


def _generate_gateway_id(device_name: str) -> str:
    """Deterministic Meshtastic-format gateway ID from device name.

    Format: !XXXXXXXX (8 hex chars) derived from device name hash.
    Broker requires standard node ID format for ServiceEnvelope distribution.
    """
    import hashlib
    digest = hashlib.md5(device_name.lower().encode(), usedforsecurity=False).hexdigest()[:8]  # nosec B324
    return f"!{digest}"
