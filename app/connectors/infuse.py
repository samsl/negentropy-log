from __future__ import annotations

import hashlib
import json
import shutil
import sqlite3
import tempfile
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

SOURCE = "infuse"
SITE = "local"
CONNECTOR_VERSION = "infuse-local/1"
EVENT_KIND = "infuse.watched"
WATCHED_STATE = 2

WATCHED_SQL = """
SELECT
    'file' AS record_type,
    NULL AS meta_id,
    w.itemID AS item_id,
    w.State AS state,
    w.Progress AS progress,
    w.Path AS path,
    w.Date AS watched_at,
    COALESCE(NULLIF(mm.Title, ''), NULLIF(ml.Title, ''), NULLIF(mt.Title, ''), '') AS title,
    COALESCE(NULLIF(mt.SeriesName, ''), '') AS series,
    mt.SeasonNumber AS season,
    mt.EpisodeNumber AS episode,
    COALESCE(
        NULLIF(mm.ImdbID, ''),
        NULLIF(mt.ImdbID, ''),
        NULLIF(ml.ImdbID, ''),
        ''
    ) AS imdb_id,
    COALESCE(
        NULLIF(mm.PosterURL, ''),
        NULLIF(mt.PosterURL, ''),
        ''
    ) AS poster_url,
    CASE
        WHEN mm.ItemID IS NOT NULL THEN 'movie'
        WHEN mt.ItemID IS NOT NULL THEN 'episode'
        ELSE 'video'
    END AS media_type
FROM ws_files w
LEFT JOIN meta_local ml ON ml.ItemID = w.itemID
LEFT JOIN meta_movie mm ON mm.ItemID = w.itemID
LEFT JOIN meta_tvshow mt ON mt.ItemID = w.itemID
WHERE w.State = ?
ORDER BY w.Date ASC, w.itemID ASC
"""


METADATA_MOVIE_SQL = """
SELECT
    'meta_movie' AS record_type,
    wm.metaID AS meta_id,
    NULL AS item_id,
    wm.status AS state,
    wm.progress AS progress,
    NULL AS path,
    wm.date AS watched_at,
    COALESCE(
        (
            SELECT mm.Title FROM meta_movie mm
            WHERE mm.ImdbID = wm.imdbID AND mm.Title IS NOT NULL AND mm.Title <> ''
            LIMIT 1
        ),
        (
            SELECT mm.Title FROM meta_movie mm
            WHERE mm.TmdbID = CAST(wm.metaID AS TEXT)
              AND mm.Title IS NOT NULL AND mm.Title <> ''
            LIMIT 1
        ),
        ''
    ) AS title,
    COALESCE(
        (
            SELECT mm.PosterURL FROM meta_movie mm
            WHERE mm.ImdbID = wm.imdbID AND mm.PosterURL IS NOT NULL AND mm.PosterURL <> ''
            LIMIT 1
        ),
        (
            SELECT mm.PosterURL FROM meta_movie mm
            WHERE mm.TmdbID = CAST(wm.metaID AS TEXT)
              AND mm.PosterURL IS NOT NULL AND mm.PosterURL <> ''
            LIMIT 1
        ),
        ''
    ) AS poster_url,
    '' AS series,
    NULL AS season,
    NULL AS episode,
    wm.imdbID AS imdb_id,
    'movie' AS media_type
FROM ws_meta_movie wm
WHERE wm.status = 2
  AND wm.date IS NOT NULL
  AND NOT EXISTS (
      SELECT 1 FROM ws_files w
      WHERE w.State = 2 AND abs(COALESCE(w.Date, 0) - wm.date) < 1
  )
ORDER BY wm.date ASC
"""

METADATA_EPISODE_SQL = """
SELECT
    'meta_episode' AS record_type,
    we.metaID AS meta_id,
    NULL AS item_id,
    we.status AS state,
    we.progress AS progress,
    NULL AS path,
    we.date AS watched_at,
    COALESCE(
        (
            SELECT mt.Title FROM meta_tvshow mt
            WHERE mt.MetaID = CAST(we.metaID AS TEXT)
              AND mt.SeasonNumber = we.seasonNum
              AND mt.EpisodeNumber = we.episodeNum
              AND mt.Title IS NOT NULL AND mt.Title <> ''
            LIMIT 1
        ),
        ''
    ) AS title,
    COALESCE(
        (
            SELECT mt.SeriesName FROM meta_tvshow mt
            WHERE mt.MetaID = CAST(we.metaID AS TEXT)
              AND mt.SeasonNumber = we.seasonNum
              AND mt.EpisodeNumber = we.episodeNum
              AND mt.SeriesName IS NOT NULL AND mt.SeriesName <> ''
            LIMIT 1
        ),
        ''
    ) AS series,
    COALESCE(
        (
            SELECT mt.PosterURL FROM meta_tvshow mt
            WHERE mt.MetaID = CAST(we.metaID AS TEXT)
              AND mt.SeasonNumber = we.seasonNum
              AND mt.EpisodeNumber = we.episodeNum
              AND mt.PosterURL IS NOT NULL AND mt.PosterURL <> ''
            LIMIT 1
        ),
        ''
    ) AS poster_url,
    we.seasonNum AS season,
    we.episodeNum AS episode,
    we.imdbID AS imdb_id,
    'episode' AS media_type
FROM ws_meta_episodes we
WHERE we.status = 2
  AND we.date IS NOT NULL
  AND NOT EXISTS (
      SELECT 1 FROM ws_files w
      WHERE w.State = 2 AND abs(COALESCE(w.Date, 0) - we.date) < 1
  )
ORDER BY we.date ASC
"""


def _read_rows(path: Path) -> list[dict[str, Any]]:
    """Read a consistent-enough snapshot without fighting the live Infuse lock."""

    if not path.is_file():
        raise ConnectorError(f"Infuse metadata database not found: {path}")

    temp_dir = Path(tempfile.mkdtemp(prefix="negentropy-infuse-"))
    snapshot = temp_dir / "media.meta.db"
    try:
        shutil.copy2(path, snapshot)
        for suffix in ("-wal", "-shm"):
            sidecar = path.with_name(f"{path.name}{suffix}")
            if sidecar.exists():
                shutil.copy2(
                    sidecar,
                    snapshot.with_name(f"{snapshot.name}{suffix}"),
                )
        connection = sqlite3.connect(f"file:{snapshot}?mode=ro", uri=True)
        connection.row_factory = sqlite3.Row
        try:
            rows = connection.execute(WATCHED_SQL, (WATCHED_STATE,)).fetchall()
            rows += connection.execute(METADATA_MOVIE_SQL).fetchall()
            rows += connection.execute(METADATA_EPISODE_SQL).fetchall()
        except sqlite3.DatabaseError as exc:
            raise ConnectorError(f"Could not read Infuse metadata database: {exc}") from exc
        finally:
            connection.close()
        return [dict(row) for row in rows]
    finally:
        shutil.rmtree(temp_dir, ignore_errors=True)


def _fallback_title(path: str) -> str:
    name = Path(path).name if path else ""
    title = Path(name).stem if name else ""
    return title or "Infuse video"


class InfuseLocalConnector:
    source = SOURCE
    site = SITE
    connector_version = CONNECTOR_VERSION

    def __init__(self, path: str | Path) -> None:
        self.path = Path(path).expanduser()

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
        rows = _read_rows(self.path)
        if not rows:
            raise ConnectorError("No watched files found in the Infuse database")
        digest = hashlib.sha256(
            json.dumps(rows, ensure_ascii=False, sort_keys=True, default=str).encode()
        ).hexdigest()
        payload = {
            "operation": "infuse_local_watch_history",
            "source_file": self.path.name,
            "source_sha256": digest,
            "rows": rows,
        }
        return ConnectorPullResult(
            envelopes=[
                RawEnvelope(
                    external_key=f"infuse_local:{digest[:16]}",
                    fetched_at=at,
                    payload=payload,
                    connector_version=self.connector_version,
                )
            ],
            meta={
                "source_file": self.path.name,
                "source_sha256": digest,
                "rows": len(rows),
            },
        )

    def close(self) -> None:
        return None

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *_exc: object) -> None:
        self.close()


def _numeric_timestamp(value: Any) -> float | None:
    if value is None:
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if number > 0 else None


def _episode_title(
    *,
    title: str,
    series: str,
    season: Any,
    episode: Any,
) -> str:
    parts: list[str] = []
    if series:
        parts.append(series)
    try:
        season_number = int(season)
        episode_number = int(episode)
    except (TypeError, ValueError):
        season_number = None
        episode_number = None
    if season_number is not None and episode_number is not None:
        parts.append(f"S{season_number:02d}E{episode_number:02d}")
    if title and title not in parts:
        parts.append(title)
    return " · ".join(parts) if parts else "Infuse episode"


def normalize_infuse(
    payload: dict[str, Any],
    *,
    fetched_at: datetime,
    tz: ZoneInfo,
) -> list[EventDraft]:
    if payload.get("operation") != "infuse_local_watch_history":
        raise ConnectorSchemaError(
            f"Unknown Infuse operation: {payload.get('operation')!r}"
        )
    raw_rows = payload.get("rows")
    if not isinstance(raw_rows, list):
        raise ConnectorSchemaError("Infuse rows must be a list")

    drafts: list[EventDraft] = []
    for raw_row in raw_rows:
        if not isinstance(raw_row, dict):
            raise ConnectorSchemaError("Infuse row must be an object")
        record_type = str(raw_row.get("record_type") or "file")
        item_id = str(raw_row.get("item_id") or "").strip()
        meta_id = str(raw_row.get("meta_id") or "").strip()
        if record_type == "file" and not item_id:
            raise ConnectorSchemaError("Infuse file row is missing item_id")
        if record_type in {"meta_movie", "meta_episode"} and not meta_id:
            raise ConnectorSchemaError("Infuse metadata row is missing meta_id")
        timestamp = _numeric_timestamp(raw_row.get("watched_at"))
        occurred_at = (
            datetime.fromtimestamp(timestamp, UTC)
            if timestamp is not None
            else fetched_at.astimezone(UTC)
        )
        local_date = occurred_at.astimezone(tz).date()
        path = str(raw_row.get("path") or "")
        title = str(raw_row.get("title") or "").strip()
        series = str(raw_row.get("series") or "").strip()
        media_type = str(raw_row.get("media_type") or "video")
        season = raw_row.get("season")
        episode = raw_row.get("episode")
        if media_type == "episode":
            event_title = _episode_title(
                title=title,
                series=series,
                season=season,
                episode=episode,
            )
        else:
            event_title = title or _fallback_title(path)
            if not title and not path and raw_row.get("imdb_id"):
                event_title = f"IMDb {raw_row.get('imdb_id')}"
        if record_type == "file":
            external_key = f"infuse-file:{item_id}"
        elif record_type == "meta_movie":
            external_key = f"infuse-meta-movie:{meta_id}"
        else:
            external_key = f"infuse-meta-episode:{meta_id}:{season}:{episode}"
        drafts.append(
            EventDraft(
                kind=EVENT_KIND,
                external_key=external_key,
                occurred_at=occurred_at,
                local_date=local_date,
                title=event_title[:500],
                details={
                    "item_id": item_id,
                    "record_type": record_type,
                    "meta_id": meta_id,
                    "media_type": media_type,
                    "title_full": title,
                    "series": series,
                    "season": season,
                    "episode": episode,
                    "imdb_id": raw_row.get("imdb_id") or "",
                    "poster_url": raw_row.get("poster_url") or "",
                    "state": raw_row.get("state"),
                    "progress": raw_row.get("progress"),
                    "path": path,
                },
            )
        )
    return drafts
