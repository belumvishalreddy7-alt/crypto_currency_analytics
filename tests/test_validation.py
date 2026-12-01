"""
tests/test_validation.py
========================
Validation tests: which rows are accepted, which are rejected, and
whether the rejection reason is recorded.
"""

from __future__ import annotations

import pandas as pd

from transformation import cleaning, validation


def _clean(records):
    return cleaning.clean_market_data(records)


def test_all_valid_rows_pass(sample_market_records):
    frame = _clean(sample_market_records)
    valid, rejected, checks = validation.validate_market_data(frame)

    assert len(valid) == 2
    assert rejected.empty
    assert all(check["passed"] for check in checks)


def test_negative_price_is_rejected(sample_market_records):
    records = [dict(sample_market_records[0], current_price=-5.0)]
    valid, rejected, _ = validation.validate_market_data(_clean(records))

    assert valid.empty
    assert len(rejected) == 1
    assert "greater than zero" in rejected.loc[0, "rejection_reason"]


def test_zero_market_cap_is_rejected(sample_market_records):
    records = [dict(sample_market_records[0], market_cap=0)]
    valid, rejected, _ = validation.validate_market_data(_clean(records))

    assert valid.empty
    assert "market_cap" in rejected.loc[0, "rejection_reason"]


def test_negative_volume_is_rejected(sample_market_records):
    records = [dict(sample_market_records[0], total_volume=-1)]
    valid, rejected, _ = validation.validate_market_data(_clean(records))

    assert valid.empty
    assert "negative" in rejected.loc[0, "rejection_reason"]


def test_high_below_low_is_rejected(sample_market_records):
    records = [dict(sample_market_records[0], high_24h=100.0, low_24h=200.0)]
    valid, rejected, _ = validation.validate_market_data(_clean(records))

    assert valid.empty
    assert "high_24h" in rejected.loc[0, "rejection_reason"]


def test_price_outside_24h_range_is_rejected(sample_market_records):
    records = [dict(sample_market_records[0],
                    current_price=999999.0, high_24h=61407.0, low_24h=57848.0)]
    valid, rejected, _ = validation.validate_market_data(_clean(records))

    assert valid.empty
    assert "range" in rejected.loc[0, "rejection_reason"]


def test_missing_price_is_rejected(sample_market_records):
    records = [dict(sample_market_records[0], current_price=None)]
    valid, rejected, _ = validation.validate_market_data(_clean(records))

    assert valid.empty
    assert "current_price" in rejected.loc[0, "rejection_reason"]


def test_one_bad_row_does_not_remove_good_rows(sample_market_records):
    records = sample_market_records + [
        dict(sample_market_records[0], id="broken", current_price=-1)
    ]
    valid, rejected, _ = validation.validate_market_data(_clean(records))

    assert len(valid) == 2
    assert len(rejected) == 1


def test_history_validation_rejects_non_positive_price(sample_history_payload):
    frame = cleaning.clean_history_for_coin("bitcoin", sample_history_payload)
    frame.loc[0, "price"] = 0

    valid, rejected = validation.validate_history(frame)

    assert len(valid) == 2
    assert len(rejected) == 1
    assert "price" in rejected.loc[0, "rejection_reason"]


def test_history_validation_removes_duplicate_observations(sample_history_payload):
    frame = cleaning.clean_history_for_coin("bitcoin", sample_history_payload)
    duplicated = pd.concat([frame, frame.iloc[[0]]], ignore_index=True)

    valid, rejected = validation.validate_history(duplicated)

    assert len(valid) == 3
    assert len(rejected) == 1
    assert "duplicate" in rejected.loc[0, "rejection_reason"]


def test_empty_market_frame_is_handled():
    empty = pd.DataFrame(columns=["crypto_id", "current_price", "market_cap",
                                  "total_volume", "high_24h", "low_24h",
                                  "price_change_percentage_24h",
                                  "market_cap_rank", "last_updated"])
    valid, rejected, checks = validation.validate_market_data(empty)

    assert valid.empty and rejected.empty
    assert checks == []
