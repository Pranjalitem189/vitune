from __future__ import annotations

import logging

from database import SessionLocal
import api.whoop as whoop

logger = logging.getLogger(__name__)


async def poll_whoop_hr() -> None:
    try:
        async with SessionLocal() as db:
            await whoop.sync_heart_rate(db, minutes_back=6)
    except Exception:
        logger.exception("Whoop HR poll error")


async def sync_whoop_daily() -> None:
    try:
        async with SessionLocal() as db:
            await whoop.sync_daily_data(db)
        logger.info("Whoop daily sync complete")
    except Exception:
        logger.exception("Whoop daily sync error")
