import asyncio
import logging
from pathlib import Path
from typing import Any

from sqlalchemy.exc import SQLAlchemyError

from app.integrations.job_files import JobFiles
from app.services.cn_job_feed import import_feed, load_feed

logger = logging.getLogger("careeragent.ingestion")


async def refresh_approved_feed(ctx: dict[str, Any]) -> None:
    settings = ctx["settings"]
    if not settings.job_feed_file:
        return

    def refresh():
        return import_feed(
            ctx["engine"],
            load_feed(Path(settings.job_feed_file)),
            JobFiles(settings),
            scheduled=True,
        )

    try:
        result = await asyncio.to_thread(refresh)
    except (OSError, ValueError, SQLAlchemyError):
        logger.warning("Approved recruitment feed could not be refreshed")
        return
    if result and result.status != "succeeded":
        logger.warning("Approved recruitment feed synchronization was not successful")
