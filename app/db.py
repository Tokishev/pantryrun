"""Creates the database engine and sessions. The location comes from DATABASE_URL, so moving
from SQLite to Postgres is a config change, not a code change."""

from typing import Annotated

from fastapi import Depends
from sqlalchemy import Engine, create_engine, event, inspect
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool
from sqlalchemy.schema import CreateTable

from app.config import settings
from app.models import Base, Discount, Order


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
    """Create any missing tables, then bring an older database up to date."""
    Base.metadata.create_all(engine)
    upgrade(engine)


def upgrade(engine: Engine) -> None:
    """In-place upgrades for a SQLite database made by an earlier version, such as the hosted
    demo's volume. Each step checks first, so running it again changes nothing. Real
    migrations (Alembic) come in with Postgres."""
    found = inspect(engine)
    # Guest checkout (6 Dec 2026): orders.customer_id may be empty, plus is_guest.
    order_columns = {column["name"]: column for column in found.get_columns("orders")}
    if "is_guest" not in order_columns or not order_columns["customer_id"]["nullable"]:
        _rebuild(engine, Order, list(order_columns))
    # Rewards per order (6 Dec 2026): order_id, and one reward per order and source.
    pair = ["order_id", "source"]
    if not any(c["column_names"] == pair for c in found.get_unique_constraints("discounts")):
        _rebuild(engine, Discount, [c["name"] for c in found.get_columns("discounts")])


def _rebuild(engine: Engine, model: type[Base], old_columns: list[str]) -> None:
    """SQLite can't relax NOT NULL or change a unique constraint in place, so copy the table
    into one of the new shape, keeping the columns both have. This is SQLite's documented
    recipe: foreign keys off (only possible outside a transaction), copy, swap, check every
    reference still resolves, then commit."""
    table = model.__table__
    kept = ", ".join(name for name in old_columns if name in table.c)
    create = str(CreateTable(table).compile(engine)).strip()
    raw = engine.raw_connection()
    try:
        sqlite = raw.driver_connection
        sqlite.execute("PRAGMA foreign_keys = OFF")
        sqlite.execute("BEGIN")
        sqlite.execute(
            create.replace(f"CREATE TABLE {table.name}", f"CREATE TABLE {table.name}_new", 1)
        )
        sqlite.execute(f"INSERT INTO {table.name}_new ({kept}) SELECT {kept} FROM {table.name}")
        sqlite.execute(f"DROP TABLE {table.name}")
        sqlite.execute(f"ALTER TABLE {table.name}_new RENAME TO {table.name}")
        problems = sqlite.execute("PRAGMA foreign_key_check").fetchall()
        if problems:
            raise RuntimeError(f"Upgrading {table.name} broke references: {problems[:5]}")
        sqlite.execute("COMMIT")
    except Exception:
        sqlite.execute("ROLLBACK")
        raise
    finally:
        sqlite.execute("PRAGMA foreign_keys = ON")
        raw.close()


engine = make_engine(settings.database_url)
SessionLocal = sessionmaker(bind=engine, expire_on_commit=False)


def get_db():
    """FastAPI dependency: one database session per request, always closed afterwards."""
    with SessionLocal() as db:
        yield db


# Use as a route parameter type: `db: DbSession`.
DbSession = Annotated[Session, Depends(get_db)]
