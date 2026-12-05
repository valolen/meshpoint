from src.client_api.session import ClientSession
from src.config import AppConfig
from meshtastic.protobuf import config_pb2


def test_client_api_lora_config():
    cfg = AppConfig()
    cfg.radio.region = "EU_868"
    cfg.radio.frequency_mhz = 869.525
    cfg.radio.spreading_factor = 11
    cfg.radio.bandwidth_khz = 250
    cfg.radio.coding_rate = "4/5"
    cfg.radio.tx_power_dbm = 22
    cfg.transmit.tx_power_dbm = 27
    cfg.transmit.enabled = True
    cfg.transmit.hop_limit = 4
    session = ClientSession(cfg, None, None, None)
    lora = session.lora_config_response().config.lora
    assert lora.tx_power == 27
    assert lora.tx_enabled
    assert lora.hop_limit == 4
    assert lora.region == config_pb2.Config.LoRaConfig.EU_868
    assert lora.modem_preset == config_pb2.Config.LoRaConfig.LONG_FAST
    assert not lora.use_preset
    assert abs(lora.override_frequency - 869.525) < 0.001
    assert (lora.spread_factor, lora.bandwidth, lora.coding_rate) == (11, 250, 5)
    cfg.transmit.enabled = False
    assert not session.lora_config_response().config.lora.tx_enabled
    assert not session.lora_config_response().config.lora.config_ok_to_mqtt
    cfg.transmit.config_ok_to_mqtt = True
    assert session.lora_config_response().config.lora.config_ok_to_mqtt
    assert not session.lora_config_response().config.lora.ignore_mqtt
    cfg.transmit.ignore_mqtt = True
    assert session.lora_config_response().config.lora.ignore_mqtt


def test_client_api_channel_config():
    import base64
    cfg = AppConfig()
    cfg.meshtastic.primary_channel_name = "LongFast"
    cfg.meshtastic.default_key_b64 = "AQ=="
    cfg.meshtastic.channel_keys = {"Private": base64.b64encode(bytes(range(32))).decode()}
    cfg.mqtt.channel_settings = {
        "LongFast": {"uplink_enabled": True, "downlink_enabled": False, "position_precision": 32},
        "Private": {"uplink_enabled": True, "downlink_enabled": True, "position_precision": 32},
    }
    session = ClientSession(cfg, None, None, None)
    channels = [m.channel for m in session.channel_config_responses()]
    assert len(channels) == 2
    assert channels[0].settings.uplink_enabled
    assert not channels[0].settings.downlink_enabled
    assert channels[0].settings.module_settings.position_precision == 15
    assert channels[0].settings.psk == b"\x01"
    assert channels[1].settings.uplink_enabled
    assert channels[1].settings.downlink_enabled
    assert channels[1].settings.module_settings.position_precision == 32
    assert not channels[1].settings.psk


def test_client_api_additional_config():
    from types import SimpleNamespace
    cfg = AppConfig()
    cfg.transmit.position.interval_minutes = 15
    cfg.transmit.position.coordinate_source = "static"
    cfg.mqtt.enabled = True
    cfg.mqtt.broker = "example.invalid"
    cfg.mqtt.port = 8883
    cfg.mqtt.username = "test-user"
    cfg.mqtt.password = "never-export"
    cfg.mqtt.tls_enabled = True
    cfg.mqtt.publish_json = True
    cfg.mqtt.topic_root = "msh"
    cfg.mqtt.region = "EU_868/LT"
    session = ClientSession(cfg, None, SimpleNamespace(
        location_source=SimpleNamespace(source_name="static")), None)
    pos = session.position_config_response().config.position
    assert pos.fixed_position
    assert pos.position_broadcast_secs == 900
    assert not session.bluetooth_config_response().config.bluetooth.enabled
    mqtt = session.mqtt_config_response().moduleConfig.mqtt
    assert mqtt.enabled and mqtt.tls_enabled and mqtt.json_enabled
    assert mqtt.address == "example.invalid:8883"
    assert mqtt.username == "test-user"
    assert mqtt.root == "msh/EU_868/LT"
    assert not mqtt.password
    assert not mqtt.proxy_to_client_enabled
