"""
tests/test_database.py
======================
Database tests. These run against a temporary SQLite database, so they
need no PostgreSQL server. The same SQLAlchemy code path is used by the
real pipeline.
"""

from __future__ import annotations

import datetime as dt

import pandas as pd
import pytest
from sqlalchemy import inspect, select, func

import config
from database import load_data, schema
from transformation import cleaning, metrics


# ---------------------------------------------------------------------
# Schema
# ---------------------------------------------------------------------
def test_schema_creates_all_tables(sqlite_engine):
    tables = set(inspect(sqlite_engine).get_table_names())
    assert tables == {"cryptocurrencies", "market_snapshots",
                      "historical_prices", "extraction_logs"}


def test_schema_has_primary_keys(sqlite_engine):
    inspector = inspect(sqlite_engine)
    for table in ("cryptocurrencies", "market_snapshots",
                  "historical_prices", "extraction_logs"):
        assert inspector.get_pk_constraint(table)["constrained_columns"]


def test_schema_has_foreign_keys(sqlite_engine):
    inspector = inspect(sqlite_engine)
    snapshots = inspector.get_foreign_keys("market_snapshots")
    history = inspector.get_foreign_keys("historical_prices")

    assert any(fk["referred_table"] == "cryptocurrencies" for fk in snapshots)
    assert any(fk["referred_table"] == "cryptocurrencies" for fk in history)


def test_schema_has_unique_constraints(sqlite_engine):
    inspector = inspect(sqlite_engine)
    snapshot_uniques = inspector.get_unique_constraints("market_snapshots")
    history_uniques = inspector.get_unique_constraints("historical_prices")

    assert any(set(u["column_names"]) ==
               {"crypto_id", "quote_currency", "extracted_at"}
               for u in snapshot_uniques)
    assert any(set(u["column_names"]) ==
               {"crypto_id", "quote_currency", "recorded_at"}
               for u in history_uniques)


# ---------------------------------------------------------------------
# Loading
# ---------------------------------------------------------------------
@pytest.fixture
def loaded_frames(sample_market_records, sample_history_payload, sample_metadata):
    market = metrics.add_market_metrics(cleaning.clean_market_data(sample_market_records))
    history = cleaning.clean_history_for_coin("bitcoin", sample_history_payload)
    history = metrics.compute_daily_returns(history)
    metadata_frame = cleaning.clean_metadata(sample_metadata, ["bitcoin", "ethereum"])
    metadata_frame["created_at"] = pd.Timestamp.now(tz="UTC")
    return metadata_frame, market, history


def test_load_all_inserts_every_table(sqlite_engine, loaded_frames):
    metadata_frame, market, history = loaded_frames

    counts = load_data.load_all(sqlite_engine, metadata_frame, market, history)

    assert counts["cryptocurrencies"] == 2
    assert counts["market_snapshots"] == 2
    assert counts["historical_prices"] == 3

    actual = load_data.table_row_counts(sqlite_engine)
    assert actual["cryptocurrencies"] == 2
    assert actual["historical_prices"] == 3


def test_loading_twice_does_not_duplicate(sqlite_engine, loaded_frames):
    metadata_frame, market, history = loaded_frames

    load_data.load_all(sqlite_engine, metadata_frame, market, history)
    load_data.load_all(sqlite_engine, metadata_frame, market, history)

    counts = load_data.table_row_counts(sqlite_engine)
    assert counts["cryptocurrencies"] == 2
    assert counts["market_snapshots"] == 2
    assert counts["historical_prices"] == 3


def test_loading_again_updates_values(sqlite_engine, loaded_frames):
    metadata_frame, market, history = loaded_frames
    load_data.load_all(sqlite_engine, metadata_frame, market, history)

    changed = market.copy()
    changed.loc[changed["crypto_id"] == "bitcoin", "current_price"] = 99999.0
    load_data.load_all(sqlite_engine, metadata_frame, changed, history)

    with sqlite_engine.connect() as connection:
        price = connection.execute(
            select(schema.market_snapshots.c.current_price)
            .where(schema.market_snapshots.c.crypto_id == "bitcoin")
        ).scalar_one()

    assert float(price) == pytest.approx(99999.0)


def test_nulls_are_stored_as_sql_null(sqlite_engine, loaded_frames):
    metadata_frame, market, history = loaded_frames
    load_data.load_all(sqlite_engine, metadata_frame, market, history)

    with sqlite_engine.connect() as connection:
        value = connection.execute(
            select(schema.market_snapshots.c.max_supply)
            .where(schema.market_snapshots.c.crypto_id == "ethereum")
        ).scalar_one()

    assert value is None


def test_extraction_logs_are_written(sqlite_engine):
    summary = {
        "source_name": "CoinGecko",
        "extraction_timestamp": "2026-12-01T15:00:00Z",
        "endpoints": [
            {"endpoint": "/ping", "status": "success", "records": 0},
            {"endpoint": "/coins/markets", "status": "success", "records": 10},
            {"endpoint": "/coins/bitcoin/market_chart", "status": "failed",
             "records": 0, "error": "timeout"},
        ],
        "errors": ["metadata bitcoin: timeout"],
    }

    written = load_data.log_extraction(sqlite_engine,
                                       load_data.build_log_entries(summary))

    assert written == 4
    with sqlite_engine.connect() as connection:
        total = connection.execute(
            select(func.count()).select_from(schema.extraction_logs)
        ).scalar_one()
    assert total == 4


def test_frame_to_records_converts_nan_to_none():
    frame = pd.DataFrame([{"a": 1.0, "b": float("nan"), "c": pd.NaT}])
    records = load_data.frame_to_records(frame, ["a", "b", "c"])

    assert records[0]["a"] == 1.0
    assert records[0]["b"] is None
    assert records[0]["c"] is None


# ---------------------------------------------------------------------
# SQL file parsing
# ---------------------------------------------------------------------
def test_split_sql_statements_extracts_titles():
    sql = """
    -- Q1. First query.
    SELECT 1;

    -- Q2. Second query with a semicolon in this comment; really.
    SELECT 2;
    """
    statements = load_data.split_sql_statements(sql)

    assert len(statements) == 2
    assert statements[0][0].startswith("Q1.")
    assert statements[1][0].startswith("Q2.")
    assert statements[0][1].strip() == "SELECT 1"


def test_split_sql_ignores_pure_comments():
    statements = load_data.split_sql_statements("-- only a comment\n")
    assert statements == []


def test_business_sql_file_has_at_least_fifteen_queries():
    sql_text = config.BUSINESS_SQL_FILE.read_text(encoding="utf-8")
    statements = load_data.split_sql_statements(sql_text)
    assert len(statements) >= 15
