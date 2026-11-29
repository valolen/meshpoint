"""Shared read-only Meshtastic client configuration session."""
import base64

from meshtastic.protobuf import mesh_pb2


def enum_set(message, field, name):
    descriptor = message.DESCRIPTOR.fields_by_name.get(field)
    if descriptor and descriptor.enum_type:
        value = descriptor.enum_type.values_by_name.get(str(name))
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
    def __init__(self, config, identity, pipeline, tx_service):
        self.config = config
        self.identity = identity
        self.pipeline = pipeline
        self.tx_service = tx_service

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
        for node in await self.pipeline.node_repo.get_all(limit=5000):
            if node.protocol != "meshtastic":
                continue
            try:
                num = int(node.node_id.lstrip("!"), 16)
                if not 0 < num < 0xffffffff or num == number:
                    continue
                msg = node_info(num, node.long_name, node.short_name,
                                node.latitude, node.longitude, node.altitude)
                msg.node_info.last_heard = int(node.last_heard.timestamp())
                enum_set(msg.node_info.user, "hw_model", node.hardware_model)
                enum_set(msg.node_info.user, "role", node.role)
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
        msg = mesh_pb2.FromRadio()
        msg.channel.index = 0
        msg.channel.settings.name = self.config.meshtastic.primary_channel_name
        enum_set(msg.channel, "role", "PRIMARY")
        yield msg
        msg = mesh_pb2.FromRadio()
        msg.config_complete_id = request.want_config_id
        yield msg
