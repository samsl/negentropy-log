from __future__ import annotations

import hashlib
import json
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any, Self
from zoneinfo import ZoneInfo

import zstandard

from app.connectors.base import (
    ConnectorError,
    ConnectorPullResult,
    ConnectorSchemaError,
    MetricDraft,
    RawEnvelope,
)

SOURCE = "dsh"
SITE = ""
CONNECTOR_VERSION = "dsh/1"
USAGE_OPERATION = "dsh_token_usage"
METRIC = "dsh.tokens_daily"


def _default_sessions_dir() -> Path:
    return Path.home() / ".dsh" / "sessions"


def _parse_event_time(value: Any) -> datetime | None:
    if not isinstance(value, (int, float)):
        return None
    return datetime.fromtimestamp(value / 1000, tz=UTC)


def _sum_day() -> dict[str, int]:
    return {
        "total_tokens": 0,
        "uncached_input_tokens": 0,
        "output_tokens": 0,
        "cache_read_tokens": 0,
        "cache_write_tokens": 0,
        "usage_events": 0,
    }


def _aggregate_sessions(
    sessions_dir: Path,
    *,
    tz: ZoneInfo,
) -> tuple[list[dict[str, Any]], dict[str, int]]:
    if not sessions_dir.is_dir():
        raise ConnectorError(f"DSH sessions directory not found: {sessions_dir}")
    files = sorted(
        sessions_dir.rglob("session.v*.jsonl.zstd"),
        key=lambda path: str(path),
    )
    days: dict[date, dict[str, int]] = {}
    skipped_files = 0
    usage_events = 0
    for file_path in files:
        try:
            with file_path.open("rb") as stream:
                raw = zstandard.ZstdDecompressor().stream_reader(
                    stream,
                    read_across_frames=True,
                ).read().decode("utf-8")
        except (OSError, zstandard.ZstdError):
            skipped_files += 1
            continue
        for line in raw.splitlines():
            if not line.strip():
                continue
            try:
                event = json.loads(line)
            except json.JSONDecodeError:
                continue
            if event.get("type") != "assistant/message":
                continue
            data = event.get("data")
            usage = data.get("usage") if isinstance(data, dict) else None
            if not isinstance(usage, dict):
                continue
            event_time = _parse_event_time(event.get("time"))
            if event_time is None:
                continue
            total = usage.get("totalTokens")
            if total is None:
                total = sum(
                    int(usage.get(key) or 0)
                    for key in (
                        "inputTokens",
                        "outputTokens",
                        "cacheReadTokens",
                        "cacheWriteTokens",
                    )
                )
            try:
                total = int(total)
            except (TypeError, ValueError):
                continue
            if total <= 0:
                continue
            local_day = event_time.astimezone(tz).date()
            bucket = days.setdefault(local_day, _sum_day())
            bucket["total_tokens"] += total
            bucket["uncached_input_tokens"] += int(
                usage.get("inputTokens") or 0
            )
            bucket["output_tokens"] += int(usage.get("outputTokens") or 0)
            bucket["cache_read_tokens"] += int(
                usage.get("cacheReadTokens") or 0
            )
            bucket["cache_write_tokens"] += int(
                usage.get("cacheWriteTokens") or 0
            )
            bucket["usage_events"] += 1
            usage_events += 1
    rows = [
        {"date": day.isoformat(), **days[day]}
        for day in sorted(days)
    ]
    meta = {
        "sessions_dir": str(sessions_dir),
        "session_files": len(files),
        "skipped_files": skipped_files,
        "usage_events": usage_events,
        "days": len(rows),
    }
    return rows, meta


def normalize_dsh(
    payload: dict[str, Any],
    *,
    fetched_at: datetime,
    tz: ZoneInfo,
) -> list[MetricDraft]:
    del fetched_at
    if payload.get("operation") != USAGE_OPERATION:
        raise ConnectorSchemaError(
            f"Unknown DSH operation: {payload.get('operation')!r}"
        )
    rows = payload.get("rows")
    if not isinstance(rows, list):
        raise ConnectorSchemaError("DSH usage rows must be a list")
    drafts: list[MetricDraft] = []
    for row in rows:
        if not isinstance(row, dict):
            raise ConnectorSchemaError("DSH usage row must be an object")
        raw_date = row.get("date")
        if not isinstance(raw_date, str):
            raise ConnectorSchemaError("DSH usage row is missing date")
        try:
            local_date = date.fromisoformat(raw_date)
        except ValueError as exc:
            raise ConnectorSchemaError(
                f"Invalid DSH usage date: {raw_date!r}"
            ) from exc
        try:
            total = int(row.get("total_tokens") or 0)
        except (TypeError, ValueError) as exc:
            raise ConnectorSchemaError("Invalid DSH token total") from exc
        drafts.append(
            MetricDraft(
                metric=METRIC,
                local_date=local_date,
                value=float(total),
                details={
                    "total_tokens": total,
                    "uncached_input_tokens": int(
                        row.get("uncached_input_tokens") or 0
                    ),
                    "output_tokens": int(row.get("output_tokens") or 0),
                    "cache_read_tokens": int(
                        row.get("cache_read_tokens") or 0
                    ),
                    "cache_write_tokens": int(
                        row.get("cache_write_tokens") or 0
                    ),
                    "usage_events": int(row.get("usage_events") or 0),
                },
            )
        )
    return drafts


class DshUsageConnector:
    source = SOURCE
    site = SITE
    connector_version = CONNECTOR_VERSION

    def __init__(
        self,
        *,
        sessions_dir: str | Path | None = None,
        timezone: str = "Asia/Shanghai",
    ) -> None:
        self.sessions_dir = (
            Path(sessions_dir).expanduser()
            if sessions_dir is not None
            else _default_sessions_dir()
        )
        self.tz = ZoneInfo(timezone)

    def pull(
        self,
        *,
        all_years: bool = False,
        fetched_at: datetime | None = None,
    ) -> ConnectorPullResult:
        del all_years
        at = fetched_at or datetime.now(UTC)
        if at.tzinfo is None:
            raise ValueError("fetched_at must be timezone-aware")
        rows, meta = _aggregate_sessions(self.sessions_dir, tz=self.tz)
        if not rows:
            raise ConnectorError("No DSH token usage found in session logs")
        digest = hashlib.sha256(
            json.dumps(
                rows,
                sort_keys=True,
                ensure_ascii=False,
                separators=(",", ":"),
            ).encode()
        ).hexdigest()
        payload = {
            "operation": USAGE_OPERATION,
            "rows": rows,
        }
        return ConnectorPullResult(
            envelopes=[
                RawEnvelope(
                    external_key=f"dsh_token_usage:{digest[:16]}",
                    fetched_at=at,
                    payload=payload,
                    connector_version=self.connector_version,
                )
            ],
            meta={**meta, "source_digest": digest},
        )

    def close(self) -> None:
        return None

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *_exc: object) -> None:
        self.close()
