import json
from src.decode.lorawan import summarize_devices


def test_identifiers_are_separate_and_retained_frames_aggregated():
    def row(t, h, typ, freq, snr):
        return dict(timestamp=t, header_json=json.dumps(h), frame_type=typ,
                    frequency_mhz=freq, rssi=-110, snr=snr)
    rows = [
        row("2026-11-29T01:00:00+00:00", {"dev_eui":"0011223344556677"}, "join_request", 868.1, -8),
        row("2026-11-29T01:00:01+00:00", {}, "join_accept", 868.1, -9),
        row("2026-11-29T01:00:02+00:00", {"dev_addr":"78000219","fport":192}, "confirmed_up", 868.3, -7),
        row("2026-11-29T01:00:03+00:00", {"dev_addr":"78000219"}, "unconfirmed_down", 868.5, -12),
    ]
    addr, eui = summarize_devices(rows)
    assert addr["kind"] == "DevAddr" and addr["count"] == 2
    assert addr["uplink"] == addr["downlink"] == 1
    assert addr["ports"] == [192] and addr["frequencies"] == [868.3, 868.5]
    assert addr["snr"] == -12 and addr["first_heard"] == rows[2]["timestamp"]
    assert eui["kind"] == "DevEUI" and eui["join"] == 1
    assert summarize_devices([]) == []


def test_network_prefix_matches():
    from src.decode.lorawan_networks import lookup_network
    for addr in ("78000000", "78000219", "79ffffff"):
        assert lookup_network(addr) == {"network":"Helium Foundation","net_id":"00003C"}
    for addr in ("77ffffff", "7a000000", "invalid!", "0080e115067d4a15"):
        assert lookup_network(addr)["network"] != "Helium Foundation"
    assert lookup_network("e0041234")["net_id"] == "600002"
