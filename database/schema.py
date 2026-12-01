"""
database/schema.py
==================
Relational schema, defined once with SQLAlchemy Core.

Defining the tables in Python means the same schema is created correctly
on PostgreSQL (the project database) and on SQLite (used by the automated
tests), with no duplicated SQL to drift out of sync.

Tables
------
cryptocurrencies   dimension table: one row per coin
market_snapshots   fact table: one row per coin per extraction run
historical_prices  fact table: one row per coin per observation time
extraction_logs    audit table: one row per extraction attempt

Keys and constraints
--------------------
* Primary keys on every table.
* market_snapshots.crypto_id and historical_prices.crypto_id are foreign
  keys to cryptocurrencies.crypto_id.
* UNIQUE (crypto_id, quote_currency, extracted_at) stops the same
  snapshot being loaded twice.
* UNIQUE (crypto_id, quote_currency, recorded_at) stops duplicate
  historical observations.
* CHECK constraints reject negative prices, market caps and volumes at
  the database level, as a second line of defence after validation.
"""

from __future__ import annotations

from sqlalchemy import (
    CheckConstraint,
    Column,
    Date,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    MetaData,
    Numeric,
    String,
    Table,
    UniqueConstraint,
)
from sqlalchemy.engine import Engine

metadata = MetaData()

# ---------------------------------------------------------------------
# Table 1: cryptocurrencies
# ---------------------------------------------------------------------
cryptocurrencies = Table(
    "cryptocurrencies",
    metadata,
    Column("crypto_id", String(60), primary_key=True),
    Column("coin_name", String(120), nullable=False),
    Column("symbol", String(20), nullable=False),
    Column("category", String(120), nullable=True),
    Column("genesis_date", Date, nullable=True),
    Column("source", String(60), nullable=False, server_default="coingecko"),
    Column("created_at", DateTime(timezone=True), nullable=False),
)

# ---------------------------------------------------------------------
# Table 2: market_snapshots
# ---------------------------------------------------------------------
market_snapshots = Table(
    "market_snapshots",
    metadata,
    Column("snapshot_id", Integer, primary_key=True, autoincrement=True),
    Column(
        "crypto_id",
        String(60),
        ForeignKey("cryptocurrencies.crypto_id", ondelete="CASCADE"),
        nullable=False,
    ),
    Column("quote_currency", String(10), nullable=False),
    Column("current_price", Numeric(24, 8), nullable=False),
    Column("market_cap", Numeric(26, 2), nullable=False),
    Column("market_cap_rank", Integer, nullable=True),
    Column("total_volume", Numeric(26, 2), nullable=False),
    Column("high_24h", Numeric(24, 8), nullable=True),
    Column("low_24h", Numeric(24, 8), nullable=True),
    Column("price_change_24h", Numeric(24, 8), nullable=True),
    Column("price_change_percentage_24h", Numeric(12, 4), nullable=True),
    Column("circulating_supply", Numeric(30, 4), nullable=True),
    Column("total_supply", Numeric(30, 4), nullable=True),
    Column("max_supply", Numeric(30, 4), nullable=True),
    Column("last_updated", DateTime(timezone=True), nullable=True),
    Column("extracted_at", DateTime(timezone=True), nullable=False),
    UniqueConstraint("crypto_id", "quote_currency", "extracted_at",
                     name="uq_market_snapshot"),
    CheckConstraint("current_price > 0", name="ck_snapshot_price_positive"),
    CheckConstraint("market_cap > 0", name="ck_snapshot_market_cap_positive"),
    CheckConstraint("total_volume >= 0", name="ck_snapshot_volume_non_negative"),
)

Index("idx_market_snapshots_crypto", market_snapshots.c.market_cap.desc())

# ---------------------------------------------------------------------
# Table 3: historical_prices
# ---------------------------------------------------------------------
historical_prices = Table(
    "historical_prices",
    metadata,
    Column("historical_id", Integer, primary_key=True, autoincrement=True),
    Column(
        "crypto_id",
        String(60),
        ForeignKey("cryptocurrencies.crypto_id", ondelete="CASCADE"),
        nullable=False,
    ),
    Column("quote_currency", String(10), nullable=False),
    Column("recorded_at", DateTime(timezone=True), nullable=False),
    Column("price", Numeric(24, 8), nullable=False),
    Column("market_cap", Numeric(26, 2), nullable=True),
    Column("total_volume", Numeric(26, 2), nullable=True),
    Column("daily_return_percentage", Numeric(14, 6), nullable=True),
    UniqueConstraint("crypto_id", "quote_currency", "recorded_at",
                     name="uq_historical_observation"),
    CheckConstraint("price > 0", name="ck_history_price_positive"),
)

Index("idx_historical_crypto_time", historical_prices.c.crypto_id,
      historical_prices.c.recorded_at)

# ---------------------------------------------------------------------
# Table 4: extraction_logs
# ---------------------------------------------------------------------
extraction_logs = Table(
    "extraction_logs",
    metadata,
    Column("extraction_id", Integer, primary_key=True, autoincrement=True),
    Column("source_name", String(60), nullable=False),
    Column("endpoint", String(120), nullable=False),
    Column("crypto_id", String(60), nullable=True),
    Column("extraction_status", String(20), nullable=False),
    Column("records_extracted", Integer, nullable=False, server_default="0"),
    Column("extraction_timestamp", DateTime(timezone=True), nullable=False),
    Column("error_message", String(500), nullable=True),
    CheckConstraint(
        "extraction_status IN ('success', 'failed', 'partial')",
        name="ck_extraction_status",
    ),
)

# ---------------------------------------------------------------------
# DDL helpers
# ---------------------------------------------------------------------
#: Creation order matters because of the foreign keys.
TABLE_ORDER = [cryptocurrencies, market_snapshots, historical_prices, extraction_logs]


def create_schema(engine: Engine, drop_first: bool = False) -> None:
    """Create all tables (and their constraints and indexes)."""
    if drop_first:
        metadata.drop_all(engine)
    metadata.create_all(engine, checkfirst=True)


def drop_schema(engine: Engine) -> None:
    """Drop all tables - used by the tests only."""
    metadata.drop_all(engine)


def describe_schema() -> str:
    """Human-readable summary of the schema for the documentation."""
    lines = []
    for table in TABLE_ORDER:
        lines.append(f"Table: {table.name}")
        for column in table.columns:
            nullable = "NULL" if column.nullable else "NOT NULL"
            lines.append(f"    {column.name:<26} {str(column.type):<20} {nullable}")
        lines.append("")
    return "\n".join(lines)
