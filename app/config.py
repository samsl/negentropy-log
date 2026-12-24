from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from zoneinfo import ZoneInfo

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

BASE_DIR = Path(__file__).resolve().parent.parent


class Settings(BaseSettings):
    database_url: str = f"sqlite:///{BASE_DIR / 'data' / 'negentropy_log.db'}"
    timezone: str = "Asia/Shanghai"

    leetcode_cn_username: str | None = None
    leetcode_cn_session: str | None = None
    leetcode_cn_csrf_token: str | None = None
    leetcode_cn_timeout: float = Field(default=15.0, gt=0)

    duolingo_username: str | None = None
    duolingo_jwt: str | None = None
    duolingo_timeout: float = Field(default=15.0, gt=0)

    psn_npsso: str | None = None
    douban_user_id: str | None = None
    douban_cookie: str | None = None
    trakt_client_id: str | None = None
    trakt_client_secret: str | None = None

    obsidian_dashboard_path: str | None = None
    apple_health_ingest_token: str | None = None

    scheduler_enabled: bool = False
    leetcode_sync_hour: int = Field(default=1, ge=0, le=23)
    leetcode_sync_minute: int = Field(default=0, ge=0, le=59)
    duolingo_sync_hour: int = Field(default=23, ge=0, le=23)
    duolingo_sync_minute: int = Field(default=30, ge=0, le=59)

    model_config = SettingsConfigDict(
        env_file=BASE_DIR / ".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    @field_validator(
        "leetcode_cn_username",
        "leetcode_cn_session",
        "leetcode_cn_csrf_token",
        "duolingo_username",
        "psn_npsso",
        "douban_user_id",
        "douban_cookie",
        "trakt_client_id",
        "trakt_client_secret",
        "apple_health_ingest_token",
        mode="before",
    )
    @classmethod
    def _normalise_username(cls, value: object) -> object:
        if isinstance(value, str):
            value = value.strip()
            return value or None
        return value

    @field_validator("duolingo_jwt", mode="before")
    @classmethod
    def _normalise_jwt(cls, value: object) -> object:
        if isinstance(value, str):
            value = value.strip()
            return value or None
        return value

    @field_validator("obsidian_dashboard_path", mode="before")
    @classmethod
    def _normalise_dashboard_path(cls, value: object) -> object:
        if isinstance(value, str):
            value = value.strip()
            return value or None
        return value

    @property
    def tzinfo(self) -> ZoneInfo:
        return ZoneInfo(self.timezone)


@lru_cache
def get_settings() -> Settings:
    return Settings()
