import ctypes
from unittest.mock import MagicMock, patch

import pytest

from src.hal.sx1302_preamble import configure_multi_sf_preamble
from src.hal.sx1302_wrapper import SX1302Wrapper
from src.hal.concentrator_config import ChannelConfig, ConcentratorChannelPlan


@pytest.mark.parametrize("symbols", [8, 10, 16, 18])
def test_register_roundtrip(symbols):
    lib = MagicMock()
    regs = {}
    def write(reg, value):
        regs[reg] = value
        return 0
    def read(reg, ptr):
        ctypes.cast(ptr, ctypes.POINTER(ctypes.c_int32))[0] = regs[reg]
        return 0
    lib.lgw_reg_w.side_effect = write
    lib.lgw_reg_r.side_effect = read
    configure_multi_sf_preamble(lib, symbols)
    assert regs == {553: symbols, 554: 0}


def test_readback_failure():
    lib = MagicMock()
    lib.lgw_reg_w.return_value = 0
    lib.lgw_reg_r.return_value = 0
    with pytest.raises(RuntimeError):
        configure_multi_sf_preamble(lib, 16)


@pytest.mark.parametrize("value,enabled,expected", [(None, True, None), ("16", True, 16), ("16", False, None)])
def test_start_opt_in(monkeypatch, value, enabled, expected):
    if value is None:
        monkeypatch.delenv("MESHPOINT_MULTISF_PREAMBLE", raising=False)
    else:
        monkeypatch.setenv("MESHPOINT_MULTISF_PREAMBLE", value)
    monkeypatch.delenv("MESHPOINT_MULTISF_MASK", raising=False)
    w = SX1302Wrapper()
    w._lib = MagicMock()
    w._lib.lgw_start.return_value = 0
    plan = ConcentratorChannelPlan(multi_sf_channels=[ChannelConfig(868300000, enabled=enabled)])
    with patch.object(w, "_configure_board"), patch.object(w, "_configure_rf_chains"), patch.object(w, "_configure_if_channels"), patch.object(w, "_configure_sx1261_for_spectral_scan"):
        w.configure(plan)
    with patch("src.hal.sx1302_wrapper.configure_multi_sf_preamble") as fn:
        w.start()
        if expected is None:
            fn.assert_not_called()
        else:
            fn.assert_called_once_with(w._lib, expected)
        w.stop()
