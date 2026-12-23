from __future__ import annotations

import hashlib
import os
import re
import shutil
from datetime import datetime
from pathlib import Path

from sqlalchemy.orm import Session

from app.config import BASE_DIR, Settings, get_settings
from app.connectors import XiaohongshuConnector
from app.services.sync import (
    SyncOutcome,
    _maybe_export_obsidian_dashboard,
    sync_connector,
)

DEFAULT_ARCHIVE_DIR = BASE_DIR / "data" / "xiaohongshu" / "imports"


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _safe_archive_name(name: str) -> str:
    raw = Path(name)
    stem = re.sub(r"[^A-Za-z0-9._-]+", "-", raw.stem).strip(".-")
    stem = (stem or "xiaohongshu-export")[:60]
    suffix = re.sub(r"[^A-Za-z0-9.]+", "", raw.suffix)
    if suffix and not suffix.startswith("."):
        suffix = f".{suffix}"
    return f"{stem}{suffix[:10]}"


def archive_xiaohongshu_export(
    path: str | Path,
    *,
    archive_dir: str | Path | None = None,
    sha256: str | None = None,
) -> tuple[Path, str]:
    source = Path(path).expanduser().resolve()
    if not source.is_file():
        raise FileNotFoundError(f"Xiaohongshu export not found: {source}")
    digest = sha256 or _sha256_file(source)
    directory = (
        Path(archive_dir).expanduser().resolve()
        if archive_dir is not None
        else DEFAULT_ARCHIVE_DIR
    )
    directory.mkdir(parents=True, exist_ok=True)
    source_name = _safe_archive_name(source.name)
    suffix = Path(source_name).suffix
    stem = Path(source_name).stem
    target = directory / f"{stem}-{digest[:16]}{suffix}"
    if target.exists():
        return target, digest

    temp = target.with_name(f".{target.name}.tmp")
    try:
        shutil.copy2(source, temp)
        os.replace(temp, target)
    finally:
        if temp.exists():
            temp.unlink()
    return target, digest


def import_xiaohongshu(
    session: Session,
    *,
    path: str | Path,
    archive_dir: str | Path | None = None,
    triggered_by: str = "import",
    timezone_name: str = "Asia/Shanghai",
    fetched_at: datetime | None = None,
    settings: Settings | None = None,
) -> SyncOutcome:
    archive_path, digest = archive_xiaohongshu_export(
        path,
        archive_dir=archive_dir,
    )
    connector = XiaohongshuConnector(
        path,
        timezone=timezone_name,
        source_sha256=digest,
        archive_path=archive_path,
    )
    outcome = sync_connector(
        session,
        connector=connector,
        external_id="local",
        display_name="小红书",
        triggered_by=triggered_by,
        timezone_name=timezone_name,
        fetched_at=fetched_at,
    )
    _maybe_export_obsidian_dashboard(session, settings or get_settings())
    return outcome
