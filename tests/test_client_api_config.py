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
