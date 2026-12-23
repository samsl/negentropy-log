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

SOURCE = "xiaohongshu"
SITE = ""
CONNECTOR_VERSION = "xiaohongshu/1"
EVENT_KIND = "xiaohongshu.note_published"

TITLE_HEADERS = ("笔记标题", "标题")
PUBLISHED_HEADERS = ("首次发布时间", "发布时间")
METRIC_COLUMNS = {
    "views": ("观看量", "阅读数"),
    "impressions": ("曝光", "曝光量"),
    "cover_click_rate": ("封面点击率",),
    "likes": ("点赞", "点赞数"),
    "comments": ("评论", "评论数"),
    "favorites": ("收藏", "收藏数"),
    "shares": ("分享", "分享数"),
    "follower_gain": ("涨粉", "涨粉数"),
    "avg_view_seconds": ("人均观看时长", "平均观看时长"),
    "danmaku": ("弹幕", "弹幕数"),
}
CHINESE_DATE = re.compile(
    r"(?P<year>\d{4})年(?P<month>\d{1,2})月(?P<day>\d{1,2})日"
    r"(?:\s*(?P<hour>\d{1,2})时(?:(?P<minute>\d{1,2})分)?"
    r"(?:(?P<second>\d{1,2})秒)?)?"
)


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _first_value(row: dict[str, str], *names: str) -> str:
    for name in names:
        value = row.get(name)
        if value is not None and value != "":
            return value.strip()
    return ""


def _rows_as_dicts(rows: list[list[str]]) -> list[dict[str, str]]:
    header_index = None
    header_row: list[str] = []
    for index, row in enumerate(rows):
        cells = {cell.strip().lstrip("\ufeff") for cell in row}
        if any(alias in cells for alias in TITLE_HEADERS) and any(
            alias in cells for alias in PUBLISHED_HEADERS
        ):
            header_index = index
            header_row = row
            break
    if header_index is None:
        raise ConnectorSchemaError(
            "Xiaohongshu XLSX is missing the 笔记标题 / 发布时间 headers"
        )
    headers = [cell.strip().lstrip("\ufeff") for cell in header_row]
    result: list[dict[str, str]] = []
    for row in rows[header_index + 1 :]:
        if not any(cell.strip() for cell in row):
            continue
        item = {
            header: (row[index].strip() if index < len(row) else "")
            for index, header in enumerate(headers)
            if header
        }
        if not _first_value(item, *TITLE_HEADERS) and not _first_value(
            item, *PUBLISHED_HEADERS
        ):
            continue
        result.append(item)
    return result


def _parse_published_at(value: str, tz: ZoneInfo) -> datetime:
    text = value.strip()
    chinese = CHINESE_DATE.fullmatch(text)
    if chinese:
        try:
            parsed = datetime(
                int(chinese.group("year")),
                int(chinese.group("month")),
                int(chinese.group("day")),
                int(chinese.group("hour") or 0),
                int(chinese.group("minute") or 0),
                int(chinese.group("second") or 0),
                tzinfo=tz,
            ).astimezone(UTC)
            return parsed
        except ValueError as exc:
            raise ConnectorSchemaError(
                f"Invalid Xiaohongshu publish time: {value!r}"
            ) from exc
    for format_string in (
        "%Y-%m-%d %H:%M:%S",
        "%Y-%m-%d %H:%M",
        "%Y/%m/%d %H:%M:%S",
        "%Y/%m/%d %H:%M",
        "%Y-%m-%d",
        "%Y/%m/%d",
    ):
        try:
            parsed = datetime.strptime(text, format_string)
            return parsed.replace(tzinfo=tz).astimezone(UTC)
        except ValueError:
            continue
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError as exc:
        raise ConnectorSchemaError(
            f"Unrecognized Xiaohongshu publish time: {value!r}"
        ) from exc
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=tz)
    return parsed.astimezone(UTC)


def _external_key(
    *,
    note_id: str,
    title: str,
    published_at: datetime,
) -> str:
    if note_id:
        material = f"xiaohongshu|id|{note_id}"
    else:
        material = f"xiaohongshu|{title}|{published_at.astimezone(UTC).isoformat()}"
    return hashlib.sha256(material.encode()).hexdigest()


def normalize_xiaohongshu(
    payload: dict[str, Any],
    *,
    fetched_at: datetime,
    tz: ZoneInfo,
) -> list[EventDraft]:
    del fetched_at
    if payload.get("operation") != "xiaohongshu_workbook":
        raise ConnectorSchemaError(
            f"Unknown Xiaohongshu operation: {payload.get('operation')!r}"
        )
    raw_rows = payload.get("rows")
    if not isinstance(raw_rows, list):
        raise ConnectorSchemaError("Xiaohongshu rows must be a list")
    drafts: list[EventDraft] = []
    seen: set[str] = set()
    for raw_row in raw_rows:
        if not isinstance(raw_row, dict):
            raise ConnectorSchemaError("Xiaohongshu row must be an object")
        title = _first_value(raw_row, *TITLE_HEADERS)
        published_raw = _first_value(raw_row, *PUBLISHED_HEADERS)
        if not title or not published_raw:
            raise ConnectorSchemaError(
                "Xiaohongshu row is missing title or publish time"
            )
        published_at = _parse_published_at(published_raw, tz)
        note_id = _first_value(raw_row, "笔记ID", "笔记id")
        external_key = _external_key(
            note_id=note_id,
            title=title,
            published_at=published_at,
        )
        if external_key in seen:
            continue
        seen.add(external_key)
        metrics = {
            key: _first_value(raw_row, *headers)
            for key, headers in METRIC_COLUMNS.items()
        }
        drafts.append(
            EventDraft(
                kind=EVENT_KIND,
                external_key=external_key,
                occurred_at=published_at,
                local_date=published_at.astimezone(tz).date(),
                title=title,
                details={
                    "title_full": title,
                    "content_type": _first_value(
                        raw_row, "体裁", "笔记类型"
                    ),
                    "status": _first_value(raw_row, "审核状态"),
                    "note_id": note_id,
                    "cover_url": _first_value(raw_row, "封面URL", "封面链接"),
                    "updated_at": _first_value(raw_row, "更新时间"),
                    "user_updated_at": _first_value(
                        raw_row, "用户更新时间"
                    ),
                    "metrics": metrics,
                },
            )
        )
    return drafts


class XiaohongshuConnector:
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
            raise ConnectorError(f"Xiaohongshu export not found: {self.path}")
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
                f"Xiaohongshu import expects the creator-center .xlsx export: {self.path}"
            )
        sha256 = self._source_sha256 or _sha256_file(self.path)
        rows = _rows_as_dicts(read_xlsx_rows(self.path))
        if not rows:
            raise ConnectorError("No Xiaohongshu notes found in export")
        payload = {
            "operation": "xiaohongshu_workbook",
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
                    external_key=f"xiaohongshu_workbook:{sha256[:16]}",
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
