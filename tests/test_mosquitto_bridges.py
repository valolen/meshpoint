"""AXON Mosquitto bridge config safety and transactional service control."""
import importlib.util
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

spec = importlib.util.spec_from_file_location(
    "mosquitto_bridges", Path(__file__).resolve().parents[1] / "scripts/mosquitto_bridges.py"
)
bridge = importlib.util.module_from_spec(spec)
spec.loader.exec_module(bridge)


def config():
    rows = bridge.defaults()
    rows["global"].update(enabled=True, username="mesh", password="secret")
    rows["ukraine"] = bridge.default_row("ukraine")
    rows["ukraine"].update(name="Ukraine", enabled=True, host="broker.example.org",
                           remote_prefix="msh/UA_868/2/e/LongFast/")
    return rows


class MosquittoBridgeTests(unittest.TestCase):
    def test_disabled_by_default(self):
        self.assertNotIn(b"connection axon-", bridge.render(bridge.defaults()))

    def test_two_separate_outbound_bridges(self):
        content = bridge.render(bridge.validate(config(), bridge.defaults())).decode()
        self.assertIn("connection axon-global", content)
        self.assertIn("connection axon-ukraine", content)
        self.assertIn("topic + out 0 msh/EU_868/2/e/LongFast/ msh/UA_868/2/e/LongFast/", content)
        self.assertNotIn("topic # ", content)
        self.assertNotIn(" both ", content)
        self.assertIn("bridge_insecure false", content)
        self.assertIn("notifications_local_only true", content)

    def test_reject_invalid_fields(self):
        for field, value in [
            ("host", "example.org\nlistener 1883"),
            ("password", "secret\nallow_anonymous true"),
            ("username", "x\r\ny"),
            ("local_prefix", "msh/#"),
            ("remote_prefix", "msh/EU_868/2/e/+/"),
            ("port", True),
            ("enabled", "true"),
        ]:
            with self.subTest(field=field):
                rows = config()
                rows["global"][field] = value
                with self.assertRaises(bridge.BridgeError):
                    bridge.validate(rows, bridge.defaults())

    def test_preserve_password_only_on_same_connection(self):
        old = config()
        rows = config()
        rows["global"]["password"] = None
        self.assertEqual(bridge.validate(rows, old)["global"]["password"], "secret")
        rows["global"]["host"] = "another.example.org"
        self.assertEqual(bridge.validate(rows, old)["global"]["password"], "")

    def test_clear_password(self):
        rows = config()
        rows["global"]["password"] = ""
        self.assertEqual(bridge.validate(rows, config())["global"]["password"], "")

    def test_roundtrip_and_mask_password(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / "bridge.conf"
            with patch.object(bridge, "CONF", path), patch.object(bridge, "installed", return_value=False):
                rows = config()
                path.write_bytes(bridge.render(rows))
                self.assertEqual(bridge.read(), rows)
                result = bridge.public_status(rows)
                self.assertTrue(result["bridges"]["global"]["password_set"])
                self.assertNotIn("password", result["bridges"]["global"])
                self.assertNotIn("secret", str(result))

    def test_refuse_unmanaged_fragment(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / "bridge.conf"
            path.write_text("connection existing")
            with patch.object(bridge, "CONF", path):
                with self.assertRaises(bridge.BridgeError):
                    bridge.read()

    def test_rollback_on_broker_restart_failure(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / "bridge.conf"
            main = Path(directory) / "mosquitto.conf"
            main.write_text(f"include_dir {directory}\n")
            old = bridge.render(bridge.defaults())
            path.write_bytes(old)
            with patch.multiple(bridge, CONF=path, MAIN=main), \
                 patch.object(bridge, "installed", return_value=True), \
                 patch.object(bridge, "running", return_value=True), \
                 patch.object(bridge, "atomic_write", side_effect=path.write_bytes), \
                 patch.object(bridge, "run", side_effect=[
                    SimpleNamespace(returncode=1), SimpleNamespace(returncode=0)
                 ]) as run:
                with self.assertRaisesRegex(bridge.BridgeError, "Previous broker state restored"):
                    bridge.apply(config())
                self.assertEqual(path.read_bytes(), old)
                self.assertEqual(run.call_count, 2)

    def test_apply_preserves_independent_broker_settings(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / "bridge.conf"
            main = Path(directory) / "mosquitto.conf"
            main.write_text(f"include_dir {directory}\n")
            with patch.multiple(bridge, CONF=path, MAIN=main), \
                 patch.object(bridge, "installed", return_value=True), \
                 patch.object(bridge, "running", return_value=True), \
                 patch.object(bridge, "atomic_write", side_effect=path.write_bytes), \
                 patch.object(bridge, "run", return_value=SimpleNamespace(returncode=0, stdout="1")):
                result = bridge.apply(config())
                self.assertEqual(result["bridges"]["global"]["state"], "connected")
                self.assertEqual(bridge.read()["ukraine"]["remote_prefix"], "msh/UA_868/2/e/LongFast/")


    def test_defaults_only_global(self):
        self.assertEqual(list(bridge.defaults()), ["global"])

    def test_multiple_custom_brokers_and_nested_prefix(self):
        rows = config()
        rows["custom-abcdef123456"] = bridge.default_row("custom-abcdef123456")
        rows["custom-abcdef123456"].update(name="Lithuania", enabled=True,
            host="broker2.example.org", local_prefix="msh/EU_868/LT/2/e/LongFast/",
            remote_prefix="msh/EU_868/2/e/LongFast/")
        validated = bridge.validate(rows, bridge.defaults())
        self.assertEqual(list(validated), ["global", "ukraine", "custom-abcdef123456"])
        content = bridge.render(validated).decode()
        self.assertIn("connection axon-custom-abcdef123456", content)
        self.assertIn("topic + out 0 msh/EU_868/LT/2/e/LongFast/", content)

    def test_delete_custom_and_preserve_other_password(self):
        old = config()
        old["ukraine"].update(username="user", password="private")
        rows = {"global": dict(old["global"], password=None)}
        rows["custom-abcdef123456"] = dict(bridge.default_row("custom-abcdef123456"), password=None)
        result = bridge.validate(rows, old)
        self.assertNotIn("ukraine", result)
        self.assertEqual(result["global"]["password"], "secret")
        self.assertEqual(result["custom-abcdef123456"]["password"], "")
        self.assertNotIn("connection axon-ukraine", bridge.render(result).decode())

    def test_rename_keeps_password(self):
        rows = config()
        rows["ukraine"].update(username="test", password="private")
        old = {role: dict(row) for role, row in rows.items()}
        rows["ukraine"].update(name="Community", password=None)
        self.assertEqual(bridge.validate(rows, old)["ukraine"]["password"], "private")

    def test_invalid_id_name_and_limit(self):
        rows = config()
        with self.assertRaises(bridge.BridgeError):
            bridge.validate({"ukraine": rows["ukraine"]}, {})
        rows["malicious\nlistener 1883"] = bridge.default_row("custom")
        with self.assertRaises(bridge.BridgeError):
            bridge.validate(rows, {})
        rows = config()
        rows["ukraine"]["name"] = "bad\nname"
        with self.assertRaises(bridge.BridgeError):
            bridge.validate(rows, {})
        rows = bridge.defaults()
        for n in range(9):
            rows[f"custom-{n:012x}"] = bridge.default_row("custom")
        with self.assertRaises(bridge.BridgeError):
            bridge.validate(rows, {})
        del rows["custom-000000000008"]
        self.assertEqual(len(bridge.validate(rows, {})), 9)

    def test_legacy_migration(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / "bridge.conf"
            with patch.object(bridge, "CONF", path):
                rows = config()
                rows["ukraine"].update(username="legacy", password="legacy-secret")
                for row in rows.values():
                    row.pop("name")
                path.write_bytes(bridge.render(rows))
                migrated = bridge.read()
                self.assertEqual(migrated["ukraine"]["name"], "Ukraine")
                self.assertEqual(migrated["ukraine"]["password"], "legacy-secret")
                self.assertEqual(migrated["ukraine"]["host"], "broker.example.org")
                rows["ukraine"] = bridge.default_row("ukraine")
                rows["ukraine"].pop("name")
                path.write_bytes(bridge.render(rows))
                self.assertEqual(list(bridge.read()), ["global"])


    def test_inherited_global_multiple_exact_topics_and_mode_off(self):
        rows = config()
        rows["global"].update(local_prefix="", remote_prefix="", topics=[
            "msh/UA_433/2/e/LongFast/!3063f249",
            "msh/EU_868/LT/2/e/Family/!3063f249",
            "msh/UA_433/2/map/",
        ])
        validated = bridge.validate(rows, {})
        on = bridge.render(validated, True).decode()
        self.assertIn("topic msh/UA_433/2/e/LongFast/!3063f249 out 1", on)
        self.assertIn("topic msh/EU_868/LT/2/e/Family/!3063f249 out 1", on)
        self.assertIn("topic msh/UA_433/2/map/ out 1", on)
        off = bridge.render(validated, False).decode()
        self.assertNotIn("connection axon-", off)
        self.assertIn("AXON managed mode: false", off)
        rows["global"]["topics"] = ["msh/#"]
        with self.assertRaises(bridge.BridgeError):
            bridge.validate(rows, {})

    def test_managed_sync_preserves_custom_password_and_skips_identical_restart(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / "bridge.conf"
            main = Path(directory) / "mosquitto.conf"
            main.write_text(f"include_dir {directory}\n")
            rows = config()
            rows["ukraine"].update(username="user", password="custom-secret")
            rows["global"].update(local_prefix="", remote_prefix="",
                                  topics=["msh/UA_433/2/e/LongFast/!3063f249"])
            path.write_bytes(bridge.render(rows, True))
            with patch.multiple(bridge, CONF=path, MAIN=main), \
                 patch.object(bridge, "installed", return_value=True), \
                 patch.object(bridge, "running", return_value=True), \
                 patch.object(bridge, "atomic_write") as write, \
                 patch.object(bridge, "run", return_value=SimpleNamespace(returncode=0, stdout="1")):
                data = bridge.apply({"mode": True, "global": rows["global"], "custom": None})
                write.assert_not_called()
                self.assertEqual(bridge.read()["ukraine"]["password"], "custom-secret")
                self.assertTrue(data["mode"])
