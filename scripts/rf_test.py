"""Offline Bobcat 29X RF diagnostic. One packet per invocation; no automatic TX."""
import argparse
import fcntl
import logging
import os
from pathlib import Path
import subprocess
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

FREQUENCIES = (869462500, 869587500, 867900000, 868100000,
               868300000, 868500000, 868700000, 869000000, 869525000)


def options(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--if", dest="channel", type=int, choices=range(9), default=8)
    parser.add_argument("--sf", type=int, choices=range(5, 13))
    parser.add_argument("--bw", type=int, choices=(125, 250, 500))
    parser.add_argument("--sync", type=lambda s: int(s, 0), choices=(0x2B, 0x34))
    parser.add_argument("--preamble", type=int, choices=range(6, 33), default=16)
    parser.add_argument("--cr", type=int, choices=range(1, 5), default=1)
    parser.add_argument("--gain", choices=("low", "reference"), default="low",
                        help="low: PA0/index0 uncalibrated; reference: PA0/index15 nominal 12 dBm")
    parser.add_argument("--center", choices=("normal", "target"), default="normal")
    parser.add_argument("--id", type=int, choices=range(1, 1000), default=1,
                        metavar="1..999")
    parser.add_argument("--send", action="store_true", help="explicitly authorize one RF packet")
    args = parser.parse_args(argv)
    args.sf = args.sf if args.sf is not None else (11 if args.channel == 8 else 12)
    args.bw = args.bw if args.bw is not None else (250 if args.channel == 8 else 125)
    args.sync = args.sync if args.sync is not None else (0x2B if args.channel == 8 else 0x34)
    # Restrict occupied bandwidth to the relevant EU sub-band.
    freq = FREQUENCIES[args.channel]
    band = (869400000, 869650000) if args.channel in (0, 1, 8) else (
        (865000000, 868000000) if args.channel == 2 else
        (868000000, 868600000) if args.channel in (3, 4, 5) else
        (868700000, 869200000))
    if freq - args.bw * 500 < band[0] or freq + args.bw * 500 > band[1]:
        parser.error("occupied bandwidth crosses sub-band boundary; IF6 at 868.7 MHz is RX-only in this tool")
    return args


def make_packet(args):
    from src.hal.sx1302_types import LgwPktTxS
    from src.hal.sx1302_wrapper import BW_KHZ_TO_HAL, MOD_LORA, TX_MODE_IMMEDIATE
    p = LgwPktTxS()
    p.freq_hz = FREQUENCIES[args.channel]
    p.tx_mode = TX_MODE_IMMEDIATE
    p.rf_chain = 0
    p.rf_power = 0 if args.gain == "low" else 12
    p.modulation = MOD_LORA
    p.bandwidth = BW_KHZ_TO_HAL[args.bw]
    p.datarate = args.sf
    p.coderate = args.cr
    p.preamble = args.preamble
    p.no_crc = False
    p.no_header = False
    p.invert_pol = False
    # Reserved LoRaWAN MType, not a valid LoRaWAN data frame; unique test tag.
    payload = b"\xe0AXON-RF-TEST" + ("%03d" % args.id).encode("ascii")
    p.size = len(payload)
    p.payload[:p.size] = payload
    return p


def check_inactive():
    state = subprocess.run(
        ["systemctl", "show", "meshpoint.service", "-p", "ActiveState", "--value"],
        check=True, capture_output=True, text=True).stdout.strip()
    if state != "inactive":
        raise RuntimeError("meshpoint.service must be stopped (state: %s)" % state)


def gpio(pin, field, value):
    Path("/sys/class/gpio/gpio%d/%s" % (pin, field)).write_text(str(value))


def reset():
    for pin in (147, 149):
        if not Path("/sys/class/gpio/gpio%d" % pin).exists():
            Path("/sys/class/gpio/export").write_text(str(pin))
    time.sleep(0.2)
    for pin in (147, 149):
        gpio(pin, "direction", "out")
    gpio(147, "value", 1)
    gpio(149, "value", 0)
    time.sleep(0.3)
    gpio(149, "value", 1)
    time.sleep(0.3)
    gpio(149, "value", 0)
    time.sleep(1.5)


def transmit(args, packet):
    from src.hal.sx1302_wrapper import SX1302Wrapper
    from src.hal.concentrator_config import ConcentratorChannelPlan
    check_inactive()
    os.environ.update(MESHPOINT_MULTICHANNEL_RX="1", MESHPOINT_MULTISF_MASK="0xFE",
                      MESHPOINT_RF0_OFFSET_HZ="-75000")
    plan = ConcentratorChannelPlan.from_radio_config("EU_868", 869.525, 11, 250)
    if args.center == "target":
        # Shift RF0 while retaining a valid single-SF IF at the target.
        plan.radio_0_freq_hz = packet.freq_hz
        plan.multi_sf_channels = [ch for ch in plan.multi_sf_channels if ch.rf_chain == 1]
        plan.single_sf_channel.frequency_hz = packet.freq_hz
    w = SX1302Wrapper(spi_path="/dev/spidev5.0")
    w.load()
    if not w.multi_sf_public:
        raise RuntimeError("AXON dual-sync HAL required")
    try:
        reset()
        w.configure(plan)
        w.configure_tx_gain(0, [{"rf_power": packet.rf_power, "pa_gain": 0,
                                 "pwr_idx": 0 if args.gain == "low" else 15}])
        w.start()
        if w._lib.sx1302_lora_syncword(False, args.sync) != 0:
            raise RuntimeError("sync configuration failed")
        print("HAL airtime ms:", w.get_time_on_air(packet), flush=True)
        if w.send(packet) != 0:
            raise RuntimeError("HAL TX failed")
        print("TX completed; receiver evidence required", flush=True)
    finally:
        w.stop()
        gpio(149, "value", 1)


def main(argv=None):
    args = options(argv)
    packet = make_packet(args)
    print("IF%d %d Hz SF%d BW%d sync=0x%02X CR4/%d preamble=%d gain=%s id=%03d payload=%s" %
          (args.channel, packet.freq_hz, args.sf, args.bw, args.sync, args.cr + 4,
           args.preamble, args.gain, args.id, bytes(packet.payload[:packet.size]).hex()),
          flush=True)
    if not args.send:
        print("Dry run: no hardware access; add --send for one packet.")
        return 0
    if os.geteuid() != 0:
        raise RuntimeError("run as root")
    logging.basicConfig(level=logging.INFO)
    with open("/run/lock/axon-rf-test.lock", "w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        transmit(args, packet)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
