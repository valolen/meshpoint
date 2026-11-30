from scripts.rf_test import options, make_packet, main
import pytest


def test_control_packet():
    a = options([])
    p = make_packet(a)
    assert (a.channel, p.freq_hz, p.datarate, p.bandwidth, a.sync) == (8, 869525000, 11, 5, 0x2B)
    assert p.preamble == 16 and p.coderate == 1 and not p.no_crc
    assert bytes(p.payload[:p.size]) == b"\xe0AXON-RF-TEST001"


def test_multisf_packet():
    a = options(["--if", "4", "--id", "7", "--sf", "11"])
    p = make_packet(a)
    assert (p.freq_hz, p.datarate, p.bandwidth, a.sync) == (868300000, 11, 4, 0x34)
    assert bytes(p.payload[:p.size]).endswith(b"007")


def test_dry_run():
    assert main([]) == 0


def test_reject_cross_band():
    with pytest.raises(SystemExit):
        options(["--if", "6"])
    with pytest.raises(SystemExit):
        options(["--if", "0", "--bw", "250"])
