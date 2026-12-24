from __future__ import annotations

import sqlite3
from datetime import UTC, datetime
from pathlib import Path

from sqlalchemy import select

from app.models import ActivityEvent, RawRecord, SourceAccount
from app.services.infuse_import import import_infuse_local


def _create_infuse_db(path: Path) -> Path:
    connection = sqlite3.connect(path)
    connection.executescript(
        """
        CREATE TABLE ws_files (
            itemID TEXT PRIMARY KEY,
            State INTEGER NOT NULL,
            Progress FLOAT NOT NULL,
            Path TEXT NOT NULL,
            VFS_ID TEXT NOT NULL,
            Date FLOAT
        );
        CREATE TABLE meta_local (
            ItemID VARCHAR(33) PRIMARY KEY,
            Title VARCHAR(500),
            ImdbID VARCHAR(100)
        );
        CREATE TABLE meta_movie (
            ItemID VARCHAR(33) PRIMARY KEY,
            Title VARCHAR(500),
            ImdbID VARCHAR(100),
            TmdbID VARCHAR(100),
            PosterURL TEXT
        );
        CREATE TABLE meta_tvshow (
            ItemID VARCHAR(33) PRIMARY KEY,
            MetaID VARCHAR(100),
            Title VARCHAR(500),
            SeriesName VARCHAR(500),
            SeasonNumber INTEGER,
            EpisodeNumber INTEGER,
            ImdbID VARCHAR(100),
            PosterURL TEXT
        );
        CREATE TABLE ws_meta_movie (
            metaID TEXT,
            imdbID TEXT,
            status INTEGER,
            progress FLOAT,
            date FLOAT
        );
        CREATE TABLE ws_meta_episodes (
            metaID TEXT,
            imdbID TEXT,
            seasonNum INTEGER,
            episodeNum INTEGER,
            status INTEGER,
            progress FLOAT,
            date FLOAT
        );
        """
    )
    connection.executemany(
        "INSERT INTO ws_files VALUES (?, ?, ?, ?, ?, ?)",
        [
            ("movie-file", 2, 0.0, "/media/Movie.mkv", "vfs", 1798000000.0),
            ("episode-file", 2, 0.0, "/media/Show.S01E02.mkv", "vfs", 1798003600.0),
            ("progress-file", 0, 0.42, "/media/Other.mkv", "vfs", 1798007200.0),
        ],
    )
    connection.execute(
        "INSERT INTO meta_movie VALUES (?, ?, ?, ?, ?)",
        ("movie-file", "Test Movie", "tt0000001", "1", "https://example.test/movie.jpg"),
    )
    connection.execute(
        "INSERT INTO meta_tvshow VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
        ("episode-file", "1", "Test Episode", "Test Show", 1, 2, "tt0000002", "https://example.test/show.jpg"),
    )
    connection.execute(
        "INSERT INTO ws_meta_movie VALUES (?, ?, ?, ?, ?)",
        ("1", "tt0000001", 2, 0.0, 1798000000.0),
    )
    connection.execute(
        "INSERT INTO ws_meta_episodes VALUES (?, ?, ?, ?, ?, ?, ?)",
        ("1", "tt0000002", 1, 2, 2, 0.0, 1798003600.0),
    )
    # A watched movie that was later removed from the library only remains in metadata.
    connection.execute(
        "INSERT INTO ws_meta_movie VALUES (?, ?, ?, ?, ?)",
        ("12627", "tt0101428", 2, 0.0, 1732003291.0),
    )
    connection.commit()
    connection.close()
    return path


def test_import_infuse_local_watch_history(session_factory, tmp_path) -> None:
    database = _create_infuse_db(tmp_path / "com.firecore.media.meta.db")
    archive = tmp_path / "archive"

    with session_factory() as session:
        outcome = import_infuse_local(
            session,
            path=database,
            archive_dir=archive,
            timezone_name="Asia/Shanghai",
            fetched_at=datetime(2026, 12, 24, 9, 0, tzinfo=UTC),
        )
        assert outcome.counts["rows"] == 3
        assert outcome.counts["events_upserted"] == 3
        assert outcome.counts["raw_new"] == 1
        events = session.scalars(
            select(ActivityEvent)
            .where(ActivityEvent.kind == "infuse.watched")
            .order_by(ActivityEvent.occurred_at)
        ).all()
        assert [event.title for event in events] == [
            "IMDb tt0101428",
            "Test Movie",
            "Test Show · S01E02 · Test Episode",
        ]
        assert events[0].details["record_type"] == "meta_movie"
        assert events[0].details["imdb_id"] == "tt0101428"
        assert events[1].details["media_type"] == "movie"
        assert events[1].details["imdb_id"] == "tt0000001"
        assert events[2].details["season"] == 1
        assert events[2].details["episode"] == 2
        assert len(events) == 3
        account = session.scalar(
            select(SourceAccount).where(SourceAccount.source == "infuse")
        )
        assert account is not None
        assert account.display_name == "Infuse"
        assert session.scalar(select(RawRecord)) is not None
        assert any(archive.glob("*.db"))
