import base64
import pytest
from src.identity.keypair import MeshpointKeypair
from src.recovery_settings import RecoverySettings
from src.recovery_protocol import RecoveryCodec, Command, RecoveryRejected
from src.recovery_replay import RecoveryReplayLedger
from src.recovery_status import WIRE, decode_status, collect_status
from src.recovery_commands import accept_status_request, accept_status_response

def test_status_roundtrip(tmp_path):
    a,b=MeshpointKeypair.generate(),MeshpointKeypair.generate()
    def cfg(n,k):
        return RecoverySettings(administrators=[dict(node_id=f"!{n:08x}", public_key=base64.b64encode(k.public_key).decode())])
    ca,cb=RecoveryCodec(1,a,cfg(2,b)),RecoveryCodec(2,b,cfg(1,a))
    la,lb=RecoveryReplayLedger(tmp_path/"a"),RecoveryReplayLedger(tmp_path/"b")
    data=WIRE.pack(1,100,50,123,480,1000,200,16000,3200,1,1,b"\xc0\xa8\x01\x02",b"eth0")
    req=ca.request(2,Command.STATUS)
    response=accept_status_request(cb,lb,req,lambda:data)
    result=accept_status_response(ca,la,req,response)
    assert result["cpu_average_percent"]==12.3
    assert result["ipv4"]=="192.168.1.2"
    assert result["mqtt"]=="connected"
    with pytest.raises(RecoveryRejected):
        accept_status_response(ca,la,req,response)
    with pytest.raises(RecoveryRejected):
        accept_status_request(cb,lb,req,lambda:data)

def test_status_invalid_length():
    with pytest.raises(ValueError):
        decode_status(b"x")

def test_status_real_collection(tmp_path):
    import time
    data=collect_status(tmp_path/"db",time.monotonic(),True,None)
    assert len(data)==WIRE.size
    result=decode_status(data)
    assert result["internet"]=="not tested"
    assert result["mqtt"]=="unavailable"
