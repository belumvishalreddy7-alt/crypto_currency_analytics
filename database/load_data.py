"""
database/load_data.py
=====================
STEP 3 of the ETL pipeline: LOAD, plus the SQL analysis runner.

The load is repeatable: inserting the same snapshot twice updates the
existing row instead of creating a duplicate, because each table has a
natural unique key and the insert uses ON CONFLICT DO UPDATE.

Portability: the same code path works on PostgreSQL (the project
database) and on SQLite (used by the tests).
"""

from __future__ import annotations

import datetime as dt
import math
from pathlib import Path
from typing import Any, Iterable, Sequence

import pandas as pd
from sqlalchemy import Table, func, select
from sqlalchemy.engine import Engine

import config
from database.schema import (
    cryptocurrencies,
    extraction_logs,
    historical_prices,
    market_snapshots,
)

# Columns loaded into each table (the DataFrames carry extra columns that
# are useful in the CSV but are not part of the required schema).
CRYPTO_COLUMNS = ["crypto_id", "coin_name", "symbol", "category",
                  "genesis_date", "source", "created_at"]

SNAPSHOT_COLUMNS = [
    "crypto_id", "quote_currency", "current_price", "market_cap",
    "market_cap_rank", "total_volume", "high_24h", "low_24h",
    "price_change_24h", "price_change_percentage_24h",
    "circulating_supply", "total_supply", "max_supply",
    "last_updated", "extracted_at",
]

HISTORY_COLUMNS = ["crypto_id", "quote_currency", "recorded_at", "price",
                   "market_cap", "total_volume", "daily_return_percentage"]

LOG_COLUMNS = ["source_name", "endpoint", "crypto_id", "extraction_status",
               "records_extracted", "extraction_timestamp", "error_message"]


# ---------------------------------------------------------------------
# Value conversion
# ---------------------------------------------------------------------
def _to_python(value: Any) -> Any:
    """Convert pandas / numpy values into plain Python for the driver."""
    if value is None:
        return None
    if isinstance(value, float) and math.isnan(value):
        return None
    if value is pd.NaT:
        return None
    # pandas missing values (pd.NA and friends)
    try:
        if pd.isna(value):
            return None
    except (TypeError, ValueError):
        pass
    if isinstance(value, pd.Timestamp):
        return value.to_pydatetime()
    if isinstance(value, dt.datetime):
        return value
    if isinstance(value, dt.date) and not isinstance(value, dt.datetime):
        return value
    if hasattr(value, "item"):  # numpy scalar
        return value.item()
    return value


def frame_to_records(frame: pd.DataFrame, columns: Sequence[str]) -> list[dict]:
    """Turn a DataFrame into a list of dicts with plain Python values."""
    if frame.empty:
        return []
    subset = frame[[c for c in columns if c in frame.columns]]
    records = []
    for row in subset.to_dict(orient="records"):
        records.append({key: _to_python(value) for key, value in row.items()})
    return records


# ---------------------------------------------------------------------
# Portable upsert
# ---------------------------------------------------------------------
def _insert_builder(engine: Engine):
    """Return the dialect insert() that supports ON CONFLICT."""
    dialect = engine.dialect.name
    if dialect == "postgresql":
        from sqlalchemy.dialects.postgresql import insert
        return insert
    if dialect == "sqlite":
        from sqlalchemy.dialects.sqlite import insert
        return insert
    return None


def upsert(
    engine: Engine,
    table: Table,
    rows: list[dict],
    index_elements: Sequence[str],
    update_columns: Sequence[str],
) -> int:
    """Insert rows, updating existing ones that collide on index_elements.

    Returns the number of rows sent (not the number of changed rows, which
    differs between database engines).
    """
    if not rows:
        return 0

    insert = _insert_builder(engine)

    with engine.begin() as connection:
        if insert is None:  # very old / unusual backend: plain insert
            connection.execute(table.insert(), rows)
            return len(rows)

        statement = insert(table).values(rows)
        if update_columns:
            statement = statement.on_conflict_do_update(
                index_elements=list(index_elements),
                set_={col: getattr(statement.excluded, col) for col in update_columns},
            )
        else:
            statement = statement.on_conflict_do_nothing(
                index_elements=list(index_elements)
            )
        connection.execute(statement)

    return len(rows)


# ---------------------------------------------------------------------
# Table loaders
# ---------------------------------------------------------------------
def load_cryptocurrencies(engine: Engine, frame: pd.DataFrame) -> int:
    """Load the coin dimension table."""
    if frame.empty:
        return 0
    rows = frame_to_records(frame, CRYPTO_COLUMNS)
    return upsert(
        engine, cryptocurrencies, rows,
        index_elements=["crypto_id"],
        update_columns=["coin_name", "symbol", "category", "genesis_date", "source"],
    )


def load_market_snapshots(engine: Engine, frame: pd.DataFrame) -> int:
    """Load current market snapshots."""
    if frame.empty:
        return 0
    rows = frame_to_records(frame, SNAPSHOT_COLUMNS)
    return upsert(
        engine, market_snapshots, rows,
        index_elements=["crypto_id", "quote_currency", "extracted_at"],
        update_columns=[
            "current_price", "market_cap", "market_cap_rank", "total_volume",
            "high_24h", "low_24h", "price_change_24h",
            "price_change_percentage_24h", "circulating_supply",
            "total_supply", "max_supply", "last_updated",
        ],
    )


def load_historical_prices(engine: Engine, frame: pd.DataFrame) -> int:
    """Load historical observations."""
    if frame.empty:
        return 0
    rows = frame_to_records(frame, HISTORY_COLUMNS)
    return upsert(
        engine, historical_prices, rows,
        index_elements=["crypto_id", "quote_currency", "recorded_at"],
        update_columns=["price", "market_cap", "total_volume",
                        "daily_return_percentage"],
    )


def log_extraction(engine: Engine, entries: Iterable[dict]) -> int:
    """Write extraction log rows."""
    rows = []
    for entry in entries:
        record = {key: _to_python(entry.get(key)) for key in LOG_COLUMNS}
        record["records_extracted"] = record.get("records_extracted") or 0
        rows.append(record)
    if not rows:
        return 0
    with engine.begin() as connection:
        connection.execute(extraction_logs.insert(), rows)
    return len(rows)


def build_log_entries(summary: dict) -> list[dict]:
    """Convert an extraction summary into extraction_logs rows."""
    timestamp = summary.get("extraction_timestamp") or dt.datetime.now(dt.timezone.utc)
    if isinstance(timestamp, str):
        timestamp = dt.datetime.fromisoformat(timestamp.replace("Z", "+00:00"))

    entries = []
    for item in summary.get("endpoints", []):
        endpoint = item.get("endpoint", "")
        crypto_id = None
        if endpoint.startswith("/coins/") and "/market_chart" in endpoint:
            crypto_id = endpoint.split("/coins/")[1].split("/")[0]
        elif endpoint == "/coins/{id}":
            crypto_id = None

        entries.append({
            "source_name": summary.get("source_name", "CoinGecko"),
            "endpoint": endpoint,
            "crypto_id": crypto_id,
            "extraction_status": item.get("status", "failed"),
            "records_extracted": item.get("records", 0),
            "extraction_timestamp": timestamp,
            "error_message": (item.get("error") or None),
        })

    # errors that did not belong to a listed endpoint still get a row
    for error in summary.get("errors", []):
        entries.append({
            "source_name": summary.get("source_name", "CoinGecko"),
            "endpoint": "unknown",
            "crypto_id": None,
            "extraction_status": "failed",
            "records_extracted": 0,
            "extraction_timestamp": timestamp,
            "error_message": str(error)[:500],
        })

    return entries


def load_all(
    engine: Engine,
    metadata_frame: pd.DataFrame,
    market_frame: pd.DataFrame,
    history_frame: pd.DataFrame,
    extraction_summary: dict | None = None,
) -> dict[str, int]:
    """Load every table in dependency order and return row counts."""
    counts: dict[str, int] = {}

    # 1. dimension table first - the fact tables have foreign keys to it
    counts["cryptocurrencies"] = load_cryptocurrencies(engine, metadata_frame)

    # 2. fact tables
    counts["market_snapshots"] = load_market_snapshots(engine, market_frame)
    counts["historical_prices"] = load_historical_prices(engine, history_frame)

    # 3. audit table
    if extraction_summary:
        counts["extraction_logs"] = log_extraction(
            engine, build_log_entries(extraction_summary)
        )

    return counts


def table_row_counts(engine: Engine) -> dict[str, int]:
    """Count the rows actually present in each table."""
    counts = {}
    with engine.connect() as connection:
        for table in (cryptocurrencies, market_snapshots,
                      historical_prices, extraction_logs):
            counts[table.name] = connection.execute(
                select(func.count()).select_from(table)
            ).scalar_one()
    return counts


# ---------------------------------------------------------------------
# SQL analysis
# ---------------------------------------------------------------------
def split_sql_statements(sql_text: str) -> list[tuple[str, str]]:
    """Split a .sql file into (title, statement) pairs.

    The splitter works line by line rather than on raw semicolons, because
    a semicolon can legitimately appear inside a comment. Comment lines are
    dropped from the statement but a line starting with "-- Q" is kept as
    the title of the statement that follows it.
    """
    results: list[tuple[str, str]] = []
    title = ""
    buffer: list[str] = []

    def flush() -> None:
        nonlocal title, buffer
        statement = "\n".join(buffer).strip().rstrip(";").strip()
        if statement:
            results.append((title or f"Query {len(results) + 1}", statement))
        buffer = []
        title = ""

    for raw_line in sql_text.splitlines():
        stripped = raw_line.strip()

        if stripped.startswith("--"):
            if stripped.upper().startswith("-- Q") and not buffer:
                title = stripped.lstrip("- ").strip()
            continue

        if not stripped:
            if buffer:
                buffer.append("")
            continue

        buffer.append(raw_line)
        if stripped.endswith(";"):
            flush()

    flush()
    return results


def run_business_queries(
    engine: Engine, sql_path: Path | None = None
) -> list[tuple[str, pd.DataFrame]]:
    """Execute every statement in sql/business_queries.sql.

    Returns a list of (title, DataFrame). A failing statement is reported
    and skipped rather than aborting the whole analysis.
    """
    sql_path = Path(sql_path) if sql_path is not None else config.BUSINESS_SQL_FILE
    sql_text = sql_path.read_text(encoding="utf-8")

    results: list[tuple[str, pd.DataFrame]] = []
    # Each statement gets its own connection so that one failing query
    # cannot abort the transaction of the queries after it.
    for title, statement in split_sql_statements(sql_text):
        try:
            with engine.connect() as connection:
                frame = pd.read_sql_query(statement, connection)
            results.append((title, frame))
        except Exception as exc:  # noqa: BLE001 - keep going
            print(f"  [warn] {title} failed: {str(exc).splitlines()[0]}")
            results.append((title, pd.DataFrame({"error": [str(exc).splitlines()[0]]})))
    return results
