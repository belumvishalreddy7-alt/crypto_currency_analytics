"""
transformation/metrics.py
=========================
Derived metrics calculated with pandas.

Definitions used throughout the project (stated explicitly because they
must be reproducible):

Percentage price change
    ((current_price - previous_price) / previous_price) * 100

Daily return (historical)
    ((price_today - price_yesterday) / price_yesterday) * 100
    The first observation of each coin has no previous day, so its return
    is NaN - not zero.

Historical volatility
    The sample standard deviation (ddof=1) of the daily returns, in
    percentage points. It measures how much the price typically moves per
    day, so a value of 3.0 means a typical daily swing of about 3%.
    It is only calculated when there are at least
    config.MIN_OBSERVATIONS_FOR_VOLATILITY daily returns, otherwise the
    result is NaN and the report says why.
    An annualised figure (daily_volatility * sqrt(365)) is also provided
    because crypto trades every day.
"""

from __future__ import annotations

import math

import pandas as pd

import config

TRADING_DAYS_PER_YEAR = 365


# ---------------------------------------------------------------------
# Current market snapshot metrics
# ---------------------------------------------------------------------
def add_market_metrics(frame: pd.DataFrame) -> pd.DataFrame:
    """Add derived columns to the current market snapshot."""
    if frame.empty:
        return frame

    frame = frame.copy()

    # Readable magnitudes: 1,227,665,324,681 is easy to misread.
    frame["market_cap_billion"] = (frame["market_cap"] / 1_000_000_000).round(3)

    # Turnover: how much of the market cap trades per day. Scale-free.
    frame["turnover_ratio"] = (
        frame["total_volume"] / frame["market_cap"]
    ).round(6)

    # Share of the maximum supply already circulating (NaN when uncapped).
    frame["supply_issued_pct"] = (
        frame["circulating_supply"] / frame["max_supply"] * 100
    ).round(4)

    # Share of the tracked market. NaN when market_cap is unusable.
    total_cap = frame["market_cap"].sum()
    if total_cap and not math.isnan(total_cap):
        frame["market_cap_share_pct"] = (frame["market_cap"] / total_cap * 100).round(4)
    else:
        frame["market_cap_share_pct"] = pd.NA

    return frame


# ---------------------------------------------------------------------
# Historical metrics
# ---------------------------------------------------------------------
def compute_daily_returns(frame: pd.DataFrame) -> pd.DataFrame:
    """Add `daily_return_percentage` to a long historical DataFrame.

    Rows are sorted per coin by recorded_at, then pct_change is applied
    within each coin group. The first row of each coin stays NaN.
    """
    if frame.empty:
        return frame

    frame = frame.sort_values(["crypto_id", "recorded_at"]).copy()
    frame["daily_return_percentage"] = (
        frame.groupby("crypto_id")["price"]
        .pct_change(fill_method=None)
        .mul(100)
        .round(6)
    )
    return frame.reset_index(drop=True)


def summarise_history(frame: pd.DataFrame) -> pd.DataFrame:
    """One summary row per coin: averages, extremes, volatility.

    Coins with too few observations for volatility get NaN there, and
    `volatility_note` explains why.
    """
    if frame.empty:
        return pd.DataFrame(columns=[
            "crypto_id", "observations", "first_observation", "last_observation",
            "avg_price", "max_price", "min_price", "avg_volume",
            "first_price", "last_price", "period_change_pct",
            "daily_volatility_pct", "annualised_volatility_pct", "volatility_note",
        ])

    if "daily_return_percentage" not in frame.columns:
        frame = compute_daily_returns(frame)

    rows = []
    for coin_id, group in frame.groupby("crypto_id", sort=True):
        group = group.sort_values("recorded_at")
        returns = group["daily_return_percentage"].dropna()

        if len(returns) >= config.MIN_OBSERVATIONS_FOR_VOLATILITY:
            volatility = float(returns.std(ddof=1))
            annualised = volatility * math.sqrt(TRADING_DAYS_PER_YEAR)
            note = ""
        else:
            volatility = float("nan")
            annualised = float("nan")
            note = (f"only {len(returns)} daily returns; "
                    f"at least {config.MIN_OBSERVATIONS_FOR_VOLATILITY} needed")

        first_price = float(group["price"].iloc[0])
        last_price = float(group["price"].iloc[-1])
        period_change = (
            (last_price - first_price) / first_price * 100 if first_price else float("nan")
        )

        rows.append({
            "crypto_id": coin_id,
            "observations": int(len(group)),
            "first_observation": group["recorded_at"].iloc[0],
            "last_observation": group["recorded_at"].iloc[-1],
            "avg_price": round(float(group["price"].mean()), 8),
            "max_price": round(float(group["price"].max()), 8),
            "min_price": round(float(group["price"].min()), 8),
            "avg_volume": round(float(group["total_volume"].mean()), 2)
            if group["total_volume"].notna().any() else float("nan"),
            "first_price": round(first_price, 8),
            "last_price": round(last_price, 8),
            "period_change_pct": round(period_change, 4),
            "daily_volatility_pct": round(volatility, 6) if not math.isnan(volatility) else float("nan"),
            "annualised_volatility_pct": round(annualised, 4) if not math.isnan(annualised) else float("nan"),
            "volatility_note": note,
        })

    return pd.DataFrame(rows).sort_values("crypto_id").reset_index(drop=True)


def build_data_quality_report(
    market_valid: pd.DataFrame,
    market_rejected: pd.DataFrame,
    history_valid: pd.DataFrame,
    history_rejected: pd.DataFrame,
    checks: list[dict],
    missing_history: list[str],
) -> str:
    """Build the plain-text data quality report."""
    lines: list[str] = []
    add = lines.append

    add("=" * 70)
    add(" DATA QUALITY REPORT")
    add("=" * 70)
    add("")

    add("1. CURRENT MARKET SNAPSHOT")
    add("-" * 70)
    add(f"   Valid rows      : {len(market_valid)}")
    add(f"   Rejected rows   : {len(market_rejected)}")
    add(f"   Quote currency  : {config.VS_CURRENCY.upper()}")
    add("")
    add("   Validation rules:")
    for check in checks:
        status = "PASS" if check["passed"] else "FAIL"
        add(f"     [{status}] {check['rule']:<32} {check['description']}")
    add("")

    if not market_rejected.empty:
        add("   Rejected records:")
        for _, row in market_rejected.iterrows():
            add(f"     - {row['crypto_id']}: {row[REJECTED_LABEL]}")
        add("")

    add("2. HISTORICAL PRICE DATA")
    add("-" * 70)
    add(f"   Valid observations   : {len(history_valid)}")
    add(f"   Rejected observations: {len(history_rejected)}")
    if not history_valid.empty:
        coins = history_valid["crypto_id"].nunique()
        add(f"   Coins with history   : {coins}")
        add(f"   Earliest observation : {history_valid['recorded_at'].min()}")
        add(f"   Latest observation   : {history_valid['recorded_at'].max()}")
    if missing_history:
        add(f"   Coins without history: {', '.join(missing_history)}")
    add("")

    add("3. NULL VALUES KEPT AS UNKNOWN (not replaced with 0)")
    add("-" * 70)
    if not market_valid.empty:
        for column in ("max_supply", "total_supply", "price_change_percentage_24h"):
            if column in market_valid.columns:
                nulls = int(market_valid[column].isna().sum())
                add(f"   {column:<28} {nulls} null(s) of {len(market_valid)}")
    add("")

    add("4. NOTES")
    add("-" * 70)
    add("   * A null max_supply means the coin has no hard supply cap.")
    add("   * Historical volatility needs at least")
    add(f"     {config.MIN_OBSERVATIONS_FOR_VOLATILITY} daily returns per coin and is reported as null otherwise.")
    add("   * The historical window is the last")
    add(f"     {config.HISTORY_DAYS} days as returned by CoinGecko, not the full history of the asset.")
    add("")
    add("=" * 70)

    return "\n".join(lines)


REJECTED_LABEL = "rejection_reason"
