import unittest
from unittest.mock import patch
from types import SimpleNamespace

from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient

from src.api.routes.rf_monitor_routes import ScanRequest, scan_arguments, build_router
from src.api.auth.dependencies import require_auth, require_admin


class TestRFMonitor(unittest.TestCase):
    def test_bounded_args(self):
        args, count = scan_arguments(ScanRequest(frequencies=[868.125,868.125,869.525],
                                           presets=["LONG_FAST"],seconds=60))
        self.assertEqual(count, 2)
        self.assertEqual(args, ["--frequencies","868.125000","869.525000",
                                "--presets","LONG_FAST","--seconds","60"])
        for frequency in (900, float("nan")):
            with self.assertRaises(HTTPException):
                scan_arguments(ScanRequest(frequencies=[frequency],presets=["LONG_FAST"],seconds=60))

    def test_read_history_and_admin_scan(self):
        config = SimpleNamespace(recovery=SimpleNamespace(lora_enabled=False))
        app = FastAPI()
        app.include_router(build_router(config, lambda: True))
        app.dependency_overrides[require_auth] = lambda: None
        def denied():
            raise HTTPException(403, "admin role required")
        app.dependency_overrides[require_admin] = denied
        body = {"frequencies":[868.125],"presets":["LONG_FAST"],"seconds":60}
        with patch("src.api.routes.rf_monitor_routes.bobcat_supported", return_value=True), \
             patch("src.api.routes.rf_monitor_routes.summarize", return_value=[]) as summary, \
             patch("src.api.routes.rf_monitor_routes.subprocess.run") as command:
            command.return_value.returncode = 0
            client=TestClient(app)
            self.assertEqual(client.get("/api/rf-monitor/history?hours=24").status_code,200)
            summary.assert_called_once_with(hours=24)
            self.assertEqual(client.post("/api/rf-monitor/scan",json=body).status_code,403)
            command.assert_not_called()
            app.dependency_overrides[require_admin] = lambda: None
            self.assertEqual(client.post("/api/rf-monitor/scan",json=body).json()["scheduled"],True)
            self.assertEqual(command.call_args.args[0][:6],
                  ["sudo","-n","/bin/bash","/opt/meshpoint/scripts/axon_rf_scan.sh","dashboard","--frequencies"])
            config.recovery.lora_enabled=True
            self.assertEqual(client.post("/api/rf-monitor/scan",json=body).status_code,409)
            self.assertEqual(command.call_count,1)
