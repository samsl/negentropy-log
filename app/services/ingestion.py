from __future__ import annotations

from dataclasses import dataclass
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert as postgresql_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.orm import Session

from app.connectors.base import (
    EventDraft,
    MetricDraft,
    NormalizedDraft,
    Normalizer,
    RawEnvelope,
)
from app.db import utcnow
from app.metrics import get_metric
from app.models import (
    ActivityEvent,
    MetricPoint,
    RawRecord,
    SourceAccount,
)


@dataclass
class IngestCounts:
    raw_new: int = 0
    metrics: int = 0
    events: int = 0

    def as_dict(self) -> dict[str, int]:
        return {
            "raw_new": self.raw_new,
            "metrics_upserted": self.metrics,
            "events_upserted": self.events,
        }


def _insert(session: Session):
    dialect = session.get_bind().dialect.name
    if dialect == "sqlite":
        return sqlite_insert
    if dialect == "postgresql":
        return postgresql_insert
    raise RuntimeError(f"Unsupported database dialect: {dialect}")


def get_or_create_account(
    session: Session,
    *,
    source: str,
    site: str,
    external_id: str,
    display_name: str | None = None,
) -> SourceAccount:
    account = session.scalar(
        select(SourceAccount).where(
            SourceAccount.source == source,
            SourceAccount.site == site,
            SourceAccount.external_id == external_id,
        )
    )
    if account is None:
        account = SourceAccount(
            source=source,
            site=site,
            external_id=external_id,
            display_name=display_name or external_id,
        )
        session.add(account)
        session.flush()
    elif display_name and not account.display_name:
        account.display_name = display_name
        session.flush()
    return account


def _insert_raw(
    session: Session,
    account_id: int,
    envelope: RawEnvelope,
) -> int:
    insert = _insert(session)
    statement = (
        insert(RawRecord)
        .values(
            account_id=account_id,
            external_key=envelope.external_key,
            fetched_at=envelope.fetched_at,
            connector_version=envelope.connector_version,
            payload=envelope.payload,
        )
        .on_conflict_do_nothing(index_elements=["account_id", "external_key"])
    )
    result = session.execute(statement)
    return max(result.rowcount or 0, 0)


def upsert_metric_point(
    session: Session,
    *,
    account_id: int,
    draft: MetricDraft,
) -> None:
    metric = get_metric(draft.metric)
    now = utcnow()
    insert = _insert(session)
    statement = (
        insert(MetricPoint)
        .values(
            account_id=account_id,
            metric=draft.metric,
            local_date=draft.local_date,
            value=float(draft.value),
            unit=metric.unit,
            details=draft.details,
            recorded_at=now,
            updated_at=now,
        )
        .on_conflict_do_update(
            index_elements=["account_id", "metric", "local_date"],
            set_={
                "value": float(draft.value),
                "unit": metric.unit,
                "details": draft.details,
                "updated_at": now,
            },
        )
    )
    session.execute(statement)


def _upsert_event(
    session: Session,
    *,
    account_id: int,
    draft: EventDraft,
) -> None:
    now = utcnow()
    insert = _insert(session)
    statement = (
        insert(ActivityEvent)
        .values(
            account_id=account_id,
            kind=draft.kind,
            external_key=draft.external_key,
            occurred_at=draft.occurred_at,
            local_date=draft.local_date,
            title=draft.title,
            details=draft.details,
            recorded_at=now,
        )
        .on_conflict_do_update(
            index_elements=["account_id", "kind", "external_key"],
            set_={
                "occurred_at": draft.occurred_at,
                "local_date": draft.local_date,
                "title": draft.title,
                "details": draft.details,
                "recorded_at": now,
            },
        )
    )
    session.execute(statement)


def _apply_drafts(
    session: Session,
    *,
    account_id: int,
    drafts: list[NormalizedDraft],
) -> tuple[int, int]:
    metrics = 0
    events = 0
    for draft in drafts:
        if isinstance(draft, MetricDraft):
            upsert_metric_point(session, account_id=account_id, draft=draft)
            metrics += 1
        elif isinstance(draft, EventDraft):
            _upsert_event(session, account_id=account_id, draft=draft)
            events += 1
        else:  # pragma: no cover - defensive guard for future draft types
            raise TypeError(f"Unsupported draft type: {type(draft)!r}")
    return metrics, events


def ingest_envelope(
    session: Session,
    *,
    account_id: int,
    envelope: RawEnvelope,
    normalizer: Normalizer,
    tz: ZoneInfo,
) -> IngestCounts:
    """Persist raw first, then normalize and upsert facts.

    Raw is committed before normalization so a parser failure leaves a replayable
    copy behind. Facts for one envelope are committed atomically.
    """

    raw_new = _insert_raw(session, account_id, envelope)
    session.commit()

    try:
        drafts = normalizer(
            envelope.payload,
            fetched_at=envelope.fetched_at,
            tz=tz,
        )
        metrics, events = _apply_drafts(
            session,
            account_id=account_id,
            drafts=drafts,
        )
        session.commit()
    except Exception:
        session.rollback()
        raise

    return IngestCounts(raw_new=raw_new, metrics=metrics, events=events)


def replay_raw_records(
    session: Session,
    *,
    account_id: int,
    normalizer: Normalizer,
    tz: ZoneInfo,
) -> IngestCounts:
    records = session.scalars(
        select(RawRecord)
        .where(RawRecord.account_id == account_id)
        .order_by(RawRecord.id)
    ).all()
    total = IngestCounts()
    for record in records:
        envelope = RawEnvelope(
            external_key=record.external_key,
            fetched_at=record.fetched_at,
            payload=record.payload,
            connector_version=record.connector_version,
        )
        counts = _apply_drafts(
            session,
            account_id=account_id,
            drafts=normalizer(
                envelope.payload,
                fetched_at=envelope.fetched_at,
                tz=tz,
            ),
        )
        total.metrics += counts[0]
        total.events += counts[1]
    session.commit()
    return total
