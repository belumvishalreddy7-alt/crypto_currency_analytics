"""
tests/test_cleaning.py
======================
Cleaning tests: column mapping, de-duplication, type conversion,
standardisation, history merging and metadata shaping.
"""

from __future__ import annotations

import pandas as pd
import pytest

from transformation import cleaning


def test_market_columns_are_renamed(sample_market_records):
    frame = cleaning.clean_market_data(sample_market_records)

    assert "crypto_id" in frame.columns
    assert "coin_name" in frame.columns
    assert "current_price" in frame.columns
    assert "id" not in frame.columns          # raw name is gone
    assert "price_change_percentage_24h" in frame.columns


def test_duplicate_coins_are_removed(sample_market_records):
    duplicated = sample_market_records + [sample_market_records[0]]
    frame = cleaning.clean_market_data(duplicated)

    assert len(frame) == 2
    assert frame["crypto_id"].is_unique


def test_symbols_and_names_are_standardised(sample_market_records):
    records = [dict(sample_market_records[0], symbol=" btc ", name="  Bitcoin  ")]
    frame = cleaning.clean_market_data(records)

    assert frame.loc[0, "symbol"] == "BTC"
    assert frame.loc[0, "coin_name"] == "Bitcoin"


def test_numeric_columns_are_typed(sample_market_records):
    frame = cleaning.clean_market_data(sample_market_records)

    assert pd.api.types.is_numeric_dtype(frame["current_price"])
    assert pd.api.types.is_numeric_dtype(frame["market_cap"])


def test_unparseable_numbers_become_na_not_zero(sample_market_records):
    records = [dict(sample_market_records[0], current_price="not-a-number")]
    frame = cleaning.clean_market_data(records)

    assert pd.isna(frame.loc[0, "current_price"])
    assert frame.loc[0, "current_price"] != 0


def test_missing_max_supply_stays_null(sample_market_records):
    frame = cleaning.clean_market_data(sample_market_records)
    ethereum = frame[frame["crypto_id"] == "ethereum"].iloc[0]

    assert pd.isna(ethereum["max_supply"])


def test_last_updated_becomes_utc_datetime(sample_market_records):
    frame = cleaning.clean_market_data(sample_market_records)
    value = frame.loc[0, "last_updated"]

    assert isinstance(value, pd.Timestamp)
    assert value.tz is not None
    assert value.year == 2026


def test_quote_currency_is_added(sample_market_records):
    frame = cleaning.clean_market_data(sample_market_records)
    assert frame["quote_currency"].iloc[0] == "USD"


def test_empty_input_returns_empty_frame():
    frame = cleaning.clean_market_data([])
    assert frame.empty


def test_history_arrays_are_merged(sample_history_payload):
    frame = cleaning.clean_history_for_coin("bitcoin", sample_history_payload)

    assert len(frame) == 3
    assert list(frame.columns) == ["crypto_id", "quote_currency", "recorded_at",
                                   "price", "market_cap", "total_volume"]
    assert frame["crypto_id"].unique().tolist() == ["bitcoin"]
    assert frame["recorded_at"].is_monotonic_increasing


def test_history_timestamps_are_converted(sample_history_payload):
    frame = cleaning.clean_history_for_coin("bitcoin", sample_history_payload)
    first = frame["recorded_at"].iloc[0]

    assert isinstance(first, pd.Timestamp)
    assert first.tz is not None
    assert first.year == 2026


def test_duplicate_history_timestamps_are_removed(sample_history_payload):
    payload = {
        "prices": sample_history_payload["prices"] + [sample_history_payload["prices"][0]],
        "market_caps": sample_history_payload["market_caps"],
        "total_volumes": sample_history_payload["total_volumes"],
    }
    frame = cleaning.clean_history_for_coin("bitcoin", payload)

    assert len(frame) == 3
    assert not frame.duplicated(subset=["crypto_id", "recorded_at"]).any()


def test_empty_history_returns_empty_frame():
    frame = cleaning.clean_history_for_coin("bitcoin", {"prices": []})
    assert frame.empty


def test_metadata_uses_primary_category(sample_metadata):
    frame = cleaning.clean_metadata(sample_metadata, ["bitcoin", "ethereum"])

    assert len(frame) == 2
    bitcoin = frame[frame["crypto_id"] == "bitcoin"].iloc[0]
    assert bitcoin["category"] == "Smart Contract Platform"
    assert str(bitcoin["genesis_date"]) == "2009-01-03"
    assert bitcoin["symbol"] == "BTC"


def test_metadata_handles_missing_category():
    frame = cleaning.clean_metadata({"bitcoin": {"id": "bitcoin", "name": "Bitcoin"}},
                                    ["bitcoin"])
    assert frame.loc[0, "category"] is None


def test_save_csv_writes_file(tmp_path):
    frame = pd.DataFrame({"a": [1, 2]})
    path = cleaning.save_csv(frame, "out.csv", tmp_path)
    assert path.exists()
    assert pd.read_csv(path)["a"].tolist() == [1, 2]
