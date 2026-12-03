"""Creates the database engine and sessions. The location comes from DATABASE_URL, so moving
from SQLite to Postgres is a config change, not a code change."""

from typing import Annotated

from fastapi import Depends
from sqlalchemy import Engine, create_engine, event
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.config import settings
from app.models import Base


def make_engine(url: str) -> Engine:
    """Build an engine for any database URL, with the extra settings SQLite needs."""
    if not url.startswith("sqlite"):
        return create_engine(url)

    # FastAPI runs request handlers on worker threads; let them share SQLite connections.
    connect_args = {"check_same_thread": False}
    if url in ("sqlite://", "sqlite:///:memory:"):
        # Every new in-memory connection is a new, empty database, so keep just one (tests).
        engine = create_engine(url, connect_args=connect_args, poolclass=StaticPool)
    else:
        engine = create_engine(url, connect_args=connect_args)
    event.listen(engine, "connect", _set_sqlite_pragmas)
    return engine


def _set_sqlite_pragmas(dbapi_connection, _connection_record) -> None:
    cursor = dbapi_connection.cursor()
    # WAL lets web requests read while the analytics dispatcher writes.
    cursor.execute("PRAGMA journal_mode=WAL")
    # SQLite ignores foreign keys unless each connection turns them on.
    cursor.execute("PRAGMA foreign_keys=ON")
    cursor.close()


def init_db(engine: Engine) -> None:
    """Create any missing tables. Schema migrations come in when we move to Postgres."""
    Base.metadata.create_all(engine)


engine = make_engine(settings.database_url)
SessionLocal = sessionmaker(bind=engine, expire_on_commit=False)


def get_db():
    """FastAPI dependency: one database session per request, always closed afterwards."""
    with SessionLocal() as db:
        yield db


# Use as a route parameter type: `db: DbSession`.
DbSession = Annotated[Session, Depends(get_db)]
