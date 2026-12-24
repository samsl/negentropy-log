from __future__ import annotations

import logging
from pathlib import Path

from apscheduler.schedulers.background import BackgroundScheduler
from apscheduler.triggers.cron import CronTrigger

from app.config import get_settings
from app.connectors import (
    DSH_SOURCE,
    DUOLINGO_SOURCE,
    LEETCODE_SOURCE,
    PSN_SOURCE,
    TRAKT_SOURCE,
)
from app.connectors.trakt import TOKEN_PATH as TRAKT_TOKEN_PATH
from app.db import SessionLocal
from app.services.sync import SyncConfigError, sync_source

logger = logging.getLogger(__name__)


def _run_scheduled_sync(source: str) -> None:
    session = SessionLocal()
    try:
        sync_source(
            session,
            source=source,
            all_years=False,
            triggered_by="scheduler",
        )
    except SyncConfigError as exc:
        logger.warning("Scheduled %s sync skipped: %s", source, exc)
    except Exception:
        logger.exception("Scheduled %s sync failed", source)
    finally:
        session.close()


def create_scheduler() -> BackgroundScheduler | None:
    settings = get_settings()
    if not settings.scheduler_enabled:
        return None

    scheduler = BackgroundScheduler(timezone=settings.tzinfo)
    jobs_added = 0

    if settings.leetcode_cn_username:
        scheduler.add_job(
            _run_scheduled_sync,
            CronTrigger(
                hour=settings.leetcode_sync_hour,
                minute=settings.leetcode_sync_minute,
                timezone=settings.tzinfo,
            ),
            args=[LEETCODE_SOURCE],
            id="leetcode-cn-daily",
            name="LeetCode CN daily sync",
            replace_existing=True,
            coalesce=True,
            max_instances=1,
        )
        jobs_added += 1

    if (Path.home() / ".dsh" / "sessions").is_dir():
        scheduler.add_job(
            _run_scheduled_sync,
            CronTrigger(
                minute=7,
                timezone=settings.tzinfo,
            ),
            args=[DSH_SOURCE],
            id="dsh-token-usage-hourly",
            name="DSH token usage hourly sync",
            replace_existing=True,
            coalesce=True,
            max_instances=1,
        )
        jobs_added += 1

    if settings.psn_npsso:
        scheduler.add_job(
            _run_scheduled_sync,
            CronTrigger(
                hour=23,
                minute=55,
                timezone=settings.tzinfo,
            ),
            args=[PSN_SOURCE],
            id="psn-daily",
            name="PlayStation daily sync",
            replace_existing=True,
            coalesce=True,
            max_instances=1,
        )
        jobs_added += 1

    if settings.trakt_client_id and TRAKT_TOKEN_PATH.is_file():
        scheduler.add_job(
            _run_scheduled_sync,
            CronTrigger(
                hour=23,
                minute=45,
                timezone=settings.tzinfo,
            ),
            args=[TRAKT_SOURCE],
            id="trakt-daily",
            name="Trakt daily sync",
            replace_existing=True,
            coalesce=True,
            max_instances=1,
        )
        jobs_added += 1

    if settings.duolingo_username:
        scheduler.add_job(
            _run_scheduled_sync,
            CronTrigger(
                hour=settings.duolingo_sync_hour,
                minute=settings.duolingo_sync_minute,
                timezone=settings.tzinfo,
            ),
            args=[DUOLINGO_SOURCE],
            id="duolingo-daily",
            name="Duolingo daily sync",
            replace_existing=True,
            coalesce=True,
            max_instances=1,
        )
        jobs_added += 1

    if jobs_added == 0:
        logger.warning(
            "Scheduler is enabled but no source username is configured; "
            "no sync jobs were added"
        )

    return scheduler
