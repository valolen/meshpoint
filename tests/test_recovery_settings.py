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


def test_optional_administrator_name_round_trip():
    peer = admin(1)
    assert RecoverySettings(administrators=[peer]).administrators[0].name == ""
    settings = RecoverySettings(administrators=[dict(peer, name=" AXM1 ")])
    assert settings.administrators[0].name == "AXM1"
    assert RecoverySettings.model_validate(settings.model_dump()) == settings
    assert settings.administrators[0].node_id == peer["node_id"]
    assert settings.administrators[0].public_key == peer["public_key"]
    for name in ("bad\nname", "a" * 49):
        with pytest.raises(ValidationError):
            RecoverySettings(administrators=[dict(peer, name=name)])


def test_names_do_not_change_pair_uniqueness():
    peer = admin(1)
    with pytest.raises(ValidationError):
        RecoverySettings(administrators=[dict(peer, name="AXM1"), dict(peer, name="Other")])
