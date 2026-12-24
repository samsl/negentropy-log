from __future__ import annotations

import logging
import threading
from dataclasses import dataclass
from datetime import datetime
from typing import Any
from zoneinfo import ZoneInfo

from sqlalchemy.orm import Session

from app.config import Settings, get_settings
from app.connectors import (
    APPLE_HEALTH_SOURCE,
    DOUBAN_SOURCE,
    DSH_SOURCE,
    DUOLINGO_SOURCE,
    LEETCODE_SOURCE,
    PSN_SOURCE,
    TRAKT_SOURCE,
    Connector,
    DoubanConnector,
    DshUsageConnector,
    DuolingoConnector,
    LeetCodeCNConnector,
    PSNConnector,
    TraktConnector,
    get_normalizer,
)
from app.db import utcnow
from app.models import SourceAccount, SyncRun
from app.services.derived import get_postprocessor
from app.services.ingestion import (
    get_or_create_account,
    ingest_envelope,
)
from app.services.obsidian_export import export_obsidian_dashboard

logger = logging.getLogger(__name__)

_sync_lock = threading.Lock()


class SyncConfigError(ValueError):
    pass


class UnsupportedSourceError(ValueError):
    pass


class SyncOptionError(ValueError):
    pass


@dataclass(frozen=True)
class SyncOutcome:
    run_id: int
    account_id: int
    status: str
    counts: dict[str, Any]


class _SyncFailure(Exception):
    pass


def _run_counts() -> dict[str, Any]:
    return {
        "envelopes": 0,
        "raw_new": 0,
        "metrics_upserted": 0,
        "events_upserted": 0,
    }


def _mark_failure(
    session: Session,
    *,
    run_id: int,
    counts: dict[str, Any],
    error: Exception,
) -> None:
    session.rollback()
    run = session.get(SyncRun, run_id)
    if run is None:
        return
    run.status = "failed"
    run.finished_at = utcnow()
    run.error = f"{type(error).__name__}: {error}"[:2000]
    run.counts = counts
    session.commit()


def sync_connector(
    session: Session,
    *,
    connector: Connector,
    external_id: str,
    display_name: str | None = None,
    triggered_by: str = "cli",
    timezone_name: str = "Asia/Shanghai",
    all_years: bool = False,
    fetched_at: datetime | None = None,
) -> SyncOutcome:
    """Run one connector sync and record its audit row.

    The session is expected to use ``expire_on_commit=False``. The caller owns
    the session lifetime; failures are marked on the sync run and then re-raised.
    The connector is closed after its pull phase.
    """

    external_id = external_id.strip()
    if not external_id:
        raise ValueError("sync account identifier is not configured")
    if fetched_at is not None and fetched_at.tzinfo is None:
        raise ValueError("fetched_at must be timezone-aware")

    with _sync_lock:
        tz = ZoneInfo(timezone_name)
        account = get_or_create_account(
            session,
            source=connector.source,
            site=connector.site,
            external_id=external_id,
            display_name=display_name or external_id,
        )
        session.commit()

        run = SyncRun(
            account_id=account.id,
            triggered_by=triggered_by,
            status="running",
        )
        session.add(run)
        session.commit()
        run_id = run.id
        account_id = account.id
        counts = _run_counts()

        logger.info(
            "Starting %s sync: user=%s run=%s all_years=%s trigger=%s",
            connector.source,
            external_id,
            run_id,
            all_years,
            triggered_by,
        )

        try:
            try:
                pull_result = connector.pull(
                    all_years=all_years,
                    fetched_at=fetched_at,
                )
            finally:
                connector.close()

            meta = dict(pull_result.meta or {})
            counts["envelopes"] = len(pull_result.envelopes)
            counts.update(meta)

            normalizer = get_normalizer(connector.source, connector.site)
            for envelope in pull_result.envelopes:
                result = ingest_envelope(
                    session,
                    account_id=account_id,
                    envelope=envelope,
                    normalizer=normalizer,
                    tz=tz,
                )
                counts["raw_new"] += result.raw_new
                counts["metrics_upserted"] += result.metrics
                counts["events_upserted"] += result.events

            postprocessor = get_postprocessor(connector.source)
            if postprocessor is not None:
                counts["derived_metrics_upserted"] = postprocessor(
                    session,
                    account_id,
                )

            finished_at = utcnow()
            run = session.get(SyncRun, run_id)
            if run is None:
                raise _SyncFailure("sync run disappeared")
            run.status = "success"
            run.finished_at = finished_at
            run.counts = counts

            account = session.get(SourceAccount, account_id)
            if account is not None:
                state = dict(account.state or {})
                state.update(meta)
                state.update(
                    {
                        "last_success_at": finished_at.isoformat(),
                        "last_sync_run_id": run_id,
                    }
                )
                account.state = state
            session.commit()

            logger.info(
                "%s sync succeeded: user=%s run=%s counts=%s",
                connector.source,
                external_id,
                run_id,
                counts,
            )
            return SyncOutcome(
                run_id=run_id,
                account_id=account_id,
                status="success",
                counts=counts,
            )
        except Exception as exc:
            logger.exception(
                "%s sync failed: user=%s run=%s",
                connector.source,
                external_id,
                run_id,
            )
            _mark_failure(
                session,
                run_id=run_id,
                counts=counts,
                error=exc,
            )
            raise


def sync_leetcode_cn(
    session: Session,
    *,
    username: str,
    session_cookie: str | None = None,
    csrf_token: str | None = None,
    all_years: bool = False,
    triggered_by: str = "cli",
    timezone_name: str = "Asia/Shanghai",
    timeout: float = 15.0,
    connector: Connector | None = None,
    fetched_at: datetime | None = None,
) -> SyncOutcome:
    username = username.strip()
    if not username:
        raise ValueError("LeetCode CN username is not configured")
    active_connector = connector or LeetCodeCNConnector(
        username,
        session=session_cookie,
        csrf_token=csrf_token,
        timezone=timezone_name,
        timeout=timeout,
    )
    return sync_connector(
        session,
        connector=active_connector,
        external_id=username,
        display_name=username,
        triggered_by=triggered_by,
        timezone_name=timezone_name,
        all_years=all_years,
        fetched_at=fetched_at,
    )


def sync_duolingo(
    session: Session,
    *,
    username: str,
    jwt: str | None = None,
    triggered_by: str = "cli",
    timezone_name: str = "Asia/Shanghai",
    timeout: float = 15.0,
    connector: Connector | None = None,
    fetched_at: datetime | None = None,
) -> SyncOutcome:
    username = username.strip()
    if not username:
        raise ValueError("Duolingo username is not configured")
    active_connector = connector or DuolingoConnector(
        username,
        jwt=jwt,
        timezone=timezone_name,
        timeout=timeout,
    )
    return sync_connector(
        session,
        connector=active_connector,
        external_id=username,
        display_name=username,
        triggered_by=triggered_by,
        timezone_name=timezone_name,
        all_years=False,
        fetched_at=fetched_at,
    )


def _maybe_export_obsidian_dashboard(
    session: Session,
    settings: Settings,
) -> None:
    path = (settings.obsidian_dashboard_path or "").strip()
    if not path:
        return
    try:
        now = datetime.now(settings.tzinfo)
        export_obsidian_dashboard(
            session,
            path=path,
            year=now.year,
            generated_at=now,
        )
    except Exception:
        logger.exception("Obsidian dashboard export failed")


def sync_source(
    session: Session,
    *,
    source: str,
    username: str | None = None,
    all_years: bool = False,
    triggered_by: str = "cli",
    settings: Settings | None = None,
    connector: Connector | None = None,
    fetched_at: datetime | None = None,
) -> SyncOutcome:
    settings = settings or get_settings()

    if source == APPLE_HEALTH_SOURCE:
        raise SyncOptionError(
            "Apple Health 通过 export.zip 导入："
            "python -m app.cli import apple_health <path>"
        )

    if source == LEETCODE_SOURCE:
        resolved = (username or settings.leetcode_cn_username or "").strip()
        if not resolved:
            raise SyncConfigError("LEETCODE_CN_USERNAME is not configured")
        active_connector = connector or LeetCodeCNConnector(
            resolved,
            session=settings.leetcode_cn_session,
            csrf_token=settings.leetcode_cn_csrf_token,
            timezone=settings.timezone,
            timeout=settings.leetcode_cn_timeout,
        )
        outcome = sync_connector(
            session,
            connector=active_connector,
            external_id=resolved,
            display_name=resolved,
            triggered_by=triggered_by,
            timezone_name=settings.timezone,
            all_years=all_years,
            fetched_at=fetched_at,
        )
        _maybe_export_obsidian_dashboard(session, settings)
        return outcome

    if source == TRAKT_SOURCE:
        client_id = (settings.trakt_client_id or "").strip()
        if not client_id:
            raise SyncConfigError("TRAKT_CLIENT_ID is not configured")
        active_connector = connector or TraktConnector(
            client_id,
            client_secret=settings.trakt_client_secret,
            timeout=20.0,
        )
        outcome = sync_connector(
            session,
            connector=active_connector,
            external_id="trakt",
            display_name="Trakt",
            triggered_by=triggered_by,
            timezone_name=settings.timezone,
            fetched_at=fetched_at,
        )
        _maybe_export_obsidian_dashboard(session, settings)
        return outcome

    if source == DSH_SOURCE:
        if all_years:
            raise SyncOptionError("all_years is only supported for leetcode")
        active_connector = connector or DshUsageConnector(
            timezone=settings.timezone,
        )
        outcome = sync_connector(
            session,
            connector=active_connector,
            external_id="local",
            display_name="DSH",
            triggered_by=triggered_by,
            timezone_name=settings.timezone,
            all_years=False,
            fetched_at=fetched_at,
        )
        _maybe_export_obsidian_dashboard(session, settings)
        return outcome

    if source == DOUBAN_SOURCE:
        if all_years:
            raise SyncOptionError("all_years is only supported for leetcode")
        user_id = (username or settings.douban_user_id or "").strip()
        if not user_id:
            raise SyncConfigError("DOUBAN_USER_ID is not configured")
        active_connector = connector or DoubanConnector(
            user_id,
            cookie=settings.douban_cookie,
        )
        outcome = sync_connector(
            session,
            connector=active_connector,
            external_id=user_id,
            display_name="豆瓣",
            triggered_by=triggered_by,
            timezone_name=settings.timezone,
            all_years=False,
            fetched_at=fetched_at,
        )
        _maybe_export_obsidian_dashboard(session, settings)
        return outcome

    if source == PSN_SOURCE:
        if all_years:
            raise SyncOptionError("all_years is only supported for leetcode")
        npsso = (settings.psn_npsso or "").strip()
        if not npsso:
            raise SyncConfigError("PSN_NPSSO is not configured")
        active_connector = connector or PSNConnector(npsso)
        outcome = sync_connector(
            session,
            connector=active_connector,
            external_id="local",
            display_name="PlayStation",
            triggered_by=triggered_by,
            timezone_name=settings.timezone,
            all_years=False,
            fetched_at=fetched_at,
        )
        _maybe_export_obsidian_dashboard(session, settings)
        return outcome

    if source == DUOLINGO_SOURCE:
        if all_years:
            raise SyncOptionError("all_years is only supported for leetcode")
        resolved = (username or settings.duolingo_username or "").strip()
        if not resolved:
            raise SyncConfigError("DUOLINGO_USERNAME is not configured")
        active_connector = connector or DuolingoConnector(
            resolved,
            jwt=settings.duolingo_jwt,
            timezone=settings.timezone,
            timeout=settings.duolingo_timeout,
        )
        outcome = sync_connector(
            session,
            connector=active_connector,
            external_id=resolved,
            display_name=resolved,
            triggered_by=triggered_by,
            timezone_name=settings.timezone,
            all_years=False,
            fetched_at=fetched_at,
        )
        _maybe_export_obsidian_dashboard(session, settings)
        return outcome

    raise UnsupportedSourceError(f"Unsupported source: {source}")
