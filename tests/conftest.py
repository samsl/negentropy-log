from __future__ import annotations

import os

import pytest
from sqlalchemy.orm import sessionmaker

os.environ["SCHEDULER_ENABLED"] = "false"
os.environ["LEETCODE_CN_USERNAME"] = ""
os.environ["LEETCODE_CN_SESSION"] = ""
os.environ["LEETCODE_CN_CSRF_TOKEN"] = ""
os.environ["DUOLINGO_USERNAME"] = ""
os.environ["DUOLINGO_JWT"] = ""
os.environ["APPLE_HEALTH_INGEST_TOKEN"] = ""
os.environ["OBSIDIAN_DASHBOARD_PATH"] = ""

from app.db import create_db_engine
from app.models import Base


@pytest.fixture
def db_engine(tmp_path):
    engine = create_db_engine(f"sqlite:///{tmp_path / 'test.db'}")
    Base.metadata.create_all(engine)
    try:
        yield engine
    finally:
        engine.dispose()


@pytest.fixture
def session_factory(db_engine):
    return sessionmaker(bind=db_engine, autoflush=False, expire_on_commit=False)
