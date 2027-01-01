"""Unified message transmission service for Meshtastic and MeshCore.

Routes outbound messages to the appropriate TX path: native SX1261
for Meshtastic, USB/TCP companion for MeshCore.
"""

from __future__ import annotations

import asyncio
import base64
import binascii
import hashlib
import logging
import random
import secrets
import time
from dataclasses import dataclass
from typing import Optional

from src.models.packet import Protocol
from src.transmit.duty_cycle import DutyCycleTracker
from src.transmit.discovery_exchange import (
    DiscoveryExchanges, matched_key, native_discovery, valid_key, valid_payload,
)
from src.transmit.native_airtime import duty_airtime_ms
from src.transmit.reply_hop_policy import MeshtasticReplyHopPolicy

logger = logging.getLogger(__name__)

BROADCAST_ADDR_MT = 0xFFFFFFFF
BROADCAST_ADDR_MC = 0xFFFF

RESERVED_NODE_IDS: frozenset[int] = frozenset({0x00000000, 0xFFFFFFFF})

PORTNUM_NODEINFO = 4
HW_MODEL_PRIVATE_HW = 255
HW_MODEL_PORTDUINO = 37
DEFAULT_HOP_LIMIT = 3

PRESET_DISPLAY_NAMES: dict[tuple[int, int], str] = {
    (7, 250): "ShortFast",
    (7, 500): "ShortTurbo",
    (8, 250): "ShortSlow",
    (9, 250): "MediumFast",
    (10, 250): "MediumSlow",
    (11, 250): "LongFast",
    (11, 500): "LongTurbo",
    (11, 125): "LongMod",
    (12, 125): "LongSlow",
    (12, 62): "VLongSlow",
}


@dataclass
class SendResult:
    """Outcome of a transmission attempt."""

    success: bool
    packet_id: str = ""
    protocol: str = ""
    timestamp: float = 0.0
    error: str = ""
    airtime_ms: int = 0
    heard_repeats: int | None = None
    status: str = "sent"


class TxService:
    """Orchestrates message sending across Meshtastic and MeshCore."""

    def __init__(
        self,
        wrapper=None,
        crypto=None,
        channel_plan=None,
        transmit_config=None,
        meshcore_tx=None,
        meshtasticd_tx=None,
        duty_tracker: Optional[DutyCycleTracker] = None,
        radio_config=None,
        primary_channel_name: str = "",
        device_id: Optional[str] = None,
        persist_derived_node_id: bool = True,
        node_repo=None,
        serial_sources: Optional[list] = None,
    ):
        self._wrapper = wrapper
        self._native_tx_lock = asyncio.Lock()
        self._mqtt_trace_publish = None
        self._mqtt_dm_publish = None
        self._mqtt_text_publish = None
        self._mqtt_status_targets = None
        self._mqtt_status_publish = None
        self.discovery_exchanges = DiscoveryExchanges()
        self.discovery_active_radio = None
        self.discovery_channel_config = None
        self._native_send_tasks = set()
        self._crypto = crypto
        self._channel_plan = channel_plan
        self._config = transmit_config
        self._meshcore_tx = meshcore_tx
        self._meshtasticd_tx = meshtasticd_tx
        self._duty = duty_tracker
        self._radio_config = radio_config
        self._primary_channel_name = primary_channel_name
        self._device_id = device_id
        self._builder = None
        self._packet_counter = random.randint(1, 0xFFFF)
        self._node_id_source: str = "random"
        self._source_node_id = self._resolve_node_id()
        if persist_derived_node_id:
            self._persist_derived_node_id_if_needed()
        self._device_metrics_provider = None
        self._local_stats_provider = None
        # Optional: route Meshtastic DMs via the USB stick that last
        # heard the contact (fork f6b2bcd / 55950c8).
        self._node_repo = node_repo
        self._serial_sources = serial_sources or []

    @property
    def meshtastic_enabled(self) -> bool:
        if self._meshtasticd_tx is not None and self._meshtasticd_tx.connected:
            return True
        if self._config is None or not self._config.enabled:
            return False
        return self._wrapper is not None

    @property
    def meshcore_enabled(self) -> bool:
        return self._meshcore_tx is not None and self._meshcore_tx.connected

    @property
    def source_node_id(self) -> int:
        if self._meshtasticd_tx is not None:
            source = getattr(self._meshtasticd_tx, '_source', None)
            node_hex = getattr(source, 'local_node_id_hex', None)
            if isinstance(node_hex, str) and node_hex:
                return int(node_hex, 16)
        return self._source_node_id

    def set_telemetry_reply_providers(
        self,
        device_metrics_provider=None,
        local_stats_provider=None,
    ) -> None:
        self._device_metrics_provider = device_metrics_provider
        self._local_stats_provider = local_stats_provider

    @staticmethod
    def _recipient_pubkey_for_reply(original, requester: int, crypto) -> bytes | None:
        """Use PKI only when the inbound request was PKI-encrypted (ch=0x00)."""
        if original.channel_hash != 0:
            return None
        if crypto is None:
            return None
        key = crypto.lookup_public_key(requester)
        if key is None:
            key = crypto.refresh_public_key_from_db(requester)
        return key

    @staticmethod
    def _reply_hop_fields(original, configured_hop_limit: int) -> tuple[int, int]:
        """Mirror firmware hop limits for want_response replies."""
        return MeshtasticReplyHopPolicy.reply_hop_fields(
            original.hop_limit,
            original.hop_start,
            configured_hop_limit,
        )

    @property
    def node_id_source(self) -> str:
        """Where the resolved node_id came from: 'config', 'derived', or 'random'."""
        return self._node_id_source

    async def send_text(
        self,
        text: str,
        destination: int | str = 0,
        protocol: str = "meshtastic",
        channel: int = 0,
        want_ack: bool = False,
        echo_hash: int | None = None,
        *,
        on_native_packet_id=None,
    ) -> SendResult:
        """Send a text message over the specified protocol.

        ``echo_hash`` stamps the on-air hash byte without changing which
        channel key encrypts the payload (keyed / name-mismatch replies).
        """
        if protocol.lower() in ("meshtastic", "mt"):
            return await self._send_meshtastic(
                text, destination, channel, want_ack, echo_hash,
                on_native_packet_id=on_native_packet_id,
            )
        elif protocol.lower() in ("meshcore", "mc"):
            return await self._send_meshcore(text, destination, channel)
        else:
            return SendResult(
                success=False, error=f"Unknown protocol: {protocol}"
            )

    async def send_nodeinfo(
        self,
        long_name: str,
        short_name: str,
        hw_model: int = HW_MODEL_PRIVATE_HW,
    ) -> SendResult:
        """Broadcast a Meshtastic NodeInfo packet announcing this Meshpoint.

        Lets recipient Meshtastic clients form a stable contact entry so
        DMs route to/from the Meshpoint correctly. Uses the same
        ``source_node_id`` as outbound text messages.
        """
        if not self.meshtastic_enabled:
            return SendResult(
                success=False,
                protocol="meshtastic",
                error="Meshtastic TX not available",
            )

        if self._meshtasticd_tx is not None:
            return await self._meshtasticd_tx.send_nodeinfo(
                long_name, short_name, hw_model=hw_model
            )

        builder = self._get_builder()
        if builder is None or not hasattr(builder, "build_nodeinfo"):
            return SendResult(
                success=False,
                protocol="meshtastic",
                error="NodeInfo builder unavailable",
            )

        packet_id = self._next_packet_id()
        channel_hash, channel_key = self._resolve_channel(0)
        public_key = None
        if self._crypto is not None:
            public_key = self._crypto.public_key

        try:
            nodeinfo_hop_limit = self._config.hop_limit if self._config else DEFAULT_HOP_LIMIT
            packet_bytes = builder.build_nodeinfo(
                source_id=self._source_node_id,
                packet_id=packet_id,
                long_name=long_name,
                short_name=short_name,
                hw_model=hw_model,
                public_key=public_key,
                channel_key=channel_key,
                channel_hash=channel_hash,
                hop_limit=nodeinfo_hop_limit,
                hop_start=nodeinfo_hop_limit,
            )
        except Exception as exc:
            logger.exception("NodeInfo build failed")
            return SendResult(
                success=False,
                protocol="meshtastic",
                packet_id=f"{packet_id:08x}",
                error=f"NodeInfo build failed: {exc}",
            )

        if packet_bytes is None:
            return SendResult(
                success=False,
                protocol="meshtastic",
                packet_id=f"{packet_id:08x}",
                error="NodeInfo packet build returned None",
            )

        self._publish_private_status(
            builder.build_nodeinfo, kind="nodeinfo", long_name=long_name,
            short_name=short_name, hw_model=hw_model, public_key=public_key,
        )

        logger.info(
            "TX NodeInfo: src=%08x id=%08x long=%r short=%r len=%d",
            self._source_node_id, packet_id, long_name, short_name,
            len(packet_bytes),
        )

        tx_pkt = self._build_hal_packet(packet_bytes)
        airtime_ms = await self._get_airtime(tx_pkt)

        if self._duty and not self._duty.check_budget(airtime_ms):
            return SendResult(
                success=False,
                protocol="meshtastic",
                packet_id=f"{packet_id:08x}",
                error="Duty cycle limit reached",
                airtime_ms=airtime_ms,
            )

        result_code = await self._send_native(tx_pkt, airtime_ms)
        if result_code == 0:
            return SendResult(
                success=True,
                protocol="meshtastic",
                packet_id=f"{packet_id:08x}",
                timestamp=time.time(),
                airtime_ms=airtime_ms,
            )
        return SendResult(
            success=False,
            protocol="meshtastic",
            packet_id=f"{packet_id:08x}",
            error=self._native_send_error(result_code),
        )

    async def _send_meshtastic(
        self,
        text: str,
        destination: int | str,
        channel: int,
        want_ack: bool,
        echo_hash: int | None = None,
        *,
        on_native_packet_id=None,
    ) -> SendResult:
        """Transmit via USB stick when that stick last heard the dest, else SX1261."""
        dest_int = self._resolve_destination(destination, Protocol.MESHTASTIC)

        if (
            on_native_packet_id is None
            and self._config is not None
            and self._config.enabled
            and dest_int != BROADCAST_ADDR_MT
        ):
            serial_source = await self._resolve_serial_send_source(dest_int)
            if serial_source is not None:
                channel_name = self._channel_name_for_index(channel)
                stick_channel_index = serial_source.resolve_channel_index(
                    channel_name
                )
                if stick_channel_index is None:
                    return SendResult(
                        success=False,
                        protocol="meshtastic",
                        error=(
                            f"{serial_source.name} has no channel named "
                            f"'{channel_name}' -- refusing to send on a "
                            "possibly-wrong channel"
                        ),
                    )
                result = serial_source.send_text(
                    text,
                    dest_int,
                    channel_index=stick_channel_index,
                    want_ack=want_ack,
                )
                return SendResult(
                    success=result["success"],
                    protocol="meshtastic",
                    packet_id=result["packet_id"],
                    timestamp=time.time(),
                    error=result["error"],
                )

        if not self.meshtastic_enabled:
            return SendResult(
                success=False,
                protocol="meshtastic",
                error="Meshtastic TX not available",
            )

        if self._meshtasticd_tx is not None:
            if on_native_packet_id is not None:
                return SendResult(success=False, protocol="meshtastic",
                                  error="Client TX requires native radio")
            return await self._meshtasticd_tx.send_text(
                text, destination, channel, want_ack
            )

        builder = self._get_builder()
        if builder is None:
            return SendResult(
                success=False,
                protocol="meshtastic",
                error="Packet builder unavailable",
            )

        packet_id = self._next_packet_id()
        if on_native_packet_id is not None:
            on_native_packet_id(packet_id)
        channel_hash, channel_key = self._resolve_channel(channel)
        if echo_hash is not None:
            channel_hash = echo_hash
        recipient_pubkey = None
        if dest_int != BROADCAST_ADDR_MT and self._crypto is not None:
            recipient_pubkey = self._crypto.lookup_public_key(dest_int)

        hop_limit = self._config.hop_limit if self._config else DEFAULT_HOP_LIMIT
        packet_bytes = builder.build_text_message(
            text=text,
            dest=dest_int,
            source_id=self._source_node_id,
            packet_id=packet_id,
            channel_key=channel_key,
            channel_hash=channel_hash,
            hop_limit=hop_limit,
            hop_start=hop_limit,
            want_ack=want_ack,
            recipient_public_key=recipient_pubkey,
        )
        if packet_bytes is None:
            return SendResult(
                success=False,
                protocol="meshtastic",
                packet_id=f"{packet_id:08x}",
                error="Packet build failed",
            )

        logger.info(
            "TX packet: dest=%08x src=%08x id=%08x hash=0x%02X len=%d hdr=%s",
            dest_int, self._source_node_id, packet_id, channel_hash,
            len(packet_bytes), packet_bytes[:16].hex(),
        )

        tx_pkt = self._build_hal_packet(packet_bytes)
        airtime_ms = await self._get_airtime(tx_pkt)

        logger.info(
            "TX HAL: freq=%d bw=%d sf=%d cr=%d pow=%d preamble=%d "
            "crc=%s hdr=%s pol=%s size=%d",
            tx_pkt.freq_hz, tx_pkt.bandwidth, tx_pkt.datarate,
            tx_pkt.coderate, tx_pkt.rf_power, tx_pkt.preamble,
            not tx_pkt.no_crc, not tx_pkt.no_header,
            "inv" if tx_pkt.invert_pol else "norm", tx_pkt.size,
        )

        if self._duty and not self._duty.check_budget(airtime_ms):
            return SendResult(
                success=False,
                protocol="meshtastic",
                packet_id=f"{packet_id:08x}",
                error="Duty cycle limit reached",
                airtime_ms=airtime_ms,
            )

        result_code = await self._send_native(tx_pkt, airtime_ms)

        if result_code == 0:
            # Own broadcast TEXT on an explicitly selected secondary channel.
            # Do not depend on hearing the RF retransmission to reach MQTT.
            if (self._mqtt_text_publish is not None and channel > 0
                    and dest_int == BROADCAST_ADDR_MT and echo_hash is None):
                try:
                    self._mqtt_text_publish(packet_bytes, channel)
                except Exception:
                    logger.exception("MQTT own TEXT publish callback failed")
            # Only own native PKI TEXT on an explicitly selected secondary
            # channel. MQTT policy and ciphertext validation live in publisher.
            if (self._mqtt_dm_publish is not None and channel > 0
                    and dest_int != BROADCAST_ADDR_MT and recipient_pubkey
                    and echo_hash is None):
                try:
                    self._mqtt_dm_publish(packet_bytes, channel)
                except Exception:
                    logger.exception("MQTT own DM publish callback failed")
            return SendResult(
                success=True,
                protocol="meshtastic",
                packet_id=f"{packet_id:08x}",
                timestamp=time.time(),
                airtime_ms=airtime_ms,
            )
        return SendResult(
            success=False,
            protocol="meshtastic",
            packet_id=f"{packet_id:08x}",
            error=self._native_send_error(result_code),
        )

    async def send_routing_ack(self, original) -> SendResult:
        """Reply with a Meshtastic routing ACK to an inbound DM."""
        if not self.meshtastic_enabled:
            return SendResult(success=False, protocol="meshtastic", error="TX unavailable")

        builder = self._get_builder()
        if builder is None or not hasattr(builder, "build_routing_ack"):
            return SendResult(success=False, protocol="meshtastic", error="Builder unavailable")

        try:
            request_id = int(original.packet_id, 16)
            dest = int(original.source_id, 16)
        except ValueError:
            return SendResult(success=False, protocol="meshtastic", error="Invalid packet ids")

        packet_id = self._next_packet_id()
        channel_hash = original.channel_hash
        _, channel_key = self._resolve_channel_by_hash(channel_hash)
        recipient_pubkey = self._recipient_pubkey_for_reply(
            original, dest, self._crypto
        )
        if channel_hash == 0 and recipient_pubkey is None:
            return SendResult(
                success=False,
                protocol="meshtastic",
                error="No public_key for PKI routing ACK recipient",
            )
        configured = self._config.hop_limit if self._config else DEFAULT_HOP_LIMIT
        hop_limit, hop_start = self._reply_hop_fields(original, configured)

        packet_bytes = builder.build_routing_ack(
            source_id=self._source_node_id,
            dest=dest,
            packet_id=packet_id,
            request_id=request_id,
            channel_key=channel_key,
            channel_hash=channel_hash,
            hop_limit=hop_limit,
            hop_start=hop_start,
            recipient_public_key=recipient_pubkey,
        )
        if packet_bytes is None:
            return SendResult(success=False, protocol="meshtastic", error="ACK build failed")

        return await self._send_built_packet(packet_bytes, packet_id, label="routing ACK")

    def set_mqtt_status_publisher(self, targets, callback) -> None:
        self._mqtt_status_targets = targets
        self._mqtt_status_publish = callback

    def _publish_private_status(self, build, *, kind: str, **fields) -> None:
        """Build independent ciphertext per opted-in private channel, MQTT-only.

        The primary RF packet and its airtime accounting remain unchanged.
        MQTT failures must not prevent the regular RF broadcast.
        """
        if self._mqtt_status_targets is None or self._mqtt_status_publish is None:
            return
        try:
            targets = self._mqtt_status_targets()
        except Exception:
            logger.exception("MQTT private status channel selection failed")
            return
        hop_limit = self._config.hop_limit if self._config else DEFAULT_HOP_LIMIT
        for channel, name in targets:
            try:
                channel_hash, key = self._resolve_channel(channel)
                if channel <= 0 or key is None:
                    continue
                raw = build(
                    source_id=self._source_node_id, packet_id=self._next_packet_id(),
                    channel_key=key, channel_hash=channel_hash,
                    hop_limit=hop_limit, hop_start=hop_limit, **fields,
                )
                if raw is not None:
                    self._mqtt_status_publish(raw, channel_name=name, kind=kind)
            except Exception:
                logger.exception("MQTT own private %s callback failed channel=%s", kind.upper(), name)

    def set_mqtt_text_publisher(self, callback) -> None:
        self._mqtt_text_publish = callback

    def set_mqtt_dm_publisher(self, callback) -> None:
        self._mqtt_dm_publish = callback

    def set_mqtt_trace_publisher(self, callback) -> None:
        self._mqtt_trace_publish = callback

    @property
    def discovery_enabled(self) -> bool:
        return bool(self._wrapper is not None and self._config is not None
                    and self._config.enabled and self._crypto is not None
                    and self.discovery_active_radio is not None
                    and self.discovery_channel_config is not None
                    and not (self._meshtasticd_tx is not None and self._meshtasticd_tx.connected))

    def _resolve_discovery_channel(self, channel):
        """Strict Meshtastic-only lookup in the same order as the UI."""
        if (type(channel) is not int or not 0 <= channel <= 7
                or self._crypto is None or self.discovery_channel_config is None):
            raise ValueError("Invalid discovery channel")
        config = self.discovery_channel_config()
        if channel == 0:
            key = self._crypto._default_key
            name, encoded = config.primary_channel_name, config.default_key_b64
        else:
            channels = list(config.channel_keys.items())
            if channel > len(channels):
                raise ValueError("Discovery channel unavailable")
            name, encoded = channels[channel - 1]
            key = self._crypto.get_channel_key(name)
        try:
            raw = base64.b64decode(encoded, validate=True)
        except (TypeError, ValueError, binascii.Error):
            raise ValueError("Invalid discovery channel key") from None
        if len(raw) not in (1, 16, 32):
            raise ValueError("Invalid discovery channel key")
        # CryptoService's shared table can also contain MeshCore keys. A
        # missing/overwritten key must not silently select a different network.
        if not valid_key(key) or self._crypto._expand_key(raw) != key:
            raise ValueError("Discovery channel key unavailable")
        channel_hash = self._crypto.compute_channel_hash(name, key)
        if not channel_hash:
            raise ValueError("Discovery requires a nonzero channel hash")
        return channel_hash, key

    async def send_discovery_request(
        self, destination: str, kind: str, channel: int = 0, hop_limit: int | None = None,
    ) -> SendResult:
        """One manual native RF request; pending until a correlated reply."""
        def failed(message, status="rejected"):
            return SendResult(success=False, protocol="meshtastic", error=message, status=status)

        if kind not in ("nodeinfo", "position"):
            return failed("Invalid discovery kind")
        if not self.discovery_enabled:
            return failed("Native Meshtastic TX unavailable", "unsupported")
        try:
            raw = destination.removeprefix("!")
            if len(raw) != 8 or any(c not in "0123456789abcdefABCDEF" for c in raw):
                raise ValueError
            dest = int(raw, 16)
        except (ValueError, AttributeError):
            return failed("Invalid discovery destination")
        if dest in RESERVED_NODE_IDS or dest == self._source_node_id:
            return failed("Invalid discovery destination")
        if hop_limit is None:
            hop_limit = self._config.hop_limit
        if type(hop_limit) is not int or not 0 <= hop_limit <= 7:
            return failed("Invalid hop limit")
        try:
            channel_hash, channel_key = self._resolve_discovery_channel(channel)
        except ValueError as exc:
            return failed(str(exc))
        builder = self._get_builder()
        if builder is None:
            return failed("Builder unavailable")
        packet_id = self._next_packet_id()
        if not packet_id:
            packet_id = self._next_packet_id()
        packet_bytes = builder.build_discovery_request(
            self._source_node_id, dest, packet_id, kind,
            channel_key=channel_key, channel_hash=channel_hash,
            hop_limit=hop_limit, long_name=self._config.long_name,
            short_name=self._config.short_name, hw_model=HW_MODEL_PORTDUINO,
            public_key=self._crypto.public_key,
        )
        if packet_bytes is None:
            return failed("Discovery packet build failed")
        rid = f"{packet_id:08x}"
        try:
            self.discovery_exchanges.begin(rid, f"{dest:08x}", kind, channel_hash, channel_key)
        except ValueError as exc:
            return failed(str(exc), "rate_limited")
        def guard():
            try:
                return self.discovery_enabled and self._resolve_discovery_channel(channel) == (channel_hash, channel_key)
            except Exception:
                return False

        try:
            result = await self._send_built_packet(
                packet_bytes, packet_id, label=f"{kind} request", guard=guard
            )
        except asyncio.CancelledError:
            self.discovery_exchanges.fail(rid, "Discovery transmission interrupted")
            raise
        except Exception:
            logger.exception("Discovery transmission failed")
            self.discovery_exchanges.fail(rid, "Discovery transmission failed")
            return SendResult(False, packet_id=rid, protocol="meshtastic",
                              error="Discovery transmission failed", status="transmission_failed")
        if not result.success:
            self.discovery_exchanges.fail(rid, result.error)
        result.packet_id = rid
        result.status = self.discovery_exchanges.status(rid)["status"]
        return result

    async def reply_nodeinfo(self, packet) -> None:
        """Reply to a valid directed RF NodeInfo request; never to MQTT or passive RF."""
        if not self.discovery_enabled or not native_discovery(packet):
            return
        if packet.packet_type.value != "nodeinfo" or packet.destination_id.lower() != f"{self._source_node_id:08x}":
            return
        data = packet.decoded_payload or {}
        if data.get("want_response") is not True or data.get("request_id") or not valid_payload(packet):
            return
        try:
            source, request_id = int(packet.source_id, 16), int(packet.packet_id, 16)
        except (TypeError, ValueError):
            return
        if (source in RESERVED_NODE_IDS or source == self._source_node_id
                or not 0 < source <= 0xffffffff or not 0 < request_id <= 0xffffffff):
            return
        key = matched_key(packet, self._crypto)

        def configured_key_still_matches():
            for channel in range(min(7, len(self.discovery_channel_config().channel_keys)) + 1):
                try:
                    if self._resolve_discovery_channel(channel) == (packet.channel_hash, key):
                        return True
                except ValueError:
                    continue
            return False

        def guard():
            # The receive callback is active-network only; recheck after queuing
            # too, in case the modem or channel keys changed in the meantime.
            try:
                return (self.discovery_enabled and self.discovery_active_radio is not None
                        and self.discovery_active_radio(packet)
                        and key is not None and matched_key(packet, self._crypto) == key
                        and configured_key_still_matches())
            except Exception:
                return False

        # Do not reply to a hash/name mismatch or to channel 0 (PKI).
        if not guard():
            return
        builder = self._get_builder()
        if builder is None or not self.discovery_exchanges.permit_reply(packet):
            return
        hops, _ = self._reply_hop_fields(packet, self._config.hop_limit)
        packet_id = self._next_packet_id()
        frame = builder.build_nodeinfo_reply(
            self._source_node_id, source, packet_id, channel_key=key,
            channel_hash=packet.channel_hash, hop_limit=hops, request_id=request_id,
            long_name=self._config.long_name, short_name=self._config.short_name,
            hw_model=HW_MODEL_PORTDUINO, public_key=self._crypto.public_key,
        )
        if frame is not None:
            result = await self._send_built_packet(frame, packet_id, label="nodeinfo reply", guard=guard)
            if not result.success:
                logger.warning("NodeInfo reply failed: %s", result.error)

    async def send_traceroute(
        self, destination: str | int, channel: int = 0, hop_limit: int | None = None,
        *, on_native_packet_id=None,
    ) -> SendResult:
        """Initiate a native channel-encrypted Meshtastic traceroute."""
        if not self.meshtastic_enabled or self._wrapper is None:
            return SendResult(success=False, protocol="meshtastic", error="Native TX unavailable")
        dest = self._resolve_destination(destination, Protocol.MESHTASTIC)
        if dest in RESERVED_NODE_IDS or dest == self._source_node_id or not 0 < dest <= 0xffffffff:
            return SendResult(success=False, protocol="meshtastic", error="Invalid traceroute destination")
        builder = self._get_builder()
        if builder is None:
            return SendResult(success=False, protocol="meshtastic", error="Builder unavailable")
        if not 0 <= channel <= 7 or self._crypto is None or (
            channel > 0 and channel > len(self._crypto._keys)
        ):
            return SendResult(success=False, protocol="meshtastic", error="Invalid traceroute channel")
        channel_hash, channel_key = self._resolve_channel(channel)
        if channel > 0 and channel_key is None:
            return SendResult(success=False, protocol="meshtastic", error="Channel key unavailable")
        packet_id = self._next_packet_id()
        if hop_limit is None:
            hop_limit = self._config.hop_limit if self._config else DEFAULT_HOP_LIMIT
        if not 0 <= hop_limit <= 7:
            return SendResult(success=False, protocol="meshtastic", error="Invalid hop limit")
        if on_native_packet_id is not None:
            on_native_packet_id(packet_id)
        packet_bytes = builder.build_traceroute_request(
            self._source_node_id, dest, packet_id,
            channel_key=channel_key, channel_hash=channel_hash,
            hop_limit=hop_limit,
        )
        if packet_bytes is None:
            return SendResult(success=False, protocol="meshtastic", error="Traceroute build failed")
        result = await self._send_built_packet(
            packet_bytes, packet_id, label="traceroute request"
        )
        if self._mqtt_trace_publish is not None:
            published = self._mqtt_trace_publish(packet_bytes, channel)
            if published and not result.success:
                return SendResult(success=True, protocol="meshtastic",
                                  packet_id=f"{packet_id:08x}", timestamp=time.time())
        return result

    async def send_traceroute_reply(self, original) -> SendResult:
        """Reply to a traceroute probe addressed to this node."""
        if not self.meshtastic_enabled:
            return SendResult(success=False, protocol="meshtastic", error="TX unavailable")

        builder = self._get_builder()
        if builder is None or not hasattr(builder, "build_traceroute_reply"):
            return SendResult(success=False, protocol="meshtastic", error="Builder unavailable")

        try:
            requester = int(original.source_id, 16)
            request_id = int(original.packet_id, 16)
        except ValueError:
            return SendResult(success=False, protocol="meshtastic", error="Invalid source id")

        rx_snr = (
            float(original.signal.snr)
            if original.signal and original.signal.snr is not None
            else None
        )
        route_nodes, snr_towards, route_back, snr_back = (
            self._build_traceroute_reply_data(original, rx_snr)
        )

        packet_id = self._next_packet_id()
        channel_hash = original.channel_hash
        _, channel_key = self._resolve_channel_by_hash(channel_hash)
        recipient_pubkey = self._recipient_pubkey_for_reply(
            original, requester, self._crypto
        )
        if channel_hash == 0 and recipient_pubkey is None:
            return SendResult(
                success=False,
                protocol="meshtastic",
                error="No public_key for PKI traceroute reply recipient",
            )
        configured = self._config.hop_limit if self._config else DEFAULT_HOP_LIMIT
        hop_limit, hop_start = self._reply_hop_fields(original, configured)

        packet_bytes = builder.build_traceroute_reply(
            source_id=self._source_node_id,
            dest=requester,
            packet_id=packet_id,
            route_nodes=route_nodes,
            request_id=request_id,
            snr_towards=snr_towards or None,
            route_back=route_back or None,
            snr_back=snr_back or None,
            channel_key=channel_key,
            channel_hash=channel_hash,
            hop_limit=hop_limit,
            hop_start=hop_start,
            recipient_public_key=recipient_pubkey,
        )
        if packet_bytes is None:
            return SendResult(
                success=False, protocol="meshtastic", error="Traceroute build failed"
            )

        result = await self._send_built_packet(
            packet_bytes, packet_id, label="traceroute reply"
        )
        # As with locally originated requests, publish the same encrypted
        # reply directly rather than depending on RF loopback. Only a unique
        # matching private channel is eligible; the publisher checks uplink.
        if self._mqtt_trace_publish is not None and channel_hash != 0 and channel_key is not None:
            channel = self._private_trace_reply_channel(original, channel_hash, channel_key)
            if channel is not None and self._mqtt_trace_publish(packet_bytes, channel):
                if not result.success:
                    return SendResult(success=True, protocol="meshtastic",
                                      packet_id=f"{packet_id:08x}", timestamp=time.time())
        return result

    def _private_trace_reply_channel(self, original, channel_hash, channel_key):
        if self._crypto is None:
            return None
        name_hint = getattr(original, "remote_channel_name", None)
        matches = []
        for index, (name, key) in enumerate(self._crypto._keys.items(), 1):
            if (key == channel_key
                    and self._crypto.compute_channel_hash(name, key) == channel_hash):
                matches.append((index, name))
        if len(matches) != 1 or (name_hint and name_hint != matches[0][1]):
            return None
        return matches[0][0]

    async def send_telemetry(
        self,
        *,
        battery_level: int = 101,
        voltage: float = 5.0,
        channel_utilization: float = 0.0,
        air_util_tx: float = 0.0,
        uptime_seconds: int = 0,
    ) -> SendResult:
        if not self.meshtastic_enabled:
            return SendResult(success=False, protocol="meshtastic", error="TX unavailable")

        builder = self._get_builder()
        if builder is None or not hasattr(builder, "build_telemetry"):
            return SendResult(success=False, protocol="meshtastic", error="Builder unavailable")

        packet_id = self._next_packet_id()
        channel_hash, channel_key = self._resolve_channel(0)
        hop_limit = self._config.hop_limit if self._config else DEFAULT_HOP_LIMIT

        packet_bytes = builder.build_telemetry(
            source_id=self._source_node_id,
            packet_id=packet_id,
            battery_level=battery_level,
            voltage=voltage,
            channel_utilization=channel_utilization,
            air_util_tx=air_util_tx,
            uptime_seconds=uptime_seconds,
            channel_key=channel_key,
            channel_hash=channel_hash,
            hop_limit=hop_limit,
            hop_start=hop_limit,
        )
        if packet_bytes is None:
            return SendResult(success=False, protocol="meshtastic", error="Telemetry build failed")

        self._publish_private_status(
            builder.build_telemetry, kind="telemetry", battery_level=battery_level,
            voltage=voltage, channel_utilization=channel_utilization,
            air_util_tx=air_util_tx, uptime_seconds=uptime_seconds,
        )
        return await self._send_built_packet(packet_bytes, packet_id, label="telemetry")

    async def send_telemetry_reply(self, original) -> SendResult:
        """Reply to an inbound telemetry request addressed to this node."""
        if not self.meshtastic_enabled:
            return SendResult(success=False, protocol="meshtastic", error="TX unavailable")

        builder = self._get_builder()
        if builder is None or not hasattr(builder, "build_telemetry_reply"):
            return SendResult(success=False, protocol="meshtastic", error="Builder unavailable")

        try:
            requester = int(original.source_id, 16)
            request_id = int(original.packet_id, 16)
        except ValueError:
            return SendResult(success=False, protocol="meshtastic", error="Invalid source id")

        payload = original.decoded_payload or {}
        variant = payload.get("telemetry_variant", "device_metrics")
        if variant == "local_stats":
            metrics = (
                self._local_stats_provider() if self._local_stats_provider else {}
            )
        else:
            metrics = (
                self._device_metrics_provider() if self._device_metrics_provider else {}
            )

        packet_id = self._next_packet_id()
        channel_hash = original.channel_hash
        _, channel_key = self._resolve_channel_by_hash(channel_hash)
        recipient_pubkey = self._recipient_pubkey_for_reply(
            original, requester, self._crypto
        )
        if channel_hash == 0 and recipient_pubkey is None:
            return SendResult(
                success=False,
                protocol="meshtastic",
                error="No public_key for PKI telemetry reply recipient",
            )
        configured = self._config.hop_limit if self._config else DEFAULT_HOP_LIMIT
        hop_limit, hop_start = self._reply_hop_fields(original, configured)

        build_kwargs = {
            "source_id": self._source_node_id,
            "dest": requester,
            "packet_id": packet_id,
            "request_id": request_id,
            "variant": variant,
            "telemetry_time": int(time.time()),
            "channel_key": channel_key,
            "channel_hash": channel_hash,
            "hop_limit": hop_limit,
            "hop_start": hop_start,
            "recipient_public_key": recipient_pubkey,
        }
        if variant == "local_stats":
            build_kwargs.update(
                {
                    "uptime_seconds": int(metrics.get("uptime_seconds", 0)),
                    "channel_utilization": float(
                        metrics.get("channel_utilization", 0.0)
                    ),
                    "air_util_tx": float(metrics.get("air_util_tx", 0.0)),
                    "num_packets_tx": int(metrics.get("num_packets_tx", 0)),
                    "num_packets_rx": int(metrics.get("num_packets_rx", 0)),
                    "num_packets_rx_bad": int(metrics.get("num_packets_rx_bad", 0)),
                    "num_online_nodes": int(metrics.get("num_online_nodes", 0)),
                    "num_total_nodes": int(metrics.get("num_total_nodes", 0)),
                    "num_tx_relay": int(metrics.get("num_tx_relay", 0)),
                }
            )
            noise_floor = metrics.get("noise_floor")
            if noise_floor is not None:
                build_kwargs["noise_floor"] = int(noise_floor)
        else:
            build_kwargs.update(
                {
                    "battery_level": int(metrics.get("battery_level", 101)),
                    "voltage": float(metrics.get("voltage", 5.0)),
                    "channel_utilization": float(
                        metrics.get("channel_utilization", 0.0)
                    ),
                    "air_util_tx": float(metrics.get("air_util_tx", 0.0)),
                    "uptime_seconds": int(metrics.get("uptime_seconds", 0)),
                }
            )

        packet_bytes = builder.build_telemetry_reply(**build_kwargs)
        if packet_bytes is None:
            return SendResult(
                success=False, protocol="meshtastic", error="Telemetry reply build failed"
            )

        return await self._send_built_packet(
            packet_bytes, packet_id, label="telemetry reply"
        )

    def build_position_packet(
        self,
        latitude: float,
        longitude: float,
        altitude: float | None = None,
        *,
        channel: int = 0,
        precision_bits: int | None = None,
    ) -> tuple[bytes, int, int] | None:
        """Build, but do not transmit, an encrypted POSITION packet.

        This is used by the MQTT own-position path for private channels so
        MQTT can carry the exact ciphertext a Meshtastic node would emit,
        without exposing plaintext coordinates to the broker.
        """
        builder = self._get_builder()
        if builder is None or not hasattr(builder, "build_position"):
            return None

        packet_id = self._next_packet_id()
        channel_hash, channel_key = self._resolve_channel(channel)
        hop_limit = self._config.hop_limit if self._config else DEFAULT_HOP_LIMIT
        packet_bytes = builder.build_position(
            source_id=self._source_node_id,
            packet_id=packet_id,
            latitude=latitude,
            longitude=longitude,
            altitude=altitude,
            precision_bits=precision_bits,
            channel_key=channel_key,
            channel_hash=channel_hash,
            hop_limit=hop_limit,
            hop_start=hop_limit,
        )
        if packet_bytes is None:
            return None
        return packet_bytes, packet_id, channel_hash

    async def send_position(
        self,
        latitude: float,
        longitude: float,
        altitude: float | None = None,
    ) -> SendResult:
        if not self.meshtastic_enabled:
            return SendResult(success=False, protocol="meshtastic", error="TX unavailable")

        built = self.build_position_packet(latitude, longitude, altitude)
        if built is None:
            return SendResult(success=False, protocol="meshtastic", error="Position build failed")

        packet_bytes, packet_id, _channel_hash = built
        return await self._send_built_packet(packet_bytes, packet_id, label="position")

    @staticmethod
    def _native_send_error(code: int) -> str:
        if code == -7:
            return "Discovery RF context changed"
        if code == -6:
            return "Invalid or unavailable HAL airtime"
        if code == -2:
            return "Duty cycle limit reached"
        return f"Native transmission failed or did not complete (HAL code {code})"

    async def _send_native(self, packet, airtime_ms: int, *, guard=None) -> int:
        # Fail closed before queuing: an unknown airtime cannot be budgeted.
        if type(airtime_ms) is not int or airtime_ms <= 0:
            return -6

        async def transmit():
            async with self._native_tx_lock:
                if guard is not None and not guard():
                    return -7
                # Recheck after queueing: another sender may consume the budget.
                if self._duty and not self._duty.check_budget(airtime_ms):
                    return -2
                try:
                    def send():
                        if guard is not None and not guard():
                            return False, -7
                        return True, self._wrapper.send(packet)
                    attempted, code = await asyncio.to_thread(send)
                    if not attempted:
                        return code
                except Exception:
                    logger.exception("Native send failed")
                    code = -1
                # Failed completion can still have occupied airtime. Reserve it
                # conservatively; a retry must not reset the duty-cycle budget.
                if self._duty:
                    self._duty.record_tx(airtime_ms)
                return code

        task = asyncio.create_task(transmit())
        self._native_send_tasks.add(task)
        task.add_done_callback(self._native_send_tasks.discard)
        # HTTP cancellation must not release TX ownership or skip accounting.
        return await asyncio.shield(task)

    async def _send_built_packet(
        self, packet_bytes: bytes, packet_id: int, *, label: str, guard=None
    ) -> SendResult:
        tx_pkt = self._build_hal_packet(packet_bytes)
        airtime_ms = await self._get_airtime(tx_pkt)

        if self._duty and not self._duty.check_budget(airtime_ms):
            return SendResult(
                success=False,
                protocol="meshtastic",
                packet_id=f"{packet_id:08x}",
                error="Duty cycle limit reached",
                airtime_ms=airtime_ms,
            )

        result_code = (await self._send_native(tx_pkt, airtime_ms, guard=guard)
                       if guard is not None else await self._send_native(tx_pkt, airtime_ms))
        if result_code == 0:
            logger.info("TX %s OK: id=%08x airtime=%dms", label, packet_id, airtime_ms)
            return SendResult(
                success=True,
                protocol="meshtastic",
                packet_id=f"{packet_id:08x}",
                timestamp=time.time(),
                airtime_ms=airtime_ms,
            )
        return SendResult(
            success=False,
            protocol="meshtastic",
            packet_id=f"{packet_id:08x}",
            error=self._native_send_error(result_code),
        )

    async def send_mqtt_downlink(self, raw: bytes) -> SendResult:
        """Transmit a validated MQTT frame without changing its ciphertext."""
        if not self.meshtastic_enabled or self._wrapper is None or not 16 < len(raw) <= 255:
            return SendResult(success=False, protocol="meshtastic",
                              error="Native TX unavailable or invalid frame")
        frame = bytearray(raw)
        frame[12] |= 0x10  # via_mqtt
        frame[14] = 0  # no RF next-hop route inherited from remote gateway
        frame[15] = self.source_node_id & 0xFF
        packet_id = int.from_bytes(frame[8:12], "little")
        return await self._send_built_packet(bytes(frame), packet_id, label="MQTT downlink")

    async def send_raw_relay(
        self, raw_radio_bytes: bytes
    ) -> SendResult:
        """Forward a Meshtastic frame with one fewer hop remaining.

        Stamp this node as the latest relay while preserving the source,
        packet ID, channel, next hop and encrypted payload.

        Used by RelayManager when the onboard SX1302 is available;
        replaces the legacy USB-companion ``MeshtasticTransmitter``
        path which had to rewrite the source identity.
        """
        if not self.meshtastic_enabled:
            return SendResult(
                success=False,
                protocol="meshtastic",
                error="Meshtastic TX not available",
            )

        if len(raw_radio_bytes) < 16:
            return SendResult(
                success=False,
                protocol="meshtastic",
                error="Packet too short (need full 16-byte header)",
            )

        flags = raw_radio_bytes[12]
        hop_limit = flags & 0x07
        if hop_limit == 0:
            return SendResult(
                success=False,
                protocol="meshtastic",
                error="Packet has no hops remaining",
            )

        new_flags = (flags & ~0x07) | (hop_limit - 1)
        new_packet = bytearray(raw_radio_bytes)
        new_packet[12] = new_flags
        new_packet[15] = self.source_node_id & 0xFF
        new_packet_bytes = bytes(new_packet)

        tx_pkt = self._build_hal_packet(new_packet_bytes)
        airtime_ms = await self._get_airtime(tx_pkt)

        if self._duty and not self._duty.check_budget(airtime_ms):
            return SendResult(
                success=False,
                protocol="meshtastic",
                error="Duty cycle limit reached",
                airtime_ms=airtime_ms,
            )

        logger.info(
            "Relay TX (native): hops %d -> %d, size=%d, airtime=%dms",
            hop_limit, hop_limit - 1, len(new_packet_bytes), airtime_ms,
        )

        result_code = await self._send_native(tx_pkt, airtime_ms)
        if result_code == 0:
            return SendResult(
                success=True,
                protocol="meshtastic",
                timestamp=time.time(),
                airtime_ms=airtime_ms,
            )

        return SendResult(
            success=False,
            protocol="meshtastic",
            error=self._native_send_error(result_code),
            airtime_ms=airtime_ms,
        )

    async def _send_meshcore(
        self, text: str, destination: int | str, channel: int
    ) -> SendResult:
        """Send a message through the MeshCore companion."""
        if not self.meshcore_enabled:
            return SendResult(
                success=False,
                protocol="meshcore",
                error="MeshCore companion not connected",
            )

        is_broadcast = (
            destination == 0
            or destination == BROADCAST_ADDR_MC
            or str(destination).lower() in ("broadcast", "ffff", "0")
        )

        if is_broadcast:
            mc_result = await self._meshcore_tx.send_channel_message(
                channel, text
            )
        else:
            mc_result = await self._meshcore_tx.send_direct_message(
                destination, text
            )

        return SendResult(
            success=mc_result.success,
            protocol="meshcore",
            packet_id=mc_result.packet_id,
            heard_repeats=mc_result.heard_repeats,
            status=mc_result.status,
            timestamp=time.time(),
            error=mc_result.error,
        )

    def _get_builder(self):
        """Lazy-load the Meshtastic packet builder."""
        if self._builder is not None:
            self._builder.ok_to_mqtt = getattr(self._config, "config_ok_to_mqtt", False) is True
            return self._builder
        try:
            from src.transmit.meshtastic_builder import (
                MeshtasticPacketBuilder,
            )
            self._builder = MeshtasticPacketBuilder(
                self._crypto,
                ok_to_mqtt=getattr(self._config, "config_ok_to_mqtt", False) is True,
            )
            return self._builder
        except Exception:
            logger.exception("Failed to load MeshtasticPacketBuilder")
            return None

    def _build_hal_packet(self, packet_bytes: bytes):
        """Populate a LgwPktTxS struct from raw packet bytes."""
        from src.hal.sx1302_types import LgwPktTxS
        from src.hal.sx1302_wrapper import (
            BW_KHZ_TO_HAL,
            BW_250KHZ,
            MOD_LORA,
            TX_MODE_IMMEDIATE,
        )

        radio = self._radio_config
        tx_pkt = LgwPktTxS()
        tx_pkt.freq_hz = (
            int(radio.frequency_mhz * 1_000_000) if radio else 906_875_000
        )
        tx_pkt.tx_mode = TX_MODE_IMMEDIATE
        tx_pkt.count_us = 0
        tx_pkt.rf_chain = 0
        tx_pkt.rf_power = self._config.tx_power_dbm
        tx_pkt.modulation = MOD_LORA
        tx_pkt.freq_offset = 0
        bw_khz = int(radio.bandwidth_khz) if radio else 250
        tx_pkt.bandwidth = BW_KHZ_TO_HAL.get(bw_khz, BW_250KHZ)
        tx_pkt.datarate = radio.spreading_factor if radio else 11
        tx_pkt.coderate = self._resolve_coderate(
            radio.coding_rate if radio else "4/8"
        )
        tx_pkt.invert_pol = False
        tx_pkt.f_dev = 0
        tx_pkt.preamble = 16
        tx_pkt.no_crc = False
        tx_pkt.no_header = False
        tx_pkt.size = len(packet_bytes)

        for i, b in enumerate(packet_bytes[:256]):
            tx_pkt.payload[i] = b

        return tx_pkt

    async def _get_airtime(self, tx_pkt) -> int:
        """Correct the legacy HAL duty charge, not the radio TX timeout."""
        try:
            hal_ms = await asyncio.to_thread(self._wrapper.get_time_on_air, tx_pkt)
        except Exception:
            logger.exception("Cannot determine native TX airtime")
            return 0
        return duty_airtime_ms(tx_pkt, hal_ms)

    def _next_packet_id(self) -> int:
        self._packet_counter = (self._packet_counter + 1) & 0xFFFFFFFF
        return self._packet_counter

    def _resolve_node_id(self) -> int:
        """Resolve the 4-byte Meshtastic source node ID.

        Priority:
          1. ``transmit.node_id`` from config (user override).
          2. Deterministic derivation from ``device.device_id`` so the
             ID stays the same across service restarts.
          3. CSPRNG fallback (rare: only legacy installs that never ran
             the wizard and have no device_id).
        """
        configured = self._config.node_id if self._config is not None else None
        if configured is not None and configured not in RESERVED_NODE_IDS:
            self._node_id_source = "config"
            logger.info(
                "source_node_id=0x%08x (source: config)", configured
            )
            return configured

        if self._device_id:
            value = self._derive_node_id(self._device_id)
            self._node_id_source = "derived"
            logger.info(
                "source_node_id=0x%08x (source: device_id, "
                "stable across restarts)",
                value,
            )
            return value

        value = self._random_non_reserved()
        self._node_id_source = "random"
        logger.warning(
            "source_node_id=0x%08x (source: RANDOM, will change on every "
            "restart). Set transmit.node_id in local.yaml or run "
            "`meshpoint setup` for a stable identity.",
            value,
        )
        return value

    def _persist_derived_node_id_if_needed(self) -> None:
        """Write the auto-derived node_id back to local.yaml so the dashboard
        and runtime stay in sync.

        Only fires when the source is ``derived`` (auto-computed from
        device_id). Pinned values are already on disk; ``random`` is a
        transient warning state we deliberately don't lock in.
        """
        if self._node_id_source != "derived":
            return
        try:
            from src.config import save_section_to_yaml
            save_section_to_yaml("transmit", {"node_id": self._source_node_id})
            logger.info(
                "Persisted auto-derived node_id=0x%08x to local.yaml",
                self._source_node_id,
            )
            if self._config is not None:
                self._config.node_id = self._source_node_id
            self._node_id_source = "config"
        except Exception as exc:
            logger.warning(
                "Could not persist auto-derived node_id (continuing with "
                "in-memory value): %s",
                exc,
            )

    @staticmethod
    def _derive_node_id(device_id: str) -> int:
        """Derive a 32-bit node_id from device_id, skipping reserved values."""
        digest = hashlib.sha256(device_id.encode("utf-8")).digest()
        for offset in range(0, 28, 4):
            value = int.from_bytes(digest[offset:offset + 4], "big")
            if value not in RESERVED_NODE_IDS:
                return value
        raise RuntimeError(
            "sha256 produced 7 reserved values in a row for device_id"
        )

    @staticmethod
    def _random_non_reserved() -> int:
        """Cryptographically random 32-bit node_id avoiding reserved values."""
        while True:
            value = secrets.randbits(32)
            if value not in RESERVED_NODE_IDS:
                return value

    async def _resolve_serial_send_source(self, dest_int: int):
        """USB stick that last heard *dest_int*, if any and still connected.

        Credit: javastraat/meshpoint ``f6b2bcd``.
        """
        if not self._node_repo or not self._serial_sources:
            return None
        try:
            lookup_id = f"{dest_int:08x}"
            source_name = await self._node_repo.get_latest_capture_source(
                lookup_id
            )
        except Exception:
            logger.debug("Serial send-source lookup failed", exc_info=True)
            return None
        if not source_name:
            return None
        for src in self._serial_sources:
            if src.name == source_name and getattr(src, "connected", False):
                return src
        return None

    def _channel_name_for_index(self, channel: int) -> str:
        """Meshpoint channel name for a dashboard channel index.

        Used to map to a USB stick's independently numbered channel table.
        Credit: javastraat/meshpoint ``55950c8``.
        """
        if channel != 0 and self._crypto is not None:
            channel_keys = list(self._crypto._keys.items())
            if channel - 1 < len(channel_keys):
                return channel_keys[channel - 1][0]
        return self._primary_channel_name or self._get_preset_name()

    def _resolve_channel(self, channel: int) -> tuple[int, bytes | None]:
        """Resolve channel index to (hash, encryption_key).

        Returns the correct hash and key for the given channel so TX
        packets are encrypted with the right PSK.
        """
        if self._crypto is None:
            return 0x08, None
        try:
            keys = self._crypto.get_all_keys()
            if channel == 0:
                key = keys[0]
                name = self._primary_channel_name
            else:
                channel_keys = list(self._crypto._keys.items())
                if channel - 1 < len(channel_keys):
                    ch_name, key = channel_keys[channel - 1]
                    name = ch_name
                else:
                    key = keys[0]
                    name = self._primary_channel_name

            h = self._crypto.compute_channel_hash(name, key)
            logger.info("Channel %d hash: 0x%02X (name=%s)", channel, h, name)
            return h, key
        except (IndexError, Exception):
            logger.debug("Channel hash fallback to 0x08", exc_info=True)
            return 0x08, None

    @staticmethod
    def _build_traceroute_reply_data(
        original, rx_snr: float | None
    ) -> tuple[list[int], list[int], list[int], list[int]]:
        """Build RouteDiscovery fields like Meshtastic firmware at the destination.

        Relays append node ids plus SNR on the way in. The target only appends the
        final-hop SNR (SNRonly) and does not add itself to ``route``. Meshtastic 2.5+
        also expects ``route_back`` / ``snr_back`` on the response.
        """
        payload = original.decoded_payload or {}
        route_nodes: list[int] = []
        for node_hex in payload.get("route") or []:
            try:
                route_nodes.append(int(node_hex, 16))
            except (TypeError, ValueError):
                continue

        snr_towards: list[int] = []
        for val in payload.get("snr_towards") or []:
            try:
                snr_towards.append(int(val))
            except (TypeError, ValueError):
                continue

        encoded_snr: int | None = None
        if rx_snr is not None:
            encoded_snr = int(round(float(rx_snr) * 4))

        if encoded_snr is not None:
            snr_towards.append(encoded_snr)

        # The return path is populated by relays and the requester on RX.
        route_back: list[int] = []
        snr_back: list[int] = []

        return route_nodes, snr_towards, route_back, snr_back

    def _resolve_channel_by_hash(self, channel_hash: int) -> tuple[int, bytes | None]:
        """Resolve encryption key from a captured on-air channel hash."""
        if self._crypto is None:
            return channel_hash, None
        try:
            primary_name = self._primary_channel_name
            all_keys = self._crypto.get_all_keys()
            if all_keys:
                primary_hash = self._crypto.compute_channel_hash(
                    primary_name, all_keys[0]
                )
                if primary_hash == channel_hash:
                    return channel_hash, all_keys[0]
            for i, (ch_name, key) in enumerate(self._crypto._keys.items(), start=1):
                if i < len(all_keys):
                    h = self._crypto.compute_channel_hash(ch_name, all_keys[i])
                    if h == channel_hash:
                        return channel_hash, all_keys[i]
            if all_keys:
                return channel_hash, all_keys[0]
        except Exception:
            logger.debug("Channel-by-hash lookup failed", exc_info=True)
        return channel_hash, None

    def _get_preset_name(self) -> str:
        """Derive the Meshtastic modem preset display name from radio params."""
        if not self._radio_config:
            return "LongFast"
        sf = self._radio_config.spreading_factor
        bw = int(self._radio_config.bandwidth_khz)
        return PRESET_DISPLAY_NAMES.get((sf, bw), "Custom")

    @staticmethod
    def _resolve_destination(
        destination: int | str, protocol: Protocol
    ) -> int:
        if isinstance(destination, str):
            dest_lower = destination.lower()
            if dest_lower in ("broadcast", "all", "ffff", "ffffffff", "0"):
                return BROADCAST_ADDR_MT
            raw = destination.lstrip("!")
            try:
                return int(raw, 16)
            except ValueError:
                return BROADCAST_ADDR_MT
        if destination == 0:
            return BROADCAST_ADDR_MT
        return destination

    @staticmethod
    def _resolve_coderate(coding_rate: str) -> int:
        """Map coding rate string to HAL constant."""
        rate_map = {
            "4/5": 0x01,
            "4/6": 0x02,
            "4/7": 0x03,
            "4/8": 0x04,
        }
        return rate_map.get(coding_rate, 0x01)

