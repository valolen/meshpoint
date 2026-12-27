"""Authenticated, retrospective GNSS consistency report."""
import asyncio
import sqlite3

from fastapi import APIRouter, Depends, HTTPException, Query

from src.analytics.gnss_anomalies import summarize
from src.api.auth.dependencies import require_admin


def build_router(config):
    router = APIRouter(prefix="/api/gnss-anomalies", tags=["gnss-anomalies"],
                       dependencies=[Depends(require_admin)])

    @router.get("/history")
    async def history(days: int = Query(7, ge=1, le=30)):
        try:
            return await asyncio.to_thread(summarize, config.storage.database_path, days)
        except ValueError as exc:
            raise HTTPException(422, "Report exceeds the analysis limit; choose a shorter period") from exc
        except (sqlite3.Error, OSError):
            raise HTTPException(503, "Position history temporarily unavailable")

    return router
