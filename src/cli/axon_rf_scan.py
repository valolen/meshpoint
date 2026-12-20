"""Opt-in, receive-only Bobcat IF8 scan; invoked by scripts/axon_rf_scan.sh."""
from __future__ import annotations

import argparse
import json
import math
import subprocess
import time
from datetime import datetime, timezone
from itertools import product

from src.hal.concentrator_config import ChannelConfig, ConcentratorChannelPlan
from src.hal.sx1302_wrapper import SX1302Wrapper
from src.radio.presets import MODEM_PRESETS

DEFAULT_FREQUENCIES = (868.125, 868.375, 869.4625, 869.525, 869.5875)
DEFAULT_PRESETS = ("LONG_FAST", "LONG_MODERATE", "LONG_SLOW", "MEDIUM_FAST")


def scan_plan(frequency_mhz, preset_name):
    """Exclusive IF8; do not alter the saved configuration or HAL variant."""
    preset = MODEM_PRESETS[preset_name]
    if preset.bandwidth_khz not in (125, 250, 500):
        raise ValueError("Preset not supported by SX1302 service modem")
    if not math.isfinite(frequency_mhz) or not 863 <= frequency_mhz <= 870:
        raise ValueError("Scan frequency must be in the 863–870 MHz RX range")
    hz = round(frequency_mhz * 1_000_000)
    return ConcentratorChannelPlan(
        radio_0_freq_hz=hz, radio_1_freq_hz=hz,
        multi_sf_channels=[ChannelConfig(hz, enabled=False, rf_chain=0) for _ in range(8)],
        single_sf_channel=ChannelConfig(hz, int(preset.bandwidth_khz), preset.spreading_factor),
    )


def scan_window(wrapper, frequency_mhz, preset_name, seconds, reset,
                clock=time.monotonic, sleep=time.sleep):
    """Count CRC-valid IF8 packets; do not decode or store payloads."""
    plan = scan_plan(frequency_mhz, preset_name)
    reset()
    try:
        wrapper.configure(plan)
        wrapper.start()
        wrapper.set_syncword(0x2B)
        if wrapper.channel_snapshot().get("service_syncword") != 0x2B:
            raise RuntimeError("Failed to configure Meshtastic service sync word")
        before_bad, before_no = wrapper.crc_bad_count, wrapper.no_crc_count
        observed_from = datetime.now(timezone.utc).isoformat()
        end = clock() + seconds
        packets = 0
        strongest = None
        last_rx = None
        while clock() < end:
            for packet in wrapper.receive():
                if packet.if_chain != 8 or not packet.crc_ok:
                    continue
                packets += 1
                strongest = packet.rssi if strongest is None else max(strongest, packet.rssi)
                last_rx = datetime.now(timezone.utc).isoformat()
            sleep(min(0.05, max(0, end - clock())))
        return dict(frequency_mhz=frequency_mhz, preset=preset_name,
                    observed_from=observed_from, observed_to=datetime.now(timezone.utc).isoformat(),
                    seconds=seconds, packets=packets, last_rx=last_rx,
                    strongest_rssi=strongest, crc_bad=wrapper.crc_bad_count - before_bad,
                    no_crc=wrapper.no_crc_count - before_no)
    finally:
        wrapper.stop()


def parse_args(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--frequencies", nargs="+", type=float, default=DEFAULT_FREQUENCIES)
    parser.add_argument("--presets", nargs="+", choices=[
        name for name, p in MODEM_PRESETS.items() if p.bandwidth_khz in (125, 250, 500)
    ], default=DEFAULT_PRESETS)
    parser.add_argument("--seconds", type=int, default=60)
    args = parser.parse_args(argv)
    if not 10 <= args.seconds <= 900:
        parser.error("--seconds must be between 10 and 900")
    if len(args.frequencies) * len(args.presets) > 100:
        parser.error("at most 100 scan windows")
    for frequency, preset in product(args.frequencies, args.presets):
        try:
            scan_plan(frequency, preset)
        except ValueError as exc:
            parser.error(str(exc))
    return args


def main():
    import os
    from pathlib import Path
    args = parse_args()
    # The service runner holds the shared HAL lock and stops Meshpoint.
    if os.environ.get("AXON_RF_SCAN_EXCLUSIVE") != "1":
        raise SystemExit("Use scripts/axon_rf_scan.sh start to own the HAL exclusively")
    from src.config import load_config
    from src.storage.rf_history import write_observations
    config = load_config()
    wrapper = SX1302Wrapper(spi_path=config.capture.concentrator_spi_device,
                            lib_path="/usr/local/lib/libloragw.so", rx_only=True)

    def reset():
        subprocess.run(["/bin/bash", "scripts/reset_concentrator.sh"], check=True)

    # JSONL history contains only RF counts and signal strength, never keys or payloads.
    path = Path("data/axon-rf-scan.jsonl")
    with path.open("a", encoding="utf-8") as output:
        for frequency, preset in product(args.frequencies, args.presets):
            print(f"Scanning {frequency:.4f} MHz {preset} for {args.seconds}s", flush=True)
            result = scan_window(wrapper, frequency, preset, args.seconds, reset)
            result["timestamp"] = datetime.now(timezone.utc).isoformat()
            line = json.dumps(result)
            print(line, flush=True)
            output.write(line + "\n")
            output.flush()
            profile = MODEM_PRESETS[preset]
            write_observations([dict(result, mode="scan", if_chain=8,
                                     frequency_hz=round(frequency * 1_000_000),
                                     bandwidth_khz=int(profile.bandwidth_khz),
                                     spreading_factor=profile.spreading_factor, sync_word=0x2B)])


if __name__ == "__main__":
    main()
