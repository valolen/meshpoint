from types import SimpleNamespace
import pytest

from src.hal.sx1302_access import send_immediate
from src.hal.sx1302_types import LgwPktTxS
from src.recovery_duty import RecoveryDutyLedger, RecoveryDutyRejected


class Wrapper:
    def __init__(self, *, available=True, result=0):
        self._started = True
        self._generation = 0
        self.events = []
        self._recovery_tx_override = self.select if available else None
        self._lib = SimpleNamespace(lgw_send=self.send)
        self.result = result
        self.polls = 0

    def select(self, value):
        self.events.append(value)
        return 0

    def send(self, packet):
        self.events.append("send")
        return self.result

    def get_tx_status(self, chain):
        self.polls += 1
        return 4 if self.polls == 2 else 2

    def get_time_on_air(self, packet):
        return 1


def test_public_override_and_restore():
    w = Wrapper()
    assert send_immediate(w, LgwPktTxS(), public_sync=True) == 0
    assert w.events == [0x34, "send", 0]


def test_normal_and_failed_public():
    w = Wrapper(result=-1)
    assert send_immediate(w, LgwPktTxS(), public_sync=True) == -1
    assert w.events == [0x34, "send", 0]
    w = Wrapper()
    assert send_immediate(w, LgwPktTxS()) == 0
    assert w.events == [0, "send", 0]


def test_old_hal_refuses_public_only():
    w = Wrapper(available=False)
    assert send_immediate(w, LgwPktTxS(), public_sync=True) == -1
    assert w.events == []
    assert send_immediate(w, LgwPktTxS()) == 0
    assert w.events == ["send"]


def test_durable_duty_reservation(tmp_path):
    path = tmp_path / "duty.db"
    ledger = RecoveryDutyLedger(path)
    ledger.reserve(35000, now=10000)
    ledger = RecoveryDutyLedger(path)
    with pytest.raises(RecoveryDutyRejected):
        ledger.reserve(1001, now=10001)
    with pytest.raises(RecoveryDutyRejected):
        ledger.reserve(1, now=9999)
    ledger.reserve(1000, now=10001)
    with pytest.raises(RecoveryDutyRejected):
        ledger.reserve(1, now=13600)
    ledger.reserve(35000, now=13602)
