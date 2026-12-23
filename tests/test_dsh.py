from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import zstandard

from app.connectors import DSH_SOURCE, get_normalizer
from app.connectors.dsh import DshUsageConnector

TZ = ZoneInfo("Asia/Shanghai")


def _session_file(tmp_path: Path) -> Path:
    events = [
        {"type": "session", "version": 4, "id": "test-session"},
        {
            "type": "assistant/message",
            "time": 1797957000000,
            "data": {
                "usage": {
                    "inputTokens": 100,
                    "outputTokens": 20,
                    "cacheReadTokens": 30,
                    "cacheWriteTokens": 0,
                    "totalTokens": 150,
                }
            },
        },
        {
            "type": "assistant/message",
            "time": 1797987600000,
            "data": {
                "usage": {
                    "inputTokens": 50,
                    "outputTokens": 10,
                    "totalTokens": 60,
                }
            },
        },
        {
            "type": "assistant/attempt",
            "time": 1797900000000,
            "data": {
                "usage": {
                    "inputTokens": 999,
                    "outputTokens": 0,
                    "totalTokens": 999,
                }
            },
        },
        {
            "type": "assistant/message",
            "time": 1797818400000,
            "data": {
                "usage": {
                    "inputTokens": 5,
                    "outputTokens": 5,
                    "totalTokens": 10,
                }
            },
        },
    ]
    raw = "\n".join(json.dumps(event) for event in events).encode()
    path = tmp_path / "session.v4.jsonl.zstd"
    path.write_bytes(zstandard.ZstdCompressor().compress(raw))
    return path


def test_dsh_usage_connector_aggregates_daily_tokens(tmp_path: Path) -> None:
    _session_file(tmp_path)
    connector = DshUsageConnector(sessions_dir=tmp_path, timezone="Asia/Shanghai")
    result = connector.pull(fetched_at=datetime.now().astimezone())
    normalizer = get_normalizer(DSH_SOURCE)
    drafts = normalizer(
        result.envelopes[0].payload,
        fetched_at=result.envelopes[0].fetched_at,
        tz=TZ,
    )

    assert result.meta["session_files"] == 1
    assert result.meta["usage_events"] == 3
    by_date = {draft.local_date.isoformat(): draft for draft in drafts}
    assert set(by_date) == {"2026-12-21", "2026-12-23"}
    assert by_date["2026-12-21"].value == 10
    assert by_date["2026-12-23"].value == 210
    assert by_date["2026-12-23"].details["cache_read_tokens"] == 30
    assert by_date["2026-12-23"].details["output_tokens"] == 30
