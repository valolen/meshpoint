import pytest
from src.config import MqttConfig
from src.relay.channel_policy import normalize_topic_prefix
from src.relay.mqtt_publisher import MqttPublisher


@pytest.mark.parametrize("value", ["msh/+/LT", "msh/#", "msh//LT", "msh/EU/LT/2/e", "msh/../LT", "msh/ LT"])
def test_invalid_prefix(value):
    with pytest.raises(ValueError):
        normalize_topic_prefix(value)


def test_per_channel_subscriptions():
    config = MqttConfig(topic_root="msh", region="UA", channel_settings={
        "LongFast": {"downlink_enabled": True},
        "Family": {"downlink_enabled": True, "topic_prefix": "msh/EU/LT"},
    })
    publisher = MqttPublisher(config, "test", {"Family": "AQ=="})
    publisher._downlink_tx = object()
    publisher._downlink_primary = ("LongFast", "AQ==")
    topics = []
    class Client:
        def subscribe(self, topic, qos):
            topics.append(topic)
            return 0, 1
    publisher._subscribe_downlink(Client())
    assert set(topics) == {"msh/UA/2/e/LongFast/+", "msh/EU/LT/2/e/Family/+"}
    assert publisher._mt_formatter._channel_prefixes == {"Family": "msh/EU/LT"}
    assert normalize_topic_prefix("  ") == ""
