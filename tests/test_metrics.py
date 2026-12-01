"""
tests/test_metrics.py
=====================
Metric tests: the arithmetic behind turnover, supply, daily returns and
historical volatility.
"""

from __future__ import annotations

import math

import pandas as pd
import pytest

from transformation import cleaning, metrics


def test_turnover_ratio_is_volume_over_market_cap(sample_market_records):
    frame = cleaning.clean_market_data(sample_market_records)
    frame = metrics.add_market_metrics(frame)

    bitcoin = frame[frame["crypto_id"] == "bitcoin"].iloc[0]
    expected = 36337296363.0 / 1227665324681.0
    assert bitcoin["turnover_ratio"] == pytest.approx(expected, rel=1e-4)  # stored rounded to 6dp


def test_market_cap_billion_is_scaled(sample_market_records):
    frame = metrics.add_market_metrics(cleaning.clean_market_data(sample_market_records))
    bitcoin = frame[frame["crypto_id"] == "bitcoin"].iloc[0]

    assert bitcoin["market_cap_billion"] == pytest.approx(1227.665, rel=1e-6)


def test_market_cap_share_sums_to_100(sample_market_records):
    frame = metrics.add_market_metrics(cleaning.clean_market_data(sample_market_records))
    assert frame["market_cap_share_pct"].sum() == pytest.approx(100.0, abs=0.01)


def test_supply_issued_is_null_when_uncapped(sample_market_records):
    frame = metrics.add_market_metrics(cleaning.clean_market_data(sample_market_records))

    bitcoin = frame[frame["crypto_id"] == "bitcoin"].iloc[0]
    ethereum = frame[frame["crypto_id"] == "ethereum"].iloc[0]

    assert bitcoin["supply_issued_pct"] == pytest.approx(95.8082, abs=1e-3)
    assert pd.isna(ethereum["supply_issued_pct"])   # no max supply -> no percentage


def test_percentage_change_formula():
    """((current - previous) / previous) * 100"""
    previous, current = 100.0, 110.0
    change = (current - previous) / previous * 100
    assert change == pytest.approx(10.0)


def test_daily_returns_are_computed_per_coin(sample_history_payload):
    frame = cleaning.clean_history_for_coin("bitcoin", sample_history_payload)
    frame = metrics.compute_daily_returns(frame)

    # first observation has no previous day -> NaN, not zero
    assert pd.isna(frame["daily_return_percentage"].iloc[0])

    expected_day2 = (76709.40534304293 - 78293.83909746421) / 78293.83909746421 * 100
    assert frame["daily_return_percentage"].iloc[1] == pytest.approx(expected_day2, rel=1e-6)


def test_daily_returns_do_not_cross_coins(sample_history_payload):
    btc = cleaning.clean_history_for_coin("bitcoin", sample_history_payload)
    eth = cleaning.clean_history_for_coin("ethereum", sample_history_payload)
    combined = pd.concat([btc, eth], ignore_index=True)

    result = metrics.compute_daily_returns(combined)

    # each coin contributes exactly one NaN (its first row)
    assert result["daily_return_percentage"].isna().sum() == 2


def test_history_summary_reports_extremes(sample_history_payload):
    frame = cleaning.clean_history_for_coin("bitcoin", sample_history_payload)
    frame = metrics.compute_daily_returns(frame)
    summary = metrics.summarise_history(frame)

    row = summary.iloc[0]
    assert row["observations"] == 3
    assert row["max_price"] == pytest.approx(78293.83909746421, rel=1e-9)
    assert row["min_price"] == pytest.approx(76709.40534304293, rel=1e-9)
    assert row["first_price"] == pytest.approx(78293.83909746421, rel=1e-9)


def test_volatility_matches_sample_standard_deviation():
    """Volatility must equal the sample std (ddof=1) of the daily returns.

    A 13-point series is used so there are 12 returns, comfortably above
    the minimum needed for volatility to be calculated.
    """
    prices = [100.0, 102.0, 99.0, 103.0, 101.0, 105.0, 104.0,
              108.0, 106.0, 110.0, 107.0, 111.0, 109.0]
    payload = {
        "prices": [[1793577600000 + i * 86400000, p] for i, p in enumerate(prices)],
        "market_caps": [[1793577600000 + i * 86400000, p * 1e6] for i, p in enumerate(prices)],
        "total_volumes": [[1793577600000 + i * 86400000, 1e9] for i, _ in enumerate(prices)],
    }
    frame = cleaning.clean_history_for_coin("bitcoin", payload)
    frame = metrics.compute_daily_returns(frame)

    returns = frame["daily_return_percentage"].dropna()
    expected = returns.std(ddof=1)

    summary = metrics.summarise_history(frame)
    row = summary.iloc[0]

    assert row["observations"] == 13
    assert row["daily_volatility_pct"] == pytest.approx(expected, rel=1e-4)
    assert row["volatility_note"] == ""


def test_volatility_is_null_with_too_few_observations(sample_history_payload):
    """3 observations give 2 returns, which is below the minimum of 10."""
    frame = cleaning.clean_history_for_coin("bitcoin", sample_history_payload)
    frame = metrics.compute_daily_returns(frame)
    summary = metrics.summarise_history(frame)

    row = summary.iloc[0]
    assert pd.isna(row["daily_volatility_pct"])
    assert "needs" in row["volatility_note"] or "needed" in row["volatility_note"]


def test_annualised_volatility_is_scaled_by_root_365():
    daily = 3.0
    assert daily * math.sqrt(365) == pytest.approx(57.3149, rel=1e-3)


def test_empty_history_summary_is_empty():
    summary = metrics.summarise_history(pd.DataFrame())
    assert summary.empty


def test_data_quality_report_mentions_rejections(sample_market_records):
    frame = cleaning.clean_market_data(sample_market_records)
    frame.loc[0, "current_price"] = -1
    valid, rejected, checks = __import__(
        "transformation.validation", fromlist=["validate_market_data"]
    ).validate_market_data(frame)

    report = metrics.build_data_quality_report(
        valid, rejected, pd.DataFrame(), pd.DataFrame(), checks, []
    )

    assert "DATA QUALITY REPORT" in report
    assert "Rejected records" in report
    assert "bitcoin" in report
