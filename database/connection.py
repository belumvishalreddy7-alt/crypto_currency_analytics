"""
database/connection.py
======================
Database engine and transaction helpers.

The connection string comes from the DATABASE_URL environment variable
(see .env.example). It is never hardcoded.

    postgresql+psycopg2://user:password@host:5432/crypto_currency_analytics

SQLAlchemy is used for the engine and for portable inserts, while
psycopg2-binary is the DBAPI driver underneath it.
"""

from __future__ import annotations

from contextlib import contextmanager
from typing import Iterator

from sqlalchemy import create_engine, text
from sqlalchemy.engine import Engine

import config

_ENGINE: Engine | None = None


def get_engine(url: str | None = None, echo: bool = False) -> Engine:
    """Return a SQLAlchemy engine.

    A module-level cache is used only when the default URL is requested,
    so tests can pass their own SQLite URL without touching the cache.
    """
    global _ENGINE

    if url is not None:
        return create_engine(url, echo=echo, future=True)

    if _ENGINE is None:
        _ENGINE = create_engine(config.DATABASE_URL, echo=echo, future=True)
    return _ENGINE


def dispose_engine() -> None:
    """Close the cached engine (used at the end of a run and in tests)."""
    global _ENGINE
    if _ENGINE is not None:
        _ENGINE.dispose()
        _ENGINE = None


@contextmanager
def transaction(engine: Engine) -> Iterator:
    """Context manager that commits on success and rolls back on error."""
    connection = engine.connect()
    trans = connection.begin()
    try:
        yield connection
        trans.commit()
    except Exception:
        trans.rollback()
        raise
    finally:
        connection.close()


def test_connection(engine: Engine) -> tuple[bool, str]:
    """Check that the database answers. Returns (ok, message)."""
    try:
        with engine.connect() as connection:
            version = connection.execute(text("SELECT version()")).scalar()
        return True, str(version).split(",")[0]
    except Exception as exc:  # noqa: BLE001 - report any failure to the user
        return False, f"{type(exc).__name__}: {exc}"


def ensure_database_exists(url: str | None = None) -> bool:
    """Create the target PostgreSQL database if it does not exist yet.

    Connects to the default 'postgres' maintenance database first. Returns
    True when the database exists afterwards.

    This is skipped for non-PostgreSQL URLs (the tests use SQLite, which
    creates its database file automatically).
    """
    from sqlalchemy.engine import make_url

    url = url or config.DATABASE_URL
    parsed = make_url(url)

    if parsed.get_backend_name() != "postgresql":
        return True

    database_name = parsed.database
    if not database_name:
        return False

    maintenance_url = parsed.set(database="postgres")
    maintenance_engine = create_engine(maintenance_url, future=True, isolation_level="AUTOCOMMIT")

    try:
        with maintenance_engine.connect() as connection:
            exists = connection.execute(
                text("SELECT 1 FROM pg_database WHERE datname = :name"),
                {"name": database_name},
            ).scalar()

            if not exists:
                # Identifiers cannot be bound as parameters, so the name is
                # quoted explicitly. It comes from the user's own .env file.
                safe_name = database_name.replace('"', '""')
                connection.execute(text(f'CREATE DATABASE "{safe_name}"'))
                print(f"  Created database '{database_name}'")
            else:
                print(f"  Database '{database_name}' already exists")
        return True
    finally:
        maintenance_engine.dispose()
