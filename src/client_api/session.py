"""Shared read-only Meshtastic client configuration session."""
import base64
from datetime import datetime

from src.models.packet import Protocol
from src.decode import portnum_handlers as ports

from meshtastic.protobuf import mesh_pb2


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
    def __init__(self, config, identity, pipeline, tx_service, channel_resolver=None):
        self.config = config
        self.identity = identity
        self.pipeline = pipeline
        self.tx_service = tx_service
        self.channel_resolver = channel_resolver

    async def responses(self, request):
        if request.WhichOneof("payload_variant") != "want_config_id":
            return
        number = self.tx_service.source_node_id
        msg = mesh_pb2.FromRadio()
        msg.my_info.my_node_num = number
        yield msg
        msg = mesh_pb2.FromRadio()
        msg.metadata.firmware_version = self.identity.firmware_version
        enum_set(msg.metadata, "hw_model", "PRIVATE_HW")
        yield msg
        ident = self.identity
        yield node_info(number, ident.long_name, ident.short_name,
                        ident.latitude, ident.longitude, ident.altitude)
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
                        key = base64.b64decode(node["public_key"], validate=True)
                        if len(key) == 32:
                            info.user.public_key = key
                    except (ValueError, TypeError):
                        pass
            except (ValueError, TypeError, OverflowError):
                continue
            yield msg
        radio = self.config.radio
        msg = mesh_pb2.FromRadio()
        lora = msg.config.lora
        enum_set(lora, "region", radio.region)
        lora.use_preset = False
        lora.spread_factor = radio.spreading_factor
        lora.bandwidth = round(radio.bandwidth_khz)
        lora.coding_rate = int(str(radio.coding_rate).split("/")[-1])
        lora.hop_limit = self.config.transmit.hop_limit
        lora.tx_power = radio.tx_power_dbm
        if radio.frequency_mhz:
            lora.override_frequency = radio.frequency_mhz
        yield msg
        # Do not expose private PSKs on an unauthenticated transport.
        names = [self.config.meshtastic.primary_channel_name,
                 *self.config.meshtastic.channel_keys]
        for index, name in enumerate(names[:8]):
            msg = mesh_pb2.FromRadio()
            msg.channel.index = index
            msg.channel.settings.name = name
            enum_set(msg.channel, "role", "PRIMARY" if index == 0 else "SECONDARY")
            yield msg
        msg = mesh_pb2.FromRadio()
        msg.config_complete_id = request.want_config_id
        yield msg

    def packet_response(self, packet):
        """Forward decoded traffic for this node or a known broadcast channel."""
        if packet.protocol != Protocol.MESHTASTIC or not packet.decrypted:
            return None
        payload = packet.decoded_payload or {}
        port = getattr(ports, "PORTNUM_" + packet.packet_type.name, None)
        if port is None or packet.raw_app_payload is None:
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
        msg = mesh_pb2.FromRadio()
        out = msg.packet
        setattr(out, "from", int(packet.source_id.lstrip("!"), 16))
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
        out.decoded.payload = packet.raw_app_payload
        out.decoded.request_id = int(payload.get("request_id", 0))
        return msg
