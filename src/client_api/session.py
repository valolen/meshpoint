"""Shared Meshtastic client configuration and native message session."""
import base64
import logging
import math
import secrets
import time
from collections import OrderedDict
from datetime import datetime

from src.models.packet import Protocol
from src.decode import portnum_handlers as ports

from meshtastic.protobuf import mesh_pb2

logger = logging.getLogger(__name__)

# Experimental client protocol compatibility identifier, not the Meshpoint release.
CLIENT_COMPAT_VERSION = "2.7.26"


def enum_set(message, field, name):
    descriptor = message.DESCRIPTOR.fields_by_name.get(field)
    if descriptor and descriptor.enum_type:
        value = descriptor.enum_type.values_by_name.get(str(name))
        if value is None and str(name).isdigit():
            value = descriptor.enum_type.values_by_number.get(int(name))
        if value is not None:
            setattr(message, field, value.number)


def node_info(number, long_name, short_name, lat=None, lon=None, alt=None):
    msg = mesh_pb2.FromRadio()
    node = msg.node_info
    node.num = number
    node.user.id = f"!{number:08x}"
    node.user.long_name = long_name or node.user.id
    node.user.short_name = short_name or f"{number:08x}"[-4:]
    if lat is not None and lon is not None:
        node.position.latitude_i = round(lat * 1e7)
        node.position.longitude_i = round(lon * 1e7)
        if alt is not None:
            node.position.altitude = round(alt)
    return msg


class ClientSession:
    def __init__(self, config, identity, pipeline, tx_service, channel_resolver=None,
                 *, tx_enabled=False, message_repo=None):
        self.config = config
        self.identity = identity
        self.pipeline = pipeline
        self.tx_service = tx_service
        self.channel_resolver = channel_resolver
        self.tx_enabled = tx_enabled
        self.ble_active = False
        self.message_repo = message_repo
        self.pending = OrderedDict()
        self.recent = OrderedDict()
        self.trace_responses = OrderedDict()
        self.implicit_acks = OrderedDict()
        self.text_responses = OrderedDict()

    def _expire_ids(self):
        cutoff = time.monotonic() - 600
        for cache in (self.pending, self.recent, self.implicit_acks):
            while cache and (next(iter(cache.values()))[-1] < cutoff or len(cache) > 1024):
                cache.popitem(last=False)

    @staticmethod
    def queue_status(client_id, success):
        msg = mesh_pb2.FromRadio()
        status = msg.queueStatus
        status.mesh_packet_id = client_id
        status.res = 0 if success else 1
        status.free = 1
        status.maxlen = 1
        return msg

    async def send_packet(self, packet):
        """Accept native text or traceroute TX, never trust client RF packet ID."""
        self._expire_ids()
        client_id = packet.id
        local = self.tx_service.source_node_id
        destination = packet.to
        names = [self.config.meshtastic.primary_channel_name,
                 *self.config.meshtastic.channel_keys]
        if (not self.tx_enabled or not client_id
                or getattr(packet, "from") not in (0, local)
                or destination in (0, local)
                or not 0 <= packet.channel < min(8, len(names))
                or not packet.HasField("decoded")
                or packet.decoded.portnum not in (ports.PORTNUM_TEXT, ports.PORTNUM_TRACEROUTE)):
            return self.queue_status(client_id, False)
        port = packet.decoded.portnum
        text = None
        if port == ports.PORTNUM_TEXT:
            try:
                text = packet.decoded.payload.decode("utf-8")
            except UnicodeDecodeError:
                return self.queue_status(client_id, False)
            if not text.strip() or len(packet.decoded.payload) > 228:
                return self.queue_status(client_id, False)
        else:
            if destination == 0xffffffff or packet.hop_limit > 7:
                return self.queue_status(client_id, False)
            # Clients initiate an empty RouteDiscovery request. Never accept
            # forged route contents or an inbound reply as a TX request.
            if packet.decoded.payload or packet.decoded.request_id:
                return self.queue_status(client_id, False)
        fingerprint = (destination, packet.channel, port, packet.decoded.payload,
                       packet.want_ack, packet.hop_limit)
        if client_id in self.recent:
            previous, success, _ = self.recent[client_id]
            return self.queue_status(client_id, previous == fingerprint and success)
        self.recent[client_id] = (fingerprint, False, time.monotonic())
        air_id = None

        def allocated(number):
            nonlocal air_id
            air_id = number
            self.pending[number] = (client_id, destination, port, time.monotonic())

        try:
            if port == ports.PORTNUM_TRACEROUTE:
                result = await self.tx_service.send_traceroute(
                    destination=destination, channel=packet.channel,
                    hop_limit=packet.hop_limit or None,
                    on_native_packet_id=allocated)
            else:
                result = await self.tx_service.send_text(
                    text=text, destination=destination, protocol="meshtastic",
                    channel=packet.channel, want_ack=packet.want_ack,
                    on_native_packet_id=allocated)
        except Exception:
            logger.exception("Client packet TX failed")
            if air_id is not None:
                self.pending.pop(air_id, None)
            return self.queue_status(client_id, False)
        if not result.success and air_id is not None:
            self.pending.pop(air_id, None)
        self.recent[client_id] = (fingerprint, result.success, time.monotonic())
        self.recent.move_to_end(client_id)
        if result.success and text is not None and self.message_repo is not None:
            try:
                node_id = (f"broadcast:meshtastic:{packet.channel}"
                           if destination == 0xffffffff else f"{destination:08x}")
                node = (None if destination == 0xffffffff else
                        await self.pipeline.node_repo.get_by_id(node_id))
                name = (names[packet.channel] if destination == 0xffffffff else
                        (node.display_name if node else "!" + node_id))
                await self.message_repo.save_sent(
                    text=text, node_id=node_id, node_name=name,
                    protocol="meshtastic", channel=packet.channel,
                    packet_id=result.packet_id, status=result.status)
            except Exception:
                logger.exception("Client text sent, but message storage failed")
        return self.queue_status(client_id, result.success)

    async def responses(self, request):
        if request.WhichOneof("payload_variant") != "want_config_id":
            return
        number = self.tx_service.source_node_id
        msg = mesh_pb2.FromRadio()
        msg.my_info.my_node_num = number
        yield msg
        msg = mesh_pb2.FromRadio()
        msg.metadata.firmware_version = CLIENT_COMPAT_VERSION
        from src.transmit.tx_service import HW_MODEL_PORTDUINO
        msg.metadata.hw_model = HW_MODEL_PORTDUINO
        yield msg
        ident = self.identity
        local = node_info(number, ident.long_name, ident.short_name,
                          ident.latitude, ident.longitude, ident.altitude)
        local.node_info.user.hw_model = HW_MODEL_PORTDUINO
        crypto = getattr(self.pipeline, "_crypto", None)
        key = getattr(crypto, "public_key", None)
        if isinstance(key, bytes) and len(key) == 32:
            local.node_info.user.public_key = key
        yield local
        for node in await self.pipeline.node_repo.get_all_with_signal(limit=5000):
            if node["protocol"] != "meshtastic":
                continue
            try:
                num = int(node["node_id"].lstrip("!"), 16)
                if not 0 < num < 0xffffffff or num == number:
                    continue
                msg = node_info(num, node["long_name"], node["short_name"],
                                node["latitude"], node["longitude"], node["altitude"])
                info = msg.node_info
                info.is_favorite = bool(node.get("is_favorite", False))
                info.last_heard = int(datetime.fromisoformat(node["last_heard"]).timestamp())
                enum_set(info.user, "hw_model", node["hardware_model"])
                enum_set(info.user, "role", node["role"])
                if node.get("latest_snr") is not None:
                    info.snr = float(node["latest_snr"])
                if node.get("latest_hops") is not None and "hops_away" in info.DESCRIPTOR.fields_by_name:
                    info.hops_away = int(node["latest_hops"])
                for key, field in (("latest_battery", "battery_level"),
                                   ("latest_voltage", "voltage"),
                                   ("latest_channel_util", "channel_utilization"),
                                   ("latest_air_util", "air_util_tx")):
                    if node.get(key) is not None:
                        setattr(info.device_metrics, field,
                                int(node[key]) if field == "battery_level" else float(node[key]))
                if node.get("public_key"):
                    try:
                        key = bytes.fromhex(node["public_key"])
                        if len(key) == 32:
                            info.user.public_key = key
                    except (ValueError, TypeError):
                        pass
            except (ValueError, TypeError, OverflowError):
                continue
            yield msg
        yield self.lora_config_response()
        yield self.position_config_response()
        yield self.bluetooth_config_response()
        yield self.mqtt_config_response()
        for msg in self.channel_config_responses():
            yield msg
        msg = mesh_pb2.FromRadio()
        msg.config_complete_id = request.want_config_id
        yield msg

    def position_config_response(self):
        from src.transmit.broadcast_interval import clamp_interval_minutes

        msg = mesh_pb2.FromRadio()
        pos = msg.config.position
        cfg = self.config.transmit.position
        pos.position_broadcast_secs = clamp_interval_minutes(
            cfg.interval_minutes,
            field_name="transmit.position.interval_minutes") * 60
        pos.fixed_position = cfg.coordinate_source == "static"
        location = self.config.location
        source = getattr(getattr(self.pipeline, "location_source", None),
                         "source_name", None)
        gps_active = source is not None and source != "static"
        enum_set(pos, "gps_mode", "ENABLED" if gps_active else "DISABLED")
        if gps_active:
            pos.gps_update_interval = location.update_interval_seconds
        # Fixed coordinates are carried in local NodeInfo.position, not
        # Config.PositionConfig; RF and MQTT privacy policies differ.
        return msg

    def bluetooth_config_response(self):
        msg = mesh_pb2.FromRadio()
        # BlueZ adapter presence alone is not Meshtastic GATT availability.
        msg.config.bluetooth.enabled = self.ble_active
        if self.ble_active:
            enum_set(msg.config.bluetooth, "mode", "RANDOM_PIN")
        return msg

    def mqtt_config_response(self):
        from src.relay.mqtt_formatter import _build_topic_prefix

        cfg = self.config.mqtt
        msg = mesh_pb2.FromRadio()
        mqtt = msg.moduleConfig.mqtt
        mqtt.enabled = cfg.enabled
        mqtt.address = f"{cfg.broker}:{cfg.port}" if cfg.port != 1883 else cfg.broker
        mqtt.username = cfg.username
        # Never disclose broker credentials on unauthenticated TCP.
        mqtt.json_enabled = cfg.publish_json
        mqtt.tls_enabled = cfg.tls_enabled
        mqtt.root = _build_topic_prefix(cfg.topic_root, cfg.region)
        # Native publisher mixes encrypted and decoded envelopes; there is
        # no equivalent global encryption_enabled configuration.
        mqtt.proxy_to_client_enabled = False
        return msg

    def channel_config_responses(self):
        from src.relay.channel_policy import channel_mqtt_policy

        mt = self.config.meshtastic
        channels = [(mt.primary_channel_name, mt.default_key_b64),
                    *mt.channel_keys.items()]
        for index, (name, key) in enumerate(channels[:8]):
            msg = mesh_pb2.FromRadio()
            msg.channel.index = index
            settings = msg.channel.settings
            settings.name = name
            policy = channel_mqtt_policy(self.config.mqtt, name, index, key)
            settings.uplink_enabled = policy["uplink_enabled"]
            settings.downlink_enabled = policy["downlink_enabled"]
            settings.module_settings.position_precision = policy["position_precision"]
            # Only advertise the well-known public default key. Never export
            # private keys on the unauthenticated TCP transport.
            if key == "AQ==":
                settings.psk = b"\x01"
            enum_set(msg.channel, "role", "PRIMARY" if index == 0 else "SECONDARY")
            yield msg

    def lora_config_response(self):
        """Report native radio parameters and the actual TX configuration."""
        from src.radio.presets import preset_from_params

        radio = self.config.radio
        tx = self.config.transmit
        msg = mesh_pb2.FromRadio()
        lora = msg.config.lora
        enum_set(lora, "region", radio.region)
        # Native Meshpoint uses explicit modulation and frequency settings.
        # Report matching preset as metadata, without enabling preset mode.
        preset = preset_from_params(radio.spreading_factor,
                                    radio.bandwidth_khz, radio.coding_rate)
        if preset:
            enum_set(lora, "modem_preset", preset)
        lora.use_preset = False
        lora.spread_factor = radio.spreading_factor
        lora.bandwidth = round(radio.bandwidth_khz)
        lora.coding_rate = int(str(radio.coding_rate).split("/")[-1])
        lora.hop_limit = tx.hop_limit
        lora.config_ok_to_mqtt = tx.config_ok_to_mqtt is True
        lora.ignore_mqtt = tx.ignore_mqtt is True
        lora.tx_power = tx.tx_power_dbm
        lora.tx_enabled = bool(tx.enabled)
        if radio.frequency_mhz:
            lora.override_frequency = radio.frequency_mhz
        if radio.slot is not None:
            lora.channel_num = radio.slot
        return msg

    def packet_response(self, packet):
        """Forward decoded traffic for this node or a known broadcast channel."""
        if packet.protocol != Protocol.MESHTASTIC or not packet.decrypted:
            return None
        payload = packet.decoded_payload or {}
        port = getattr(ports, "PORTNUM_" + packet.packet_type.name, None)
        if port is None or (packet.raw_app_payload is None and port != ports.PORTNUM_ROUTING):
            return None
        destination = int(packet.destination_id.lstrip("!"), 16)
        local = self.tx_service.source_node_id
        if destination not in (local, 0xffffffff):
            return None
        names = [self.config.meshtastic.primary_channel_name,
                 *self.config.meshtastic.channel_keys]
        channel = None
        if packet.remote_channel_name in names:
            channel = names.index(packet.remote_channel_name)
        elif packet.capture_source == "meshtasticd":
            channel = payload.get("channel_index", packet.channel_hash)
        elif self.channel_resolver is not None:
            channel = self.channel_resolver.lookup(packet.channel_hash)
        pki = destination == local and packet.channel_hash == 0 and packet.matched_channel_index is None and channel is None
        if pki:
            channel = 0
        if not isinstance(channel, int) or not 0 <= channel < min(8, len(names)):
            return None
        source = int(packet.source_id.lstrip("!"), 16)
        native_id = int(packet.packet_id, 16)
        self._expire_ids()
        # A returned copy of our own broadcast is not a new text message.
        # Only a matching pending send and an overheard RF relay can
        # generate a successful local implicit ACK.
        if source == local and port == ports.PORTNUM_TEXT:
            own = self.pending.get(native_id)
            if own is not None:
                client_id, target, original_port, _ = own
                sent = self.recent.get(client_id)
                if (original_port != ports.PORTNUM_TEXT or target != destination
                        or sent is None or sent[0][:4] !=
                        (destination, channel, port, packet.raw_app_payload)):
                    return None
                if (destination != 0xffffffff or packet.via_mqtt
                        or packet.capture_source != "concentrator"
                        or not 0 <= packet.hop_limit < packet.hop_start
                        or native_id in self.implicit_acks):
                    return None
                self.implicit_acks[native_id] = (time.monotonic(),)
                self._expire_ids()
                ack = mesh_pb2.FromRadio()
                out = ack.packet
                setattr(out, "from", local)
                out.to = local
                out.id = secrets.randbelow(0xffffffff) + 1
                out.channel = channel
                out.rx_time = int(packet.timestamp.timestamp())
                out.decoded.portnum = ports.PORTNUM_ROUTING
                out.decoded.request_id = client_id
                routing = mesh_pb2.Routing()
                routing.error_reason = 0
                out.decoded.payload = routing.SerializeToString()
                if "relay_node" in out.DESCRIPTOR.fields_by_name:
                    out.relay_node = packet.relay_node
                if packet.signal:
                    if packet.signal.rssi is not None:
                        out.rx_rssi = round(packet.signal.rssi)
                    if packet.signal.snr is not None:
                        out.rx_snr = packet.signal.snr
                logger.info("Client implicit ACK: native=%08x client=%08x", native_id, client_id)
                return ack
        # A text message can reach the concentrator through MQTT and RF,
        # or through several RF relays. Keep all capture records but send
        # only one copy to each client transport session.
        if port == ports.PORTNUM_TEXT:
            key = (source, native_id)
            now = time.monotonic()
            while self.text_responses and (
                next(iter(self.text_responses.values())) < now - 600
            ):
                self.text_responses.popitem(last=False)
            if key in self.text_responses:
                logger.debug("Client duplicate text suppressed: source=%08x native=%08x",
                             source, native_id)
                return None
            self.text_responses[key] = now
            while len(self.text_responses) > 4096:
                self.text_responses.popitem(last=False)
        msg = mesh_pb2.FromRadio()
        out = msg.packet
        setattr(out, "from", source)
        out.to = destination
        out.id = int(packet.packet_id, 16)
        out.channel = channel
        out.hop_limit = packet.hop_limit
        out.hop_start = packet.hop_start
        out.want_ack = packet.want_ack
        out.via_mqtt = packet.via_mqtt
        out.rx_time = int(packet.timestamp.timestamp())
        if packet.signal:
            if packet.signal.rssi is not None:
                out.rx_rssi = round(packet.signal.rssi)
            if packet.signal.snr is not None:
                out.rx_snr = packet.signal.snr
        out.decoded.portnum = port
        out.decoded.payload = packet.raw_app_payload or b""
        request_id = int(payload.get("request_id", 0))
        self._expire_ids()
        pending = self.pending.get(request_id)
        if pending and destination == local:
            client_id, target, original_port, _ = pending
            valid_port = (port == ports.PORTNUM_ROUTING or
                          (port == ports.PORTNUM_TRACEROUTE and
                           original_port == ports.PORTNUM_TRACEROUTE))
            if valid_port and (target == 0xffffffff or
                               int(packet.source_id.lstrip("!"), 16) == target):
                request_id = client_id
        out.decoded.request_id = request_id
        # At the receiving endpoint, firmware normally adds the measured
        # final-hop SNR to the return route. Do this only on our API copy.
        if (port == ports.PORTNUM_TRACEROUTE and destination == local
                and request_id and packet.signal is not None
                and packet.signal.snr is not None
                and packet.capture_source != "mqtt"
                and not packet.via_mqtt
                and math.isfinite(packet.signal.snr)):
            try:
                route = mesh_pb2.RouteDiscovery.FromString(out.decoded.payload)
                # Exactly one missing sample: never guess intermediate hops
                # or append twice if the capture source already completed it.
                encoded = round(packet.signal.snr * 4)
                if (len(route.snr_back) == len(route.route_back)
                        and -127 <= encoded <= 127):
                    route.snr_back.append(encoded)
                    out.decoded.payload = route.SerializeToString()
            except Exception:
                logger.debug("Unable to complete client trace SNR", exc_info=True)
        # The concentrator intentionally retains alternative RF return paths.
        # A standard client expects one result per trace request, however.
        # Suppress extra copies here only, after validating routing/correlation.
        if port == ports.PORTNUM_TRACEROUTE and destination == local and request_id:
            key = (int(payload.get("request_id", 0)),
                   getattr(out, "from"), destination)
            now = time.monotonic()
            while self.trace_responses and (
                next(iter(self.trace_responses.values())) < now - 600
                or len(self.trace_responses) >= 1024
            ):
                self.trace_responses.popitem(last=False)
            if key in self.trace_responses:
                return None
            self.trace_responses[key] = now
        return msg
