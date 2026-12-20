"""Global profile inherits the saved settings; transport mode never overwrites them."""
import unittest
from unittest.mock import patch

from src.config import MqttConfig
from src.relay.mqtt_bridge_mode import (
    BridgeModeError, apply_managed_bridges, inherited_global, local_publisher_config,
)


class InheritedGlobalTests(unittest.TestCase):
    def config(self):
        return MqttConfig(enabled=True, broker="test.example.org", port=8883,
            username="mesh", password="secret", tls_enabled=True,
            topic_root="msh", region="UA_433", gateway_id="3063f249",
            publish_channels=["LongFast", "Family", "Disabled", "MeshCore"], publish_json=True,
            map_reporting_enabled=True,
            channel_settings={
                "Family": {"uplink_enabled": True, "topic_prefix": "msh/EU_868/LT"},
                "Disabled": {"uplink_enabled": False},
            })

    def test_inherits_broker_and_all_selected_topics(self):
        row = inherited_global(self.config(), "Test", True, {"Family"})
        self.assertEqual(row["host"], "test.example.org")
        self.assertEqual(row["password"], "secret")
        self.assertTrue(row["tls"])
        self.assertEqual(set(row["topics"]), {
            "msh/UA_433/2/e/LongFast/!3063f249",
            "msh/UA_433/2/json/LongFast/!3063f249",
            "msh/EU_868/LT/2/e/Family/!3063f249",
            "msh/UA_433/2/c/MeshCore/!3063f249",
            "msh/UA_433/2/map/",
        })

    def test_local_transport_does_not_change_saved_broker(self):
        mqtt = self.config()
        local = local_publisher_config(mqtt)
        self.assertEqual((local.broker, local.port, local.username, local.password, local.tls_enabled),
                         ("127.0.0.1", 1883, "", "", False))
        self.assertEqual(mqtt.broker, "test.example.org")
        self.assertEqual(mqtt.password, "secret")
        self.assertEqual(local.channel_settings, mqtt.channel_settings)

    def test_mode_disabled_preserves_custom_settings_and_disables_output(self):
        mqtt = self.config()
        custom = {"custom-abcdef123456": {"name": "Custom"}}
        with patch("src.relay.mqtt_bridge_mode.run_bridge_helper") as helper:
            apply_managed_bridges(mqtt, "Test", False, custom)
            action, payload = helper.call_args.args
            self.assertEqual(action, "apply")
            self.assertFalse(payload["mode"])
            self.assertFalse(payload["global"]["enabled"])
            self.assertEqual(payload["custom"], custom)
            self.assertEqual(payload["global"]["password"], "")
        self.assertEqual(mqtt.password, "secret")

    def test_refuse_local_global(self):
        mqtt = self.config()
        mqtt.broker = "127.0.0.1"
        with self.assertRaises(BridgeModeError):
            inherited_global(mqtt, "Test", True)
