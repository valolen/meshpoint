"""Authenticated, retrospective GNSS consistency report."""
import asyncio
import sqlite3

from fastapi import APIRouter, Depends, HTTPException, Query

from pydantic import BaseModel, Field

from src.analytics.gnss_anomalies import MAX_ALERT_CSV_SIZE, import_daily_alerts, summarize
from src.api.auth.dependencies import require_admin


class AlertArchive(BaseModel):
    csv: str = Field(min_length=1, max_length=MAX_ALERT_CSV_SIZE)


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

    @router.post("/alert-archive")
    async def alert_archive(request: AlertArchive):
        try:
            count = await asyncio.to_thread(import_daily_alerts, config.storage.database_path, request.csv)
            return {"imported_days": count}
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc
        except OSError as exc:
            raise HTTPException(503, "Unable to save daily archive") from exc

    return router
