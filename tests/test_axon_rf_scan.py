import unittest
from types import SimpleNamespace
from unittest.mock import Mock

from src.cli.axon_rf_scan import scan_plan, scan_window, parse_args


class TestRFScan(unittest.TestCase):
    def test_plan_uses_only_if8(self):
        plan = scan_plan(868.125, "LONG_FAST")
        self.assertEqual(plan.radio_0_freq_hz, 868125000)
        self.assertEqual(plan.single_sf_channel.frequency_hz, 868125000)
        self.assertEqual(plan.single_sf_channel.spreading_factor, 11)
        self.assertFalse(any(ch.enabled for ch in plan.multi_sf_channels))
        for frequency in (900.0, float("nan")):
            with self.assertRaises(ValueError):
                scan_plan(frequency, "LONG_FAST")

    def test_scan_counts_and_stops(self):
        wrapper = Mock()
        wrapper.channel_snapshot.return_value = {"service_syncword": 0x2b}
        wrapper.crc_bad_count = 2
        wrapper.no_crc_count = 0
        wrapper.receive.return_value = [
            SimpleNamespace(if_chain=8, crc_ok=True, rssi=-60),
            SimpleNamespace(if_chain=8, crc_ok=False, rssi=-10),
            SimpleNamespace(if_chain=3, crc_ok=True, rssi=-10),
        ]
        now = [0]
        def sleep(dt):
            now[0] += dt
        reset = Mock()
        result = scan_window(wrapper, 868.125, "LONG_FAST", 0.1, reset,
                             clock=lambda: now[0], sleep=sleep)
        self.assertEqual(result["packets"], 2)
        self.assertEqual(result["strongest_rssi"], -60)
        self.assertIsNotNone(result["last_rx"])
        reset.assert_called_once()
        wrapper.stop.assert_called_once()
        wrapper.send.assert_not_called()

    def test_scan_failure_stops(self):
        wrapper = Mock()
        wrapper.channel_snapshot.return_value = {"service_syncword": None}
        with self.assertRaises(RuntimeError):
            scan_window(wrapper, 868.125, "LONG_FAST", 10, Mock())
        wrapper.stop.assert_called_once()

    def test_invalid_duration_rejected_before_scan(self):
        with self.assertRaises(SystemExit):
            parse_args(["--seconds", "0"])
