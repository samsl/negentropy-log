from __future__ import annotations

import hashlib
import os
import re
import shutil
from datetime import datetime
from pathlib import Path

from sqlalchemy.orm import Session

from app.config import BASE_DIR, Settings
from app.connectors.infuse import InfuseLocalConnector
from app.services.sync import SyncOutcome, sync_connector

DEFAULT_ARCHIVE_DIR = BASE_DIR / "data" / "infuse" / "imports"


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _safe_archive_name(name: str, digest: str) -> str:
    raw = Path(name)
    stem = re.sub(r"[^A-Za-z0-9._-]+", "-", raw.stem).strip(".-")
    stem = (stem or "infuse-database")[:60]
    return f"{stem}-{digest[:16]}.db"


def archive_infuse_database(
    path: str | Path,
    *,
    archive_dir: str | Path | None = None,
) -> tuple[Path, str]:
    source = Path(path).expanduser().resolve()
    if not source.is_file():
        raise FileNotFoundError(f"Infuse metadata database not found: {source}")
    digest = _sha256_file(source)
    directory = (
        Path(archive_dir).expanduser().resolve()
        if archive_dir is not None
        else DEFAULT_ARCHIVE_DIR
    )
    directory.mkdir(parents=True, exist_ok=True)
    target = directory / _safe_archive_name(source.name, digest)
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


def import_infuse_local(
    session: Session,
    *,
    path: str | Path,
    archive_dir: str | Path | None = None,
    triggered_by: str = "import",
    timezone_name: str = "Asia/Shanghai",
    fetched_at: datetime | None = None,
    settings: Settings | None = None,
) -> SyncOutcome:
    del settings
    archive_infuse_database(path, archive_dir=archive_dir)
    connector = InfuseLocalConnector(path)
    return sync_connector(
        session,
        connector=connector,
        external_id="local",
        display_name="Infuse",
        triggered_by=triggered_by,
        timezone_name=timezone_name,
        fetched_at=fetched_at,
    )
