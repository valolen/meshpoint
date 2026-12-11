"""Receive-only Recovery ingress. No response, command execution or TX."""
from dataclasses import asdict
import logging

from src.models.packet import Protocol, RawCapture
from src.recovery_protocol import MAGIC, Command, RecoveryCodec, RecoveryRejected, decode_command
from src.recovery_settings import RecoverySettings

logger = logging.getLogger(__name__)


def is_recovery_candidate(raw: RawCapture) -> bool:
    # AXR1 begins with an invalid LoRaWAN major version; reserve this magic
    # only in native public-sync captures, never ordinary Meshtastic payloads.
    return (raw.capture_source == "concentrator"
            and raw.protocol_hint == Protocol.LORAWAN
            and raw.payload.startswith(MAGIC))


def inspect_recovery(raw: RawCapture, config, node_id, keypair) -> bool:
    """Consume reserved frames even when disabled or invalid; never relay/store.

    A successful return is only ingress classification. Authentication is
    diagnostic at this stage; no replay admission or command is performed.
    """
    if not is_recovery_candidate(raw):
        return False
    if not config.recovery.lora_enabled or keypair is None or node_id is None:
        return True
    sig = raw.signal
    if (raw.if_chain != 4 or abs(sig.frequency_mhz - 868.3) > 0.000001
            or sig.bandwidth_khz != 125 or sig.spreading_factor != 7
            or sig.coding_rate != "4/5"):
        return True
    try:
        settings = RecoverySettings.model_validate(asdict(config.recovery))
        codec = RecoveryCodec(node_id, keypair, settings)
        packet = codec.open(raw.payload)
        if decode_command(packet) == Command.PING:
            logger.debug("Recovery IF4 authenticated PING observed (diagnostic only)")
    except (ValueError, TypeError):
        # Untrusted frames are silent; no response or ordinary protocol path.
        pass
    return True
