"""Read-only RF history and administrator-only, bounded Bobcat scan launch."""
from __future__ import annotations

import asyncio
import json
import math
import subprocess
from pathlib import Path
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field

from src.api.auth.dependencies import require_admin, require_auth
from src.cli.axon_rf_report import summarize

STATUS_PATH = Path("/run/meshpoint-axon-rf-scan.json")


class ScanRequest(BaseModel):
    frequencies: list[float] = Field(min_length=1, max_length=20)
    presets: list[Literal["LONG_FAST", "LONG_SLOW", "LONG_MODERATE", "MEDIUM_FAST"]] = Field(min_length=1, max_length=4)
    seconds: int = Field(ge=10, le=900)


def scan_arguments(req: ScanRequest):
    if any(not math.isfinite(f) or not 863 <= f <= 870 for f in req.frequencies):
        raise HTTPException(422, "Frequencies must be in the 863–870 MHz RX range")
    frequencies = list(dict.fromkeys(round(f, 6) for f in req.frequencies))
    presets = list(dict.fromkeys(req.presets))
    windows = len(frequencies) * len(presets)
    if windows > 40 or windows * req.seconds > 7200:
        raise HTTPException(422, "Limit each dashboard scan to 40 windows and 2 hours")
    args = ["--frequencies", *[f"{f:.6f}" for f in frequencies],
            "--presets", *presets, "--seconds", str(req.seconds)]
    return args, windows


def job_status():
    try:
        data = json.loads(STATUS_PATH.read_text())
        if isinstance(data, dict):
            return {key: data.get(key) for key in ("state", "updated_at")}
    except (OSError, ValueError):
        pass
    return {}


def bobcat_supported():
    try:
        return Path("/proc/device-tree/model").read_bytes().rstrip(b"\0") in (b"Bobcat 29x", b"Bobcat 285")
    except OSError:
        return False


def build_router(config, radio_ready):
    router = APIRouter(prefix="/api/rf-monitor", tags=["rf-monitor"],
                       dependencies=[Depends(require_auth)])

    def availability():
        return bool(bobcat_supported() and radio_ready() and not config.recovery.lora_enabled)

    @router.get("/history")
    async def get_history(hours: int = Query(24, ge=1, le=720)):
        try:
            rows = await asyncio.to_thread(summarize, hours=hours)
        except Exception as exc:
            raise HTTPException(503, "RF history temporarily unavailable") from exc
        return {"rows": rows, "scan_available": availability(), "job": job_status()}

    @router.post("/scan", dependencies=[Depends(require_admin)])
    async def start_scan(req: ScanRequest):
        args, windows = scan_arguments(req)
        if not availability():
            raise HTTPException(409, "Scan requires a running Bobcat concentrator with LoRa Recovery disabled")
        result = await asyncio.to_thread(subprocess.run,
            ["sudo", "-n", "/bin/bash", "/opt/meshpoint/scripts/axon_rf_scan.sh", "dashboard", *args],
            capture_output=True, timeout=15, check=False)
        if result.returncode:
            raise HTTPException(503, "Unable to schedule scan (another job may be active)")
        return {"scheduled": True, "windows": windows, "seconds": windows * req.seconds}

    return router
