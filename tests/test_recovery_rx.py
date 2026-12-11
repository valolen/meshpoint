import base64
import logging

from src.config import AppConfig, RecoveryConfig
from src.identity.keypair import MeshpointKeypair
from src.models.packet import RawCapture, Protocol
from src.models.signal import SignalMetrics
from src.recovery_protocol import RecoveryCodec, Command
from src.recovery_settings import RecoverySettings
from src.recovery_rx import inspect_recovery


def test_recovery_isolation_and_authentication(caplog):
    a, b = MeshpointKeypair.generate(), MeshpointKeypair.generate()
    def settings(n, k):
        return RecoverySettings(lora_enabled=True, administrators=[
            {"node_id": f"!{n:08x}", "public_key": base64.b64encode(k.public_key).decode()}
        ])
    config = AppConfig()
    config.recovery = RecoveryConfig(**settings(1, a).model_dump())
    frame = RecoveryCodec(1, a, settings(2, b)).request(2, Command.PING)
    raw = RawCapture(frame, SignalMetrics(868.3, 7, 125, coding_rate="4/5"),
                     "concentrator", protocol_hint=Protocol.LORAWAN, if_chain=4)
    with caplog.at_level(logging.DEBUG):
        assert inspect_recovery(raw, config, 2, b)
        assert "authenticated PING observed" in caplog.text
        caplog.clear()
        raw.if_chain = 3
        assert inspect_recovery(raw, config, 2, b)
        assert not caplog.text
        raw.if_chain = 4
        config.recovery.lora_enabled = False
        assert inspect_recovery(raw, config, 2, b)
        assert not caplog.text
        raw.protocol_hint = Protocol.MESHTASTIC
        assert not inspect_recovery(raw, config, 2, b)
        raw.protocol_hint = Protocol.LORAWAN
        raw.payload = b"ordinary"
        assert not inspect_recovery(raw, config, 2, b)
