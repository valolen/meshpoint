"""Validated recovery configuration only; no command or transport implementation."""
import base64
import re
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, StrictBool, StrictStr, field_validator, model_validator


class RecoveryAdministrator(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: StrictStr = Field(default="", max_length=48)
    node_id: StrictStr = Field(max_length=9)
    public_key: StrictStr = Field(max_length=44)

    @field_validator("name")
    @classmethod
    def validate_name(cls, value):
        value = value.strip()
        if value and not value.isprintable():
            raise ValueError("Administrator name must be printable single-line text")
        return value

    @field_validator("node_id")
    @classmethod
    def validate_node_id(cls, value):
        value = value.lower().removeprefix("!")
        if not re.fullmatch(r"[0-9a-f]{8}", value) or int(value, 16) in (0, 0xffffffff):
            raise ValueError("Expected a non-reserved 8-digit hexadecimal Node ID")
        return "!" + value

    @field_validator("public_key")
    @classmethod
    def validate_public_key(cls, value):
        try:
            raw = base64.b64decode(value, validate=True)
        except ValueError as exc:
            raise ValueError("Expected a base64 X25519 public key") from exc
        if len(raw) != 32 or not any(raw):
            raise ValueError("Expected a nonzero 32-byte X25519 public key")
        # Reject low-order points for which X25519 produces a null shared secret.
        from cryptography.hazmat.primitives.asymmetric.x25519 import X25519PrivateKey, X25519PublicKey
        try:
            X25519PrivateKey.from_private_bytes(bytes([42]) * 32).exchange(X25519PublicKey.from_public_bytes(raw))
        except ValueError as exc:
            raise ValueError("Invalid X25519 public key") from exc
        return base64.b64encode(raw).decode("ascii")


class RecoverySettings(BaseModel):
    model_config = ConfigDict(extra="forbid")
    lora_enabled: StrictBool = False
    mqtt_enabled: StrictBool = False
    if_chain: Literal[4] = 4
    mqtt_topic_root: StrictStr = Field("axon/recovery", max_length=160)
    preferred_transport: Literal["auto", "lora", "mqtt"] = "auto"
    administrators: list[RecoveryAdministrator] = Field(default_factory=list, max_length=3)

    @field_validator("mqtt_topic_root")
    @classmethod
    def validate_topic_root(cls, value):
        from src.relay.channel_policy import normalize_topic_prefix
        value = normalize_topic_prefix(value)
        if not value:
            raise ValueError("MQTT recovery topic root is required")
        return value

    @model_validator(mode="after")
    def unique_administrators(self):
        if len({a.node_id for a in self.administrators}) != len(self.administrators):
            raise ValueError("Administrator Node IDs must be unique")
        if len({a.public_key for a in self.administrators}) != len(self.administrators):
            raise ValueError("Administrator public keys must be unique")
        return self
