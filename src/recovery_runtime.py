"""Opt-in native Recovery PING transport, independent of MQTT/mesh relays."""
import asyncio
from dataclasses import asdict
import logging
import os
from pathlib import Path
import time

from src.hal.sx1302_access import send_immediate
from src.hal.sx1302_types import LgwPktTxS
from src.recovery_duty import RecoveryDutyLedger, RecoveryDutyRejected
from src.recovery_ping import accept_request, accept_pong
from src.recovery_protocol import Command, Kind, RecoveryCodec, RecoveryRejected, HEADER
from src.recovery_replay import RecoveryReplayLedger
from src.recovery_rx import is_recovery_candidate
from src.recovery_settings import RecoverySettings
from src.recovery_status import collect_status
from src.recovery_commands import accept_status_request, accept_status_response
from src.recovery_protocol import decode_command

logger = logging.getLogger(__name__)


def build_packet(frame):
    if not 1 <= len(frame) <= 177:
        raise ValueError("Invalid Recovery frame length")
    pkt = LgwPktTxS()
    pkt.freq_hz = 868300000
    pkt.rf_chain = 0  # RF0 is the configured TX radio, not the RX IF4 radio.
    pkt.rf_power = 12  # Lowest existing RAK2287 LUT entry.
    pkt.modulation = 0x10
    pkt.bandwidth = 0x04
    pkt.datarate = 7
    pkt.coderate = 1
    pkt.preamble = 16
    pkt.size = len(frame)
    for i, b in enumerate(frame):
        pkt.payload[i] = b
    return pkt


class RecoveryRuntime:
    def __init__(self, config, identity, tx, mqtt_provider=lambda: None, upstream_provider=lambda: None):
        self.config = config
        self._process_started = time.monotonic()
        self._mqtt_provider = mqtt_provider
        self._upstream_provider = upstream_provider
        self.node_id, self.keypair = identity
        self.tx = tx
        self.wrapper = getattr(tx, "_wrapper", None)
        self._pending = None
        self._replay = None
        self._duty = None
        self._jobs = set()

    def readiness(self):
        if not self.config.recovery.lora_enabled:
            return "LoRa Recovery disabled"
        if os.getenv("MESHPOINT_RECOVERY_ERP_CONFIRMED") != "1":
            return "Recovery antenna/ERP confirmation required"
        if not self.node_id or not self.keypair or not self.wrapper or not self.tx:
            return "Native radio or identity unavailable"
        if not self.config.transmit.enabled or self.config.radio.region != "EU_868":
            return "Native EU_868 TX required"
        # Ordinary TX must use a separate subband. No other transmitter may
        # use 868.0-868.6 MHz outside the recovery ledger on this equipment.
        if self.config.radio.frequency_mhz != 869.525:
            return "Separate 869.525 MHz mesh channel required"
        if self.tx.source_node_id != self.node_id:
            return "Local identity mismatch"
        if not self.wrapper.recovery_tx_sync_available:
            return "Recovery TX HAL unavailable"
        snap = self.wrapper.channel_snapshot()
        channels = snap.get("channels", [])
        if (not snap.get("started") or not snap.get("dual_sync")
                or not any(ch.get("if_chain") == 4 and ch.get("enabled")
                           and ch.get("frequency_hz") == 868300000
                           and ch.get("bandwidth_khz") == 125 for ch in channels)):
            return "Public-sync IF4 unavailable"
        if snap.get("multisf_preamble") != 16:
            return "Recovery requires Multi-SF RX preamble 16"
        mask = snap.get("multisf_mask")
        if mask is not None and not mask & 0x04:
            return "SF7 correlator disabled"
        if not self.config.recovery.administrators:
            return "No trusted peers configured"
        return None

    def _codec(self):
        return RecoveryCodec(self.node_id, self.keypair,
                             RecoverySettings.model_validate(asdict(self.config.recovery)))

    def _ledgers(self):
        if self._replay is None:
            base = Path(self.config.storage.database_path).resolve().parent
            self._replay = RecoveryReplayLedger(base / "recovery-replay.sqlite")
            self._duty = RecoveryDutyLedger(base / "recovery-duty.sqlite")
        return self._replay, self._duty

    async def _send(self, frame):
        async def work():
            async with self.tx._native_tx_lock:
                reason = self.readiness()
                if reason:
                    raise RecoveryRejected(reason)
                pkt = build_packet(frame)
                _, duty = self._ledgers()
                def send():
                    airtime = self.wrapper.get_time_on_air(pkt)
                    # Reserve before HAL submission; allow margin for rounding.
                    if airtime <= 0:
                        raise RecoveryRejected("Invalid HAL airtime")
                    duty.reserve(int(airtime) + 10)
                    return send_immediate(self.wrapper, pkt, public_sync=True)
                code = await asyncio.to_thread(send)
                if code != 0:
                    raise RecoveryRejected("Recovery HAL TX failed")
        task = asyncio.create_task(work())
        self._jobs.add(task)
        task.add_done_callback(self._jobs.discard)
        return await asyncio.shield(task)

    async def ping(self, destination):
        return await self.command(destination, Command.PING)

    async def command(self, destination, command):
        if command not in (Command.PING, Command.STATUS):
            raise RecoveryRejected("Unsupported command")
        reason = self.readiness()
        if reason:
            raise RecoveryRejected(reason)
        if self._pending is not None:
            raise RecoveryRejected("Recovery command already pending")
        codec = self._codec()
        frame = codec.request(destination, command)
        future = asyncio.get_running_loop().create_future()
        self._pending = (frame, future, command)
        start = time.monotonic()
        try:
            await self._send(frame)
            try:
                result = await asyncio.wait_for(future, timeout=15)
            except asyncio.TimeoutError:
                raise RecoveryRejected("No authenticated " + ("PONG" if command == Command.PING else "STATUS") + " received")
            return {"response": "PONG" if command == Command.PING else "STATUS", "status": result if command == Command.STATUS else None, "transport": "lora", "elapsed_ms": round((time.monotonic()-start)*1000)}
        finally:
            self._pending = None

    async def receive(self, raw):
        if not is_recovery_candidate(raw):
            return False
        if self.readiness():
            return True
        sig = raw.signal
        if (raw.if_chain != 4 or abs(sig.frequency_mhz-868.3)>0.000001
                or sig.bandwidth_khz != 125 or sig.spreading_factor != 7
                or sig.coding_rate != "4/5"):
            return True
        try:
            codec = self._codec()
            packet = codec.open(raw.payload)
            replay, _ = self._ledgers()
            if packet.kind == Kind.RESPONSE:
                if self._pending:
                    request, future, command = self._pending
                    if not future.done():
                        if command == Command.PING:
                            accept_pong(codec, replay, request, raw.payload)
                            future.set_result(True)
                        else:
                            result = accept_status_response(codec, replay, request, raw.payload)
                            result.update(response_rssi=sig.rssi, response_snr=sig.snr)
                            future.set_result(result)
            elif packet.kind == Kind.REQUEST:
                # A bounded responder; never queue unlimited authenticated requests.
                if len(self._jobs) >= 2:
                    return True
                command = decode_command(packet)
                if command == Command.PING:
                    response = accept_request(codec, replay, raw.payload)
                elif command == Command.STATUS:
                    def provider():
                        mqtt = self._mqtt_provider()
                        upstream = self._upstream_provider()
                        try:
                            remaining = self._duty.remaining_ms()
                        except (RuntimeError, OSError):
                            remaining = None
                        return collect_status(self.config.storage.database_path, self._process_started,
                                              self.wrapper.channel_snapshot().get("started"),
                                              mqtt.connected if mqtt is not None else None,
                                              upstream_connected=upstream.is_connected if upstream is not None else None,
                                              duty_remaining=remaining, rssi=sig.rssi, snr=sig.snr, extended=True, counts=True)
                    response = await asyncio.to_thread(accept_status_request, codec, replay, raw.payload, provider)
                else:
                    return True
                await self._send(response)
                logger.info("Recovery IF4 %s response transmitted", command.name)
        except (ValueError, RuntimeError, OSError):
            pass
        except Exception:
            logger.exception("Recovery ingress failed")
        return True
