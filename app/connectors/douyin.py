from __future__ import annotations

import hashlib
import re
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Self
from zoneinfo import ZoneInfo

from app.connectors.base import (
    ConnectorError,
    ConnectorPullResult,
    ConnectorSchemaError,
    EventDraft,
    RawEnvelope,
)
from app.connectors.xlsx import read_xlsx_rows

SOURCE = "douyin"
SITE = ""
CONNECTOR_VERSION = "douyin/1"
EVENT_KIND = "douyin.video_published"
TITLE_COLUMN = "作品名称"
PUBLISHED_COLUMN = "发布时间"
METRIC_COLUMNS = {
    "播放量": "views",
    "完播率": "completion_rate",
    "5s完播率": "five_second_completion_rate",
    "封面点击率": "cover_click_rate",
    "2s跳出率": "two_second_bounce_rate",
    "平均播放时长": "avg_play_seconds",
    "点赞量": "likes",
    "分享量": "shares",
    "评论量": "comments",
    "收藏量": "favorites",
    "主页访问量": "profile_visits",
    "粉丝增量": "follower_gain",
}


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _rows_as_dicts(rows: list[list[str]]) -> list[dict[str, str]]:
    header_index = next(
        (
            index
            for index, row in enumerate(rows)
            if TITLE_COLUMN in {cell.strip() for cell in row}
            and PUBLISHED_COLUMN in {cell.strip() for cell in row}
        ),
        None,
    )
    if header_index is None:
        raise ConnectorSchemaError(
            "Douyin XLSX is missing the 作品名称 / 发布时间 headers"
        )
    headers = [cell.strip().lstrip("\ufeff") for cell in rows[header_index]]
    result: list[dict[str, str]] = []
    for row in rows[header_index + 1 :]:
        if not any(cell.strip() for cell in row):
            continue
        item = {
            header: (row[index].strip() if index < len(row) else "")
            for index, header in enumerate(headers)
            if header
        }
        if not item.get(TITLE_COLUMN) and not item.get(PUBLISHED_COLUMN):
            continue
        result.append(item)
    return result


def _parse_published_at(value: str, tz: ZoneInfo) -> datetime:
    text = value.strip()
    parsed: datetime | None = None
    for format_string in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M"):
        try:
            parsed = datetime.strptime(text, format_string)
            break
        except ValueError:
            continue
    if parsed is None:
        try:
            parsed = datetime.fromisoformat(text)
        except ValueError as exc:
            raise ConnectorSchemaError(
                f"Unrecognized Douyin publish time: {value!r}"
            ) from exc
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=tz)
    return parsed.astimezone(UTC)


def _short_title(value: str) -> str:
    first_line = next(
        (line.strip() for line in value.splitlines() if line.strip()),
        "",
    )
    compact = re.sub(r"\s+", " ", first_line)
    if len(compact) > 80:
        return compact[:79].rstrip() + "…"
    return compact or "抖音视频"


def _video_external_key(published_at: datetime) -> str:
    return hashlib.sha256(
        f"douyin|{published_at.astimezone(UTC).isoformat()}".encode()
    ).hexdigest()


def normalize_douyin(
    payload: dict[str, Any],
    *,
    fetched_at: datetime,
    tz: ZoneInfo,
) -> list[EventDraft]:
    del fetched_at
    operation = payload.get("operation")
    if operation != "douyin_workbook":
        raise ConnectorSchemaError(
            f"Unknown Douyin operation: {operation!r}"
        )
    raw_rows = payload.get("rows")
    if not isinstance(raw_rows, list):
        raise ConnectorSchemaError("Douyin rows must be a list")
    drafts: list[EventDraft] = []
    seen: set[str] = set()
    for raw_row in raw_rows:
        if not isinstance(raw_row, dict):
            raise ConnectorSchemaError("Douyin row must be an object")
        title_full = str(raw_row.get(TITLE_COLUMN) or "").strip()
        published_raw = str(raw_row.get(PUBLISHED_COLUMN) or "").strip()
        if not title_full or not published_raw:
            raise ConnectorSchemaError(
                "Douyin row is missing 作品名称 or 发布时间"
            )
        published_at = _parse_published_at(published_raw, tz)
        external_key = _video_external_key(published_at)
        if external_key in seen:
            continue
        seen.add(external_key)
        metrics = {
            label: raw_row.get(column, "")
            for column, label in METRIC_COLUMNS.items()
        }
        drafts.append(
            EventDraft(
                kind=EVENT_KIND,
                external_key=external_key,
                occurred_at=published_at,
                local_date=published_at.astimezone(tz).date(),
                title=_short_title(title_full),
                details={
                    "title_full": title_full,
                    "content_type": raw_row.get("体裁", ""),
                    "status": raw_row.get("审核状态", ""),
                    "metrics": metrics,
                },
            )
        )
    return drafts


class DouyinConnector:
    source = SOURCE
    site = SITE
    connector_version = CONNECTOR_VERSION

    def __init__(
        self,
        path: str | Path,
        *,
        timezone: str = "Asia/Shanghai",
        source_sha256: str | None = None,
        archive_path: str | Path | None = None,
    ) -> None:
        self.path = Path(path).expanduser()
        if not self.path.is_file():
            raise ConnectorError(f"Douyin export not found: {self.path}")
        self.tz = ZoneInfo(timezone)
        self._source_sha256 = source_sha256
        self._archive_path = str(archive_path) if archive_path else None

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
        if self.path.suffix.lower() != ".xlsx":
            raise ConnectorError(
                f"Douyin import expects the creator-center .xlsx export: {self.path}"
            )
        sha256 = self._source_sha256 or _sha256_file(self.path)
        rows = _rows_as_dicts(read_xlsx_rows(self.path))
        if not rows:
            raise ConnectorError("No Douyin videos found in export")
        payload = {
            "operation": "douyin_workbook",
            "source_file": self.path.name,
            "source_sha256": sha256,
            "rows": rows,
        }
        meta: dict[str, Any] = {
            "source_file": self.path.name,
            "source_sha256": sha256,
            "rows": len(rows),
        }
        if self._archive_path:
            meta["archive_path"] = self._archive_path
        return ConnectorPullResult(
            envelopes=[
                RawEnvelope(
                    external_key=f"douyin_workbook:{sha256[:16]}",
                    fetched_at=at,
                    payload=payload,
                    connector_version=self.connector_version,
                )
            ],
            meta=meta,
        )

    def close(self) -> None:
        return None

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *_exc: object) -> None:
        self.close()
