import base64
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from fastapi import HTTPException
from src.api.routes import config_routes as routes
from src.decode.crypto_service import CryptoService, MESHTASTIC_DEFAULT_PSK


class TestPrimaryChannelPSK(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.crypto = CryptoService()
        self.mt = SimpleNamespace(primary_channel_name="LongFast",
                                  default_key_b64="AQ==", channel_keys={})
        self.cfg = SimpleNamespace(meshtastic=self.mt,
                                   meshcore=SimpleNamespace(channel_keys={"meshcore": "11" * 16}))
        self.save = Mock()
        self.resolver = Mock()
        self.tx = SimpleNamespace(_primary_channel_name="LongFast")
        self.bridge = Mock(return_value=None)
        for name, value in {
            "_config": self.cfg, "_crypto": self.crypto, "_tx_service": self.tx,
            "_channel_hash_resolver": self.resolver,
            "save_section_to_yaml": self.save, "_pimesh_meshtastic_bridge": self.bridge,
        }.items():
            patcher = patch.object(routes, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)

    async def update(self, key="", name="LongFast"):
        return await routes.update_channels(routes.ChannelsUpdate(channels=[
            routes.ChannelEntry(index=0, name=name, psk_b64=key),
            routes.ChannelEntry(index=1, name="Family", psk_b64="Ag=="),
        ]), _claims=None)

    async def test_custom_key_persists_and_updates_runtime(self):
        raw = bytes(range(32))
        key = base64.b64encode(raw).decode()
        self.crypto.set_keypair(b"a" * 32, b"b" * 32)
        self.crypto.register_public_key(10, b"c" * 32)
        result = await self.update(key, "Local")
        self.assertTrue(result["restart_required"])
        self.assertEqual(self.mt.default_key_b64, key)
        self.assertEqual(self.crypto.get_all_keys()[0], raw)
        self.assertEqual(self.crypto.get_channel_key("meshcore"), b"\x11" * 16)
        self.assertEqual(self.tx._primary_channel_name, "Local")
        self.assertTrue(self.crypto.has_pki())
        self.assertEqual(self.crypto.lookup_public_key(10), b"c" * 32)
        self.save.assert_called_once_with("meshtastic", {
            "primary_channel_name": "Local", "default_key_b64": key,
            "channel_keys": {"Family": "Ag=="},
        })
        self.resolver.rebuild.assert_called_once_with(self.crypto, "Local", {"Family": "Ag=="})

    async def test_blank_preserves_key_and_default_can_be_restored(self):
        key = base64.b64encode(b"x" * 16).decode()
        await self.update(key)
        result = await self.update("")
        self.assertFalse(result["restart_required"])
        self.assertEqual(self.mt.default_key_b64, key)
        self.assertEqual(self.crypto.get_all_keys()[0], b"x" * 16)
        await self.update("AQ==")
        self.assertEqual(self.crypto.get_all_keys()[0], MESHTASTIC_DEFAULT_PSK)

    async def test_invalid_primary_does_not_change_configuration(self):
        for key in ("%%%invalid", "YWI="):
            with self.subTest(key=key):
                with self.assertRaises(HTTPException) as ctx:
                    await self.update(key, "Changed")
                self.assertEqual(ctx.exception.status_code, 400)
                self.assertNotIn(key, ctx.exception.detail)
        self.save.assert_not_called()
        self.resolver.rebuild.assert_not_called()
        self.assertEqual(self.mt.primary_channel_name, "LongFast")
        self.assertEqual(self.crypto.get_all_keys()[0], MESHTASTIC_DEFAULT_PSK)

    async def test_write_failure_does_not_change_runtime(self):
        self.save.side_effect = PermissionError("read-only configuration")
        with self.assertRaises(HTTPException) as ctx:
            await self.update("Ag==", "Changed")
        self.assertEqual(ctx.exception.status_code, 403)
        self.assertEqual(self.mt.default_key_b64, "AQ==")
        self.assertEqual(self.mt.primary_channel_name, "LongFast")
        self.assertEqual(self.crypto.get_all_keys()[0], MESHTASTIC_DEFAULT_PSK)

    async def test_native_bridge_keeps_existing_write_path(self):
        source = Mock()
        source.request_write_channels.return_value = (True, [{}, {}])
        self.bridge.return_value = source
        result = await self.update("Ag==")
        self.assertFalse(result["restart_required"])
        self.assertEqual(source.request_write_channels.call_args.args[0][0]["psk_b64"], "Ag==")
        self.save.assert_not_called()
        self.assertEqual(self.mt.default_key_b64, "AQ==")
