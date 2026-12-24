from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path
from xml.sax.saxutils import escape
from zipfile import ZIP_DEFLATED, ZipFile

from sqlalchemy import select

from app.config import Settings
from app.connectors import XiaohongshuConnector
from app.connectors.xiaohongshu import normalize_xiaohongshu
from app.models import ActivityEvent, SourceAccount
from app.services.xiaohongshu_import import import_xiaohongshu

HEADERS = [
    "笔记标题",
    "首次发布时间",
    "体裁",
    "观看量",
    "曝光",
    "封面点击率",
    "点赞",
    "评论",
    "收藏",
    "分享",
    "涨粉",
    "人均观看时长",
    "弹幕",
]


def _column_name(index: int) -> str:
    name = ""
    while index > 0:
        index, remainder = divmod(index - 1, 26)
        name = chr(ord("A") + remainder) + name
    return name


def _write_xiaohongshu_xlsx(path: Path, rows: list[list[str]]) -> None:
    all_rows = [["最多导出排序后前 1000 条笔记"], HEADERS, *rows]
    row_xml = []
    for row_index, row in enumerate(all_rows, start=1):
        cells = []
        for column_index, value in enumerate(row, start=1):
            reference = f"{_column_name(column_index)}{row_index}"
            cells.append(
                f'<c r="{reference}" t="inlineStr"><is><t>{escape(value)}</t></is></c>'
            )
        row_xml.append(f'<row r="{row_index}">{"".join(cells)}</row>')
    sheet_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
        f'<sheetData>{"".join(row_xml)}</sheetData>'
        "</worksheet>"
    )
    with ZipFile(path, "w", ZIP_DEFLATED) as archive:
        archive.writestr("xl/worksheets/sheet1.xml", sheet_xml)


def _workbook(tmp_path: Path) -> Path:
    path = tmp_path / "笔记列表明细表.xlsx"
    _write_xiaohongshu_xlsx(
        path,
        [
            [
                "测试笔记一",
                "2026年12月20日22时26分25秒",
                "视频",
                "1234",
                "5678",
                "0.05",
                "12",
                "3",
                "4",
                "5",
                "6",
                "8.5",
                "7",
            ],
            [
                "测试笔记二",
                "2026-12-21 09:15:00",
                "图文",
                "300",
                "900",
                "5.00%",
                "1",
                "0",
                "2",
                "0",
                "0",
                "0",
                "0",
            ],
        ],
    )
    return path


def test_connector_parses_xiaohongshu_workbook(tmp_path: Path) -> None:
    with XiaohongshuConnector(
        _workbook(tmp_path), timezone="Asia/Shanghai"
    ) as connector:
        result = connector.pull(fetched_at=datetime(2026, 12, 23, 10, 0, tzinfo=UTC))
        drafts = normalize_xiaohongshu(
            result.envelopes[0].payload,
            fetched_at=result.envelopes[0].fetched_at,
            tz=connector.tz,
        )

    assert result.meta["rows"] == 2
    assert len(drafts) == 2
    assert drafts[0].kind == "xiaohongshu.note_published"
    assert drafts[0].occurred_at == datetime(
        2026, 12, 20, 14, 26, 25, tzinfo=UTC
    )
    assert drafts[0].local_date.isoformat() == "2026-12-20"
    assert drafts[0].title == "测试笔记一"
    assert drafts[0].details["content_type"] == "视频"
    assert drafts[0].details["metrics"]["views"] == "1234"
    assert drafts[0].details["metrics"]["follower_gain"] == "6"
    assert drafts[1].details["metrics"]["views"] == "300"
    assert drafts[0].external_key != drafts[1].external_key


def test_import_xiaohongshu_is_idempotent_and_archives(
    session_factory,
    tmp_path: Path,
) -> None:
    workbook = _workbook(tmp_path)
    archive = tmp_path / "archive"
    settings = Settings(
        obsidian_dashboard_path=str(tmp_path / "dashboard.json"),
        apple_health_ingest_token="",
        scheduler_enabled=False,
    )

    with session_factory() as session:
        first = import_xiaohongshu(
            session,
            path=workbook,
            archive_dir=archive,
            settings=settings,
        )
        assert first.counts["events_upserted"] == 2
        assert first.counts["raw_new"] == 1
        second = import_xiaohongshu(
            session,
            path=workbook,
            archive_dir=archive,
            settings=settings,
        )
        assert second.counts["events_upserted"] == 2
        assert second.counts["raw_new"] == 0
        events = session.scalars(
            select(ActivityEvent).where(
                ActivityEvent.kind == "xiaohongshu.note_published"
            )
        ).all()
        assert len(events) == 2
        assert any(archive.glob("*.xlsx"))
        account = session.scalar(
            select(SourceAccount).where(SourceAccount.source == "xiaohongshu")
        )
        assert account is not None
        assert account.display_name == "小红书"

    dashboard = json.loads(
        (tmp_path / "dashboard.json").read_text(encoding="utf-8")
    )
    assert dashboard["version"] == 13
