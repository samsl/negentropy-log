from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path
from xml.sax.saxutils import escape
from zipfile import ZIP_DEFLATED, ZipFile

from sqlalchemy import select

from app.config import Settings
from app.connectors import DouyinConnector
from app.connectors.douyin import normalize_douyin
from app.models import ActivityEvent, SourceAccount
from app.services.douyin_import import import_douyin

HEADERS = [
    "作品名称",
    "发布时间",
    "体裁",
    "审核状态",
    "播放量",
    "点赞量",
]


def _column_name(index: int) -> str:
    name = ""
    while index > 0:
        index, remainder = divmod(index - 1, 26)
        name = chr(ord("A") + remainder) + name
    return name


def _write_douyin_xlsx(path: Path, rows: list[list[str]]) -> None:
    all_rows = [HEADERS, *rows]
    shared: list[str] = []
    indexes: dict[str, int] = {}
    for row in all_rows:
        for value in row:
            if value not in indexes:
                indexes[value] = len(shared)
                shared.append(value)
    shared_xml = "".join(
        f"<si><t>{escape(value)}</t></si>" for value in shared
    )
    row_xml = []
    for row_index, row in enumerate(all_rows, start=1):
        cells = []
        for column_index, value in enumerate(row, start=1):
            reference = f"{_column_name(column_index)}{row_index}"
            cells.append(
                f'<c r="{reference}" t="s"><v>{indexes[value]}</v></c>'
            )
        row_xml.append(f'<row r="{row_index}">{"".join(cells)}</row>')
    sheet_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
        f'<sheetData>{"".join(row_xml)}</sheetData>'
        "</worksheet>"
    )
    with ZipFile(path, "w", ZIP_DEFLATED) as archive:
        archive.writestr(
            "[Content_Types].xml",
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
            '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
            '<Default Extension="xml" ContentType="application/xml"/>'
            '<Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>'
            '<Override PartName="/xl/worksheets/sheet1.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>'
            '<Override PartName="/xl/sharedStrings.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sharedStrings+xml"/>'
            "</Types>",
        )
        archive.writestr(
            "_rels/.rels",
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="xl/workbook.xml"/>'
            "</Relationships>",
        )
        archive.writestr(
            "xl/workbook.xml",
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
            'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">'
            '<sheets><sheet name="Sheet1" sheetId="1" r:id="rId1"/></sheets>'
            "</workbook>",
        )
        archive.writestr(
            "xl/_rels/workbook.xml.rels",
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="worksheets/sheet1.xml"/>'
            '<Relationship Id="rId2" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/sharedStrings" Target="sharedStrings.xml"/>'
            "</Relationships>",
        )
        archive.writestr(
            "xl/sharedStrings.xml",
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<sst xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
            f'count="{len(all_rows) * len(HEADERS)}" uniqueCount="{len(shared)}">'
            f"{shared_xml}</sst>",
        )
        archive.writestr("xl/worksheets/sheet1.xml", sheet_xml)


def _workbook(tmp_path: Path) -> Path:
    path = tmp_path / "作品列表导出.xlsx"
    _write_douyin_xlsx(
        path,
        [
            ["测试视频一 #数学\n第二行", "2026-09-30 22:10:03", "1min-视频", "公开", "100", "10"],
            ["测试视频二", "2026-10-01 08:00:00", "1min-视频", "公开", "200", "20"],
            ["测试视频三", "2026-10-01 20:00:00", "1min-视频", "自见", "0", "0"],
        ],
    )
    return path


def test_connector_parses_douyin_workbook(tmp_path: Path) -> None:
    with DouyinConnector(_workbook(tmp_path), timezone="Asia/Shanghai") as connector:
        result = connector.pull(fetched_at=datetime(2026, 12, 23, 10, 0, tzinfo=UTC))

    assert result.meta["rows"] == 3
    assert len(result.envelopes) == 1
    drafts = normalize_douyin(
        result.envelopes[0].payload,
        fetched_at=result.envelopes[0].fetched_at,
        tz=connector.tz,
    )
    assert len(drafts) == 3
    assert drafts[0].kind == "douyin.video_published"
    assert drafts[0].occurred_at == datetime(2026, 9, 30, 14, 10, 3, tzinfo=UTC)
    assert drafts[0].local_date.isoformat() == "2026-09-30"
    assert drafts[0].title == "测试视频一 #数学"
    assert drafts[0].details["status"] == "公开"
    assert drafts[2].details["status"] == "自见"
    assert drafts[0].external_key != drafts[1].external_key


def test_import_douyin_is_idempotent_and_exports_creation(
    session_factory,
    tmp_path: Path,
) -> None:
    workbook = _workbook(tmp_path)
    archive = tmp_path / "archive"
    dashboard_path = tmp_path / "dashboard.json"
    settings = Settings(
        obsidian_dashboard_path=str(dashboard_path),
        apple_health_ingest_token="",
        scheduler_enabled=False,
    )

    with session_factory() as session:
        first = import_douyin(
            session,
            path=workbook,
            archive_dir=archive,
            settings=settings,
        )
        assert first.counts["events_upserted"] == 3
        assert first.counts["raw_new"] == 1
        second = import_douyin(
            session,
            path=workbook,
            archive_dir=archive,
            settings=settings,
        )
        assert second.counts["events_upserted"] == 3
        assert second.counts["raw_new"] == 0
        events = session.scalars(
            select(ActivityEvent).where(
                ActivityEvent.kind == "douyin.video_published"
            )
        ).all()
        assert len(events) == 3
        assert any(archive.glob("*.xlsx"))
        account = session.scalar(
            select(SourceAccount).where(SourceAccount.source == "douyin")
        )
        assert account is not None
        assert account.display_name == "抖音"

    dashboard = json.loads(dashboard_path.read_text(encoding="utf-8"))
    creation = dashboard["creation"]["sources"][0]
    assert creation["total"] == 3
    assert creation["active_days"] == 2
    assert creation["total_views"] == 300
    day = next(item for item in creation["days"] if item["date"] == "2026-10-01")
    assert day["value"] == 200
    assert day["upload_count"] == 2
    assert day["videos"][0]["title"] == "测试视频二"
    assert day["videos"][0]["views"] == 200
    assert day["videos"][1]["status"] == "自见"
    assert day["videos"][1]["views"] == 0
