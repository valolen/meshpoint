from src.recovery_status import WIRE, EXTRA, decode_status, collect_status
from src.recovery_duty import RecoveryDutyLedger
import time
import pytest


def test_extended_status(monkeypatch,tmp_path):
    import src.recovery_status as status
    monkeypatch.setattr(status,"_internet",lambda:1)
    monkeypatch.setattr(status,"_cpu",lambda:123)
    monkeypatch.setattr(status,"_network",lambda:(b"\xc0\xa8\x01\x02",b"eth0"))
    monkeypatch.setattr(status,"_gateway",lambda _:b"\xc0\xa8\x01\x01")
    monkeypatch.setattr(status,"_mac",lambda _:bytes.fromhex("001122334455"))
    data=collect_status(tmp_path/"db",time.monotonic(),True,True,upstream_connected=True,duty_remaining=32100,rssi=-45.5,snr=7.25,extended=True)
    assert len(data)==WIRE.size+EXTRA.size
    assert len(data)+13<=128
    d=decode_status(data)
    assert d["cpu_percent"]==12.3
    assert d["gateway"]=="192.168.1.1"
    assert d["mac"]=="00:11:22:33:44:55"
    assert d["request_rssi"]==-45.5
    assert d["recovery_remaining_ms"]==32100
    assert d["meshradar"]=="connected"


def test_remaining_duty(tmp_path):
    ledger=RecoveryDutyLedger(tmp_path/"duty.db")
    ledger.reserve(1000,now=10000)
    assert ledger.remaining_ms(now=10001)==35000
    assert ledger.remaining_ms(now=13601)==36000
