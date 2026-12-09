import base64
import pytest
from cryptography.hazmat.primitives.asymmetric.x25519 import X25519PrivateKey
from cryptography.hazmat.primitives import serialization
from pydantic import ValidationError
from src.recovery_settings import RecoverySettings


def admin(n):
    key = X25519PrivateKey.generate().public_key().public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)
    return {"node_id": f"!{n:08x}", "public_key": base64.b64encode(key).decode()}


def test_defaults_and_limit():
    s = RecoverySettings()
    assert not s.lora_enabled and not s.mqtt_enabled and not s.administrators
    with pytest.raises(ValidationError):
        RecoverySettings(administrators=[admin(n) for n in range(1,5)])


def test_unique_pairs():
    a, b = admin(1), admin(2)
    assert len(RecoverySettings(administrators=[a,b]).administrators) == 2
    for other in (dict(b,node_id=a["node_id"]),dict(b,public_key=a["public_key"])):
        with pytest.raises(ValidationError):
            RecoverySettings(administrators=[a,other])


def test_invalid_keys_and_id():
    for changes in ({"node_id":"!ffffffff"},{"public_key":"bad"},{"public_key":base64.b64encode(bytes(32)).decode()}):
        with pytest.raises(ValidationError):
            RecoverySettings(administrators=[dict(admin(1), **changes)])
