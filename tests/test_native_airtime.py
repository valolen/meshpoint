"""AXON duty accounting, adapted from KMX415 #244 (c8787bd)."""
import asyncio
import math
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from src.hal.sx1302_types import LgwPktTxS
from src.hal.sx1302_wrapper import BW_KHZ_TO_HAL, MOD_LORA, SX1302Wrapper
from src.transmit.duty_cycle import DutyCycleTracker
from src.transmit.native_airtime import duty_airtime_ms
from src.transmit.tx_service import TxService


def frame(sf=11, bw=250, cr=5, size=222):
    return LgwPktTxS(modulation=MOD_LORA, bandwidth=BW_KHZ_TO_HAL[bw], datarate=sf,
                     coderate=cr - 4, size=size, preamble=16, no_crc=False, no_header=False)


@pytest.mark.parametrize("sf,bw,cr,size,raw,measured,charge", [
    (11, 250, 5, 222, 2279, 1911.125, 1912),
    (11, 250, 5, 45, 641, 600.250, 602),
    (11, 250, 5, 176, 1870, 1542.500, 1544),
    (11, 500, 8, 222, 1754, 1459.375, 1461),
    (11, 500, 8, 77, 706, 574.750, 576),
    (12, 500, 5, 222, 2075, 1747.250, 1748),
    (12, 500, 8, 71, 1214, 1018.125, 1019),
])
def test_upstream_sdr_measurements(sf, bw, cr, size, raw, measured, charge):
    assert duty_airtime_ms(frame(sf, bw, cr, size), raw) == charge
    assert measured <= charge < raw


def test_all_supported_native_sizes_and_modems():
    for sf in range(7, 13):
        for bw in (125, 250, 500):
            for cr in range(5, 9):
                for size in range(1, 256):
                    symbol_ms = 2 ** sf / bw
                    bits = 2 * size - sf + 11
                    legacy = math.ceil(bits / (sf - 2 if sf >= 11 else sf))
                    actual = math.ceil(bits / (sf - 2 if symbol_ms >= 16 else sf))
                    raw = round((28.25 + cr * legacy) * symbol_ms)
                    duration = (28.25 + cr * actual) * symbol_ms
                    expected = raw if actual == legacy else math.ceil(duration) + 1
                    assert duty_airtime_ms(frame(sf, bw, cr, size), raw) == expected


@pytest.mark.parametrize("raw", [1911, 1912, 2278, 2280, 2500])
def test_other_hal_values_unchanged(raw):
    assert duty_airtime_ms(frame(), raw) == raw


@pytest.mark.parametrize("attr,value", [("no_crc", True), ("no_header", True),
    ("preamble", 8), ("modulation", 32), ("size", 256), ("size", 0), ("coderate", 0)])
def test_other_frame_formats_unchanged(attr, value):
    packet = frame()
    setattr(packet, attr, value)
    assert duty_airtime_ms(packet, 2279) == 2279


def service(raw=2279, tx_code=0):
    wrapper = SX1302Wrapper()
    wrapper.get_time_on_air = Mock(return_value=raw)
    wrapper.send = Mock(return_value=tx_code)
    return TxService(wrapper=wrapper,
        radio_config=SimpleNamespace(frequency_mhz=869.525, bandwidth_khz=250,
                                     spreading_factor=11, coding_rate="4/5"),
        transmit_config=SimpleNamespace(enabled=True, node_id=12345, tx_power_dbm=14),
        duty_tracker=DutyCycleTracker(max_duty_percent=1), persist_derived_node_id=False)


@pytest.mark.parametrize("remaining", [1911, 1912])
def test_budget_check_and_single_charge(remaining):
    async def run():
        tx = service()
        tx._duty.record_tx(36000 - remaining)
        result = await tx._send_built_packet(bytes(222), 1, label="test")
        assert result.airtime_ms == 1912
        assert result.success == (remaining == 1912)
        assert tx._wrapper.send.call_count == int(result.success)
        assert tx._duty.remaining_budget_ms() == (0 if result.success else remaining)
    asyncio.run(run())


@pytest.mark.parametrize("raw", [0, -1, True, None, 2.5, RuntimeError("unavailable")])
def test_invalid_airtime_does_not_send(raw):
    async def run():
        tx = service(raw)
        if isinstance(raw, Exception):
            tx._wrapper.get_time_on_air.side_effect = raw
        result = await tx._send_built_packet(bytes(222), 1, label="test")
        assert not result.success and "airtime" in result.error.lower()
        tx._wrapper.send.assert_not_called()
        assert tx._duty.remaining_budget_ms() == 36000
    asyncio.run(run())


def test_failed_completion_still_charges_corrected_airtime():
    async def run():
        tx = service(tx_code=-1)
        result = await tx._send_built_packet(bytes(222), 1, label="test")
        assert not result.success
        assert tx._wrapper.send.call_count == 1
        assert tx._duty.remaining_budget_ms() == 36000 - 1912
    asyncio.run(run())


def test_relay_and_mqtt_downlink_use_same_duty_charge():
    async def run():
        tx = service(raw=641)
        data = bytearray(45)
        data[12] = 4
        result = await tx.send_raw_relay(bytes(data))
        assert result.success and result.airtime_ms == 602
        result = await tx.send_mqtt_downlink(bytes(data))
        assert result.success and result.airtime_ms == 602
        assert tx._duty.remaining_budget_ms() == 36000 - 1204
    asyncio.run(run())


def test_hal_completion_keeps_uncorrected_timeout(monkeypatch):
    from src.hal import sx1302_access
    wrapper = SX1302Wrapper()
    wrapper._started = True
    wrapper._lib = Mock()
    wrapper._lib.lgw_send.return_value = 0
    wrapper.get_time_on_air = Mock(return_value=2279)
    clock = Mock()
    clock.monotonic.return_value = 0.0
    polls = iter([0.0, 1.920, 2.280])

    def free(_chain):
        clock.monotonic.return_value = next(polls)
        return sx1302_access.TX_FREE

    wrapper.get_tx_status = Mock(side_effect=free)
    monkeypatch.setattr(sx1302_access, "time", clock)
    assert wrapper.send(frame()) == 0
    clock.sleep.assert_called_once()
    assert wrapper.get_tx_status.call_count == 3
