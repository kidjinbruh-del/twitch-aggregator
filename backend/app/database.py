"""Database engine, session, and Base setup (SQLite via aiosqlite)."""
from __future__ import annotations

import os
from pathlib import Path

from sqlalchemy import create_engine, event
from sqlalchemy.orm import declarative_base, sessionmaker
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine, async_sessionmaker

BASE_DIR = Path(__file__).resolve().parent.parent
DB_PATH = BASE_DIR / "data" / "twitch_aggregator.db"
DB_PATH.parent.mkdir(parents=True, exist_ok=True)

SYNC_URL = f"sqlite:///{DB_PATH.as_posix()}"
ASYNC_URL = f"sqlite+aiosqlite:///{DB_PATH.as_posix()}"

# Sync engine used for initial schema creation / migrations
sync_engine = create_engine(SYNC_URL, echo=False, future=True)


@event.listens_for(sync_engine, "connect")
def _sync_pragmas(dbapi_conn, _record):
    cur = dbapi_conn.cursor()
    cur.execute("PRAGMA journal_mode=WAL")
    cur.execute("PRAGMA foreign_keys=ON")
    cur.execute("PRAGMA synchronous=NORMAL")
    cur.execute("PRAGMA busy_timeout=5000")   # wait instead of 'database is locked'
    cur.execute("PRAGMA wal_autocheckpoint=512")
    cur.close()


# Async engine used by FastAPI
async_engine = create_async_engine(ASYNC_URL, echo=False, future=True)


@event.listens_for(async_engine.sync_engine, "connect")
def _async_pragmas(dbapi_conn, _record):
    cur = dbapi_conn.cursor()
    cur.execute("PRAGMA journal_mode=WAL")
    cur.execute("PRAGMA foreign_keys=ON")
    cur.execute("PRAGMA synchronous=NORMAL")
    cur.execute("PRAGMA busy_timeout=5000")   # wait instead of 'database is locked'
    cur.execute("PRAGMA wal_autocheckpoint=512")
    cur.close()

Base = declarative_base()

SyncSessionLocal = sessionmaker(bind=sync_engine, autoflush=False, autocommit=False, future=True)
AsyncSessionLocal = async_sessionmaker(bind=async_engine, class_=AsyncSession, expire_on_commit=False)


def init_db() -> None:
    """Create all tables (called on startup)."""
    from app import models  # noqa: F401  - ensure models are imported

    Base.metadata.create_all(sync_engine)


def get_sync_session():
    db = SyncSessionLocal()
    try:
        yield db
    finally:
        db.close()


async def get_async_session() -> AsyncSession:
    async with AsyncSessionLocal() as session:
        yield session