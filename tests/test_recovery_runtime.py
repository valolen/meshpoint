from src.recovery_runtime import build_packet

def test_recovery_packet_fixed_parameters():
    pkt = build_packet(b"AXR1"+bytes(46))
    assert (pkt.freq_hz, pkt.rf_chain, pkt.rf_power) == (868300000, 0, 12)
    assert (pkt.datarate, pkt.bandwidth, pkt.coderate, pkt.preamble) == (7, 4, 1, 16)
    assert not pkt.no_crc and not pkt.no_header and not pkt.invert_pol
    assert bytes(pkt.payload[:pkt.size]) == b"AXR1"+bytes(46)
