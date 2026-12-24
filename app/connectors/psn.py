from __future__ import annotations

import hashlib
import json
import os
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Self
from zoneinfo import ZoneInfo

from psnawp_api import PSNAWP
from psnawp_api.core.psnawp_exceptions import PSNAWPAuthenticationError

from app.config import BASE_DIR
from app.connectors.base import (
    ConnectorAuthError,
    ConnectorError,
    ConnectorPullResult,
    ConnectorSchemaError,
    MetricDraft,
    RawEnvelope,
)

SOURCE = "psn"
SITE = ""
CONNECTOR_VERSION = "psn/1"
OPERATION = "psn_snapshot"
DEFAULT_TOKEN_PATH = BASE_DIR / "data" / "psn" / "token.json"


def _load_token(path: Path) -> dict[str, Any] | None:
    if not path.is_file():
        return None
    try:
        token = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    return token if isinstance(token, dict) else None


def _save_token(path: Path, token: dict[str, Any] | None) -> None:
    if not token:
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_name(f".{path.name}.tmp")
    temp.write_text(json.dumps(token, ensure_ascii=False), encoding="utf-8")
    try:
        os.chmod(temp, 0o600)
    except OSError:
        pass
    os.replace(temp, path)


def _iso(value: Any) -> str:
    return value.isoformat() if hasattr(value, "isoformat") else ""


def _category(value: Any) -> str:
    return str(getattr(value, "value", value) or "")


def _trophy_title_row(title: Any) -> dict[str, Any]:
    earned = getattr(title, "earned_trophies", None)
    defined = getattr(title, "defined_trophies", None)
    platforms = getattr(title, "title_platform", None) or []
    return {
        "name": getattr(title, "title_name", None),
        "communication_id": getattr(title, "np_communication_id", None),
        "platform": sorted(_category(item) for item in platforms),
        "progress": int(getattr(title, "progress", 0) or 0),
        "earned": {
            "bronze": int(getattr(earned, "bronze", 0) or 0),
            "silver": int(getattr(earned, "silver", 0) or 0),
            "gold": int(getattr(earned, "gold", 0) or 0),
            "platinum": int(getattr(earned, "platinum", 0) or 0),
        },
        "defined": {
            "bronze": int(getattr(defined, "bronze", 0) or 0),
            "silver": int(getattr(defined, "silver", 0) or 0),
            "gold": int(getattr(defined, "gold", 0) or 0),
            "platinum": int(getattr(defined, "platinum", 0) or 0),
        },
        "last_updated": _iso(getattr(title, "last_updated_datetime", None)),
        "icon_url": getattr(title, "title_icon_url", None),
    }


def _title_row(title: Any) -> dict[str, Any]:
    duration = getattr(title, "play_duration", None)
    return {
        "title_id": getattr(title, "title_id", None),
        "name": getattr(title, "name", None),
        "platform": _category(getattr(title, "category", None)),
        "image_url": getattr(title, "image_url", None),
        "play_count": int(getattr(title, "play_count", 0) or 0),
        "first_played": _iso(getattr(title, "first_played_date_time", None)),
        "last_played": _iso(getattr(title, "last_played_date_time", None)),
        "play_minutes": round(duration.total_seconds() / 60, 2) if duration else 0,
    }


class PSNConnector:
    source = SOURCE
    site = SITE
    connector_version = CONNECTOR_VERSION

    def __init__(
        self,
        npsso: str,
        *,
        token_path: str | Path | None = None,
    ) -> None:
        self.npsso = npsso.strip()
        if not self.npsso:
            raise ConnectorAuthError("PSN NPSSO is not configured")
        self.token_path = (
            Path(token_path).expanduser()
            if token_path is not None
            else DEFAULT_TOKEN_PATH
        )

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
        token = _load_token(self.token_path)
        client: PSNAWP | None = None
        try:
            client = PSNAWP(self.npsso, token_response=token)
            me = client.me()
            trophy = me.trophy_summary()
            titles = list(me.title_stats())
            trophy_titles = list(me.trophy_titles())
            account_id = getattr(me, "account_id", "")
            online_id = getattr(me, "online_id", "")
        except PSNAWPAuthenticationError as exc:
            raise ConnectorAuthError(
                "PSN authentication failed; NPSSO may be expired or invalid"
            ) from exc
        except Exception as exc:
            if isinstance(exc, ConnectorError):
                raise
            raise ConnectorError(f"PSN snapshot failed: {type(exc).__name__}: {exc}") from exc
        finally:
            if client is not None:
                try:
                    _save_token(
                        self.token_path,
                        client.authenticator.token_response,
                    )
                except OSError:
                    pass
        earned = trophy.earned_trophies
        trophies = {
            "bronze": int(getattr(earned, "bronze", 0) or 0),
            "silver": int(getattr(earned, "silver", 0) or 0),
            "gold": int(getattr(earned, "gold", 0) or 0),
            "platinum": int(getattr(earned, "platinum", 0) or 0),
        }
        payload = {
            "operation": OPERATION,
            "account_id": account_id,
            "online_id": online_id,
            "trophy_summary": {
                "trophy_level": int(getattr(trophy, "trophy_level", 0) or 0),
                "progress": int(getattr(trophy, "progress", 0) or 0),
                "tier": int(getattr(trophy, "tier", 0) or 0),
                "earned_trophies": trophies,
            },
            "titles": [_title_row(title) for title in titles],
            "trophy_titles": [_trophy_title_row(title) for title in trophy_titles],
        }
        digest = hashlib.sha256(
            json.dumps(payload, ensure_ascii=False, sort_keys=True, default=str).encode()
        ).hexdigest()
        return ConnectorPullResult(
            envelopes=[
                RawEnvelope(
                    external_key=f"psn_snapshot:{digest[:16]}",
                    fetched_at=at,
                    payload=payload,
                    connector_version=self.connector_version,
                )
            ],
            meta={
                "titles": len(titles),
                "trophy_level": payload["trophy_summary"]["trophy_level"],
                "online_id": online_id,
            },
        )

    def close(self) -> None:
        return None

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *_exc: object) -> None:
        self.close()


def normalize_psn(
    payload: dict[str, Any],
    *,
    fetched_at: datetime,
    tz: ZoneInfo,
) -> list[MetricDraft]:
    if payload.get("operation") != OPERATION:
        raise ConnectorSchemaError(f"Unknown PSN operation: {payload.get('operation')!r}")
    trophy = payload.get("trophy_summary")
    titles = payload.get("titles")
    if not isinstance(trophy, dict) or not isinstance(titles, list):
        raise ConnectorSchemaError("PSN snapshot is missing trophy_summary or titles")
    local_date = fetched_at.astimezone(tz).date()
    earned = trophy.get("earned_trophies") or {}
    trophy_counts = {
        "bronze": int(earned.get("bronze", 0) or 0),
        "silver": int(earned.get("silver", 0) or 0),
        "gold": int(earned.get("gold", 0) or 0),
        "platinum": int(earned.get("platinum", 0) or 0),
    }
    total_trophies = sum(trophy_counts.values())
    clean_titles = [title for title in titles if isinstance(title, dict)]
    playtime_minutes = sum(float(title.get("play_minutes") or 0) for title in clean_titles)
    return [
        MetricDraft(
            metric="psn.trophies_total",
            local_date=local_date,
            value=float(total_trophies),
            details={
                "online_id": payload.get("online_id") or "",
                "account_id": payload.get("account_id") or "",
                "trophy_level": int(trophy.get("trophy_level", 0) or 0),
                "progress": int(trophy.get("progress", 0) or 0),
                "tier": int(trophy.get("tier", 0) or 0),
                **trophy_counts,
                "total": total_trophies,
            },
        ),
        MetricDraft(
            metric="psn.playtime_minutes",
            local_date=local_date,
            value=round(playtime_minutes, 2),
            details={
                "online_id": payload.get("online_id") or "",
                "titles": clean_titles,
                "trophy_titles": payload.get("trophy_titles") or [],
            },
        ),
        MetricDraft(
            metric="psn.games_played",
            local_date=local_date,
            value=float(len(clean_titles)),
            details={"online_id": payload.get("online_id") or ""},
        ),
    ]
