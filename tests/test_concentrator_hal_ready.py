"""Both SX1302 startup paths must emit the switch worker's success marker."""
import unittest
from unittest import mock

from src.capture.concentrator_source import ConcentratorCaptureSource
from src.api.server import _inject_tx_gain_into_source


class TestConcentratorHalReady(unittest.IsolatedAsyncioTestCase):
    async def test_success_marker_in_both_paths_and_modes(self):
        for tx_gain in (False, True):
            for dual in (False, True):
                with self.subTest(tx_gain=tx_gain, dual=dual):
                    source = ConcentratorCaptureSource()
                    source._wrapper = mock.Mock()
                    source._wrapper.multi_sf_public = dual
                    if tx_gain:
                        with mock.patch("src.api.server._find_concentrator_source", return_value=source):
                            _inject_tx_gain_into_source(mock.Mock())
                    with self.assertLogs("src.capture.concentrator_source", level="INFO") as logs:
                        await source.start()
                    self.assertTrue(source.is_running)
                    self.assertTrue(any("AXON HAL ready: " + ("dual" if dual else "single") in line for line in logs.output))
                    source._wrapper.set_syncword.assert_called_once_with(0x2B)

    async def test_failed_start_emits_no_ready_marker(self):
        for tx_gain in (False, True):
            with self.subTest(tx_gain=tx_gain):
                source = ConcentratorCaptureSource()
                source._wrapper = mock.Mock()
                source._wrapper.start.side_effect = RuntimeError("start failed")
                if tx_gain:
                    with mock.patch("src.api.server._find_concentrator_source", return_value=source):
                        _inject_tx_gain_into_source(mock.Mock())
                with mock.patch("src.capture.concentrator_source.logger") as logger:
                    with self.assertRaises(RuntimeError):
                        await source.start()
                self.assertFalse(source.is_running)
                self.assertFalse(any("AXON HAL ready" in str(call) for call in logger.info.call_args_list))
