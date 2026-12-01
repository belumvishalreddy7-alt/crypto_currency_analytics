"""
visualization/charts.py
=======================
Static Matplotlib charts. No dashboard, no web frontend.

Every chart is built from the cleaned data produced by the pipeline, so
no chart can contain a value that did not come from the API. If the data
a chart needs is missing, the chart is skipped and the reason is returned
to the caller instead of drawing an empty or misleading picture.

Charts produced
---------------
 1. current_prices.png            current price by coin (log scale)
 2. market_cap.png                market capitalisation by coin
 3. volume_24h.png                24h trading volume by coin
 4. price_change_24h.png          24h percentage change by coin
 5. history_bitcoin.png           Bitcoin price trend
 6. history_ethereum.png          Ethereum price trend
 7. history_comparison.png        all coins indexed to 100 at the start
 8. history_avg_price.png         historical average price by coin
 9. history_volume.png            daily traded volume over time
10. history_volatility.png        daily volatility by coin
"""

from __future__ import annotations

from pathlib import Path

import matplotlib

matplotlib.use("Agg")  # headless: write files, never open a window

import matplotlib.pyplot as plt  # noqa: E402
import pandas as pd  # noqa: E402

import config  # noqa: E402

NAVY = "#1F3864"
BLUE = "#2E86C1"
GREEN = "#27AE60"
RED = "#C0392B"
GREY = "#7F8C8D"

LINE_COLOURS = [
    "#1F3864", "#2E86C1", "#27AE60", "#C0392B", "#8E44AD",
    "#D68910", "#16A085", "#E74C3C", "#5D6D7E", "#A04000",
]


def _charts_dir(out_dir: Path | None = None) -> Path:
    out_dir = Path(out_dir) if out_dir is not None else config.CHARTS_DIR
    out_dir.mkdir(parents=True, exist_ok=True)
    return out_dir


def _finish(fig, path: Path) -> Path:
    fig.tight_layout()
    fig.savefig(path, dpi=150)
    plt.close(fig)
    return path


def _barh(frame: pd.DataFrame, value_col: str, title: str, xlabel: str,
          path: Path, colour=BLUE, value_fmt: str = "{:,.2f}") -> Path:
    fig, ax = plt.subplots(figsize=(10, 6))
    data = frame.dropna(subset=[value_col]).sort_values(value_col)
    bars = ax.barh(data["coin_name"], data[value_col], color=colour)
    ax.set_xlabel(xlabel)
    ax.set_title(title)
    for bar, value in zip(bars, data[value_col]):
        ax.text(bar.get_width(), bar.get_y() + bar.get_height() / 2,
                " " + value_fmt.format(value), va="center", fontsize=8)
    return _finish(fig, path)


# ---------------------------------------------------------------------
# 1-4: current market snapshot
# ---------------------------------------------------------------------
def chart_current_prices(market: pd.DataFrame, out_dir: Path | None = None):
    """Current price by coin. Log scale, because prices span 5 orders of magnitude."""
    if market.empty or market["current_price"].dropna().empty:
        return None, "no current price data available"

    frame = market.dropna(subset=["current_price"])
    if (frame["current_price"] <= 0).any():
        return None, "prices must be positive for a log scale"

    fig, ax = plt.subplots(figsize=(10, 6))
    data = frame.sort_values("current_price")
    bars = ax.barh(data["coin_name"], data["current_price"], color=BLUE)
    ax.set_xscale("log")
    ax.set_xlabel(f"Current price ({config.VS_CURRENCY.upper()}, log scale)")
    ax.set_title("Current price by cryptocurrency (log scale)")
    ax.set_xlim(right=float(data["current_price"].max()) * 3)
    for bar, value in zip(bars, data["current_price"]):
        ax.text(bar.get_width(), bar.get_y() + bar.get_height() / 2,
                f" {value:,.6g}", va="center", fontsize=8)
    path = _finish(fig, _charts_dir(out_dir) / "current_prices.png")
    return path, "log scale used because prices range from below 0.01 to above 1000"


def chart_market_cap(market: pd.DataFrame, out_dir: Path | None = None):
    """Market capitalisation in billions."""
    if market.empty or market["market_cap"].dropna().empty:
        return None, "no market cap data available"

    frame = market.copy()
    frame["market_cap_bn"] = frame["market_cap"] / 1_000_000_000
    path = _barh(frame, "market_cap_bn", "Market capitalisation by cryptocurrency",
                 f"Market cap ({config.VS_CURRENCY.upper()}, billions)",
                 _charts_dir(out_dir) / "market_cap.png", colour=NAVY,
                 value_fmt="{:,.1f}B")
    return path, None


def chart_volume(market: pd.DataFrame, out_dir: Path | None = None):
    """24 hour trading volume in millions."""
    if market.empty or market["total_volume"].dropna().empty:
        return None, "no trading volume data available"

    frame = market.copy()
    frame["volume_mn"] = frame["total_volume"] / 1_000_000
    path = _barh(frame, "volume_mn", "24-hour trading volume by cryptocurrency",
                 f"Volume ({config.VS_CURRENCY.upper()}, millions)",
                 _charts_dir(out_dir) / "volume_24h.png", colour=BLUE,
                 value_fmt="{:,.1f}M")
    return path, None


def chart_price_change(market: pd.DataFrame, out_dir: Path | None = None):
    """24 hour percentage change, green for gains and red for losses."""
    if market.empty or market["price_change_percentage_24h"].dropna().empty:
        return None, "no 24h percentage change data available"

    frame = market.dropna(subset=["price_change_percentage_24h"]).sort_values(
        "price_change_percentage_24h"
    )
    colours = [RED if value < 0 else GREEN for value in frame["price_change_percentage_24h"]]

    fig, ax = plt.subplots(figsize=(10, 6))
    ax.barh(frame["coin_name"], frame["price_change_percentage_24h"], color=colours)
    ax.axvline(0, color="black", linewidth=0.8)
    ax.set_xlabel("24-hour price change (%)")
    ax.set_title("24-hour percentage price change by cryptocurrency")
    path = _finish(fig, _charts_dir(out_dir) / "price_change_24h.png")
    return path, None


# ---------------------------------------------------------------------
# 5-6: single-coin trends
# ---------------------------------------------------------------------
def _trend(history: pd.DataFrame, coin_id: str, title: str, filename: str,
           out_dir: Path | None = None):
    subset = history[history["crypto_id"] == coin_id].sort_values("recorded_at")
    if subset.empty:
        return None, f"no historical data for {coin_id}"

    fig, ax = plt.subplots(figsize=(10, 5.5))
    ax.plot(subset["recorded_at"], subset["price"], color=NAVY, linewidth=1.6)
    ax.fill_between(subset["recorded_at"], subset["price"], alpha=0.12, color=NAVY)
    ax.set_title(title)
    ax.set_xlabel("Date (UTC)")
    ax.set_ylabel(f"Price ({config.VS_CURRENCY.upper()})")
    ax.grid(alpha=0.3)
    fig.autofmt_xdate()
    path = _finish(fig, _charts_dir(out_dir) / filename)
    return path, None


def chart_bitcoin_trend(history: pd.DataFrame, out_dir: Path | None = None):
    return _trend(history, "bitcoin", "Bitcoin price trend", "history_bitcoin.png", out_dir)


def chart_ethereum_trend(history: pd.DataFrame, out_dir: Path | None = None):
    return _trend(history, "ethereum", "Ethereum price trend", "history_ethereum.png", out_dir)


# ---------------------------------------------------------------------
# 7: comparison of all coins, indexed
# ---------------------------------------------------------------------
def chart_history_comparison(history: pd.DataFrame, out_dir: Path | None = None):
    """Compare coins by indexing each to 100 at its first observation.

    Raw prices cannot be plotted on one axis (61,000 vs 0.0000037), so the
    chart shows relative performance instead.
    """
    if history.empty:
        return None, "no historical data available"

    fig, ax = plt.subplots(figsize=(11, 6))
    plotted = 0

    for index, (coin_id, group) in enumerate(history.groupby("crypto_id")):
        group = group.sort_values("recorded_at")
        first = group["price"].iloc[0]
        if not first or pd.isna(first):
            continue
        indexed = group["price"] / first * 100
        ax.plot(group["recorded_at"], indexed,
                label=coin_id, linewidth=1.5,
                color=LINE_COLOURS[index % len(LINE_COLOURS)])
        plotted += 1

    if plotted == 0:
        plt.close(fig)
        return None, "no usable historical series to compare"

    ax.axhline(100, color=GREY, linestyle="--", linewidth=1)
    ax.set_title("Relative price performance (first observation = 100)")
    ax.set_xlabel("Date (UTC)")
    ax.set_ylabel("Index (start = 100)")
    ax.legend(fontsize=8, ncol=2)
    ax.grid(alpha=0.3)
    fig.autofmt_xdate()
    path = _finish(fig, _charts_dir(out_dir) / "history_comparison.png")
    return path, None


# ---------------------------------------------------------------------
# 8-10: historical summaries
# ---------------------------------------------------------------------
def chart_history_avg_price(summary: pd.DataFrame, market: pd.DataFrame,
                            out_dir: Path | None = None):
    """Historical average price per coin, labelled with the coin name."""
    if summary.empty or "avg_price" not in summary.columns:
        return None, "no historical summary available"

    frame = summary.dropna(subset=["avg_price"]).copy()
    if frame.empty:
        return None, "no historical average prices available"

    names = market.set_index("crypto_id")["coin_name"].to_dict() if not market.empty else {}
    frame["coin_name"] = frame["crypto_id"].map(names).fillna(frame["crypto_id"])

    fig, ax = plt.subplots(figsize=(10, 6))
    data = frame.sort_values("avg_price")
    bars = ax.barh(data["coin_name"], data["avg_price"], color=BLUE)
    ax.set_xscale("log")
    ax.set_xlabel(f"Average price ({config.VS_CURRENCY.upper()}, log scale)")
    ax.set_title("Historical average price by cryptocurrency")
    ax.set_xlim(right=float(data["avg_price"].max()) * 3)
    for bar, value in zip(bars, data["avg_price"]):
        ax.text(bar.get_width(), bar.get_y() + bar.get_height() / 2,
                f" {value:,.6g}", va="center", fontsize=8)
    path = _finish(fig, _charts_dir(out_dir) / "history_avg_price.png")
    return path, "log scale used because average prices span several orders of magnitude"


def chart_history_volume(history: pd.DataFrame, out_dir: Path | None = None):
    """Daily traded volume over time for each coin."""
    if history.empty or history["total_volume"].dropna().empty:
        return None, "no historical volume data available"

    fig, ax = plt.subplots(figsize=(11, 6))
    for index, (coin_id, group) in enumerate(history.groupby("crypto_id")):
        group = group.sort_values("recorded_at")
        if group["total_volume"].dropna().empty:
            continue
        ax.plot(group["recorded_at"], group["total_volume"] / 1_000_000,
                label=coin_id, linewidth=1.3,
                color=LINE_COLOURS[index % len(LINE_COLOURS)])

    ax.set_yscale("log")
    ax.set_title("Daily trading volume over time")
    ax.set_xlabel("Date (UTC)")
    ax.set_ylabel(f"Volume ({config.VS_CURRENCY.upper()}, millions, log scale)")
    ax.legend(fontsize=8, ncol=2)
    ax.grid(alpha=0.3)
    fig.autofmt_xdate()
    path = _finish(fig, _charts_dir(out_dir) / "history_volume.png")
    return path, "log scale used because volumes differ by several orders of magnitude"


def chart_history_volatility(summary: pd.DataFrame, market: pd.DataFrame,
                             out_dir: Path | None = None):
    """Daily volatility per coin. Coins without enough returns are omitted."""
    if summary.empty or "daily_volatility_pct" not in summary.columns:
        return None, "no volatility data available"

    frame = summary.dropna(subset=["daily_volatility_pct"]).copy()
    if frame.empty:
        return None, ("volatility could not be calculated: no coin had enough "
                      f"daily returns (minimum {config.MIN_OBSERVATIONS_FOR_VOLATILITY})")

    names = market.set_index("crypto_id")["coin_name"].to_dict() if not market.empty else {}
    frame["coin_name"] = frame["crypto_id"].map(names).fillna(frame["crypto_id"])

    path = _barh(frame, "daily_volatility_pct",
                 "Daily price volatility (standard deviation of daily returns)",
                 "Daily volatility (%)",
                 _charts_dir(out_dir) / "history_volatility.png",
                 colour=RED, value_fmt="{:,.2f}%")
    return path, None


# ---------------------------------------------------------------------
# Run everything
# ---------------------------------------------------------------------
def generate_all_charts(market: pd.DataFrame, history: pd.DataFrame,
                        summary: pd.DataFrame,
                        out_dir: Path | None = None) -> list[dict]:
    """Build every chart that the available data supports.

    Returns a list of {chart, status, path, note} dicts, which is written
    to outputs/reports/chart_summary.txt.
    """
    jobs = [
        ("current_prices", lambda: chart_current_prices(market, out_dir)),
        ("market_cap", lambda: chart_market_cap(market, out_dir)),
        ("volume_24h", lambda: chart_volume(market, out_dir)),
        ("price_change_24h", lambda: chart_price_change(market, out_dir)),
        ("history_bitcoin", lambda: chart_bitcoin_trend(history, out_dir)),
        ("history_ethereum", lambda: chart_ethereum_trend(history, out_dir)),
        ("history_comparison", lambda: chart_history_comparison(history, out_dir)),
        ("history_avg_price", lambda: chart_history_avg_price(summary, market, out_dir)),
        ("history_volume", lambda: chart_history_volume(history, out_dir)),
        ("history_volatility", lambda: chart_history_volatility(summary, market, out_dir)),
    ]

    results = []
    for name, job in jobs:
        try:
            path, note = job()
        except Exception as exc:  # noqa: BLE001 - a chart must never stop the run
            results.append({"chart": name, "status": "failed", "path": None,
                            "note": f"{type(exc).__name__}: {exc}"})
            print(f"  [chart] {name:<22} FAILED ({exc})")
            continue

        if path is None:
            results.append({"chart": name, "status": "skipped", "path": None,
                            "note": note})
            print(f"  [chart] {name:<22} skipped ({note})")
        else:
            results.append({"chart": name, "status": "created", "path": str(path),
                            "note": note})
            print(f"  [chart] {name:<22} saved -> {Path(path).name}")

    return results
