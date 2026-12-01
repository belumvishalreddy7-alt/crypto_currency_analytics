"""
transformation/cleaning.py
==========================
STEP 2 of the ETL pipeline: TRANSFORM.

Turns the raw CoinGecko JSON into clean, typed pandas DataFrames.

Cleaning rules applied here
---------------------------
1.  Column selection and renaming to snake_case
2.  Duplicate removal (by coin id)
3.  Text standardisation (names, symbols)
4.  Numeric conversion with pd.to_numeric(errors="coerce")
5.  Timestamp conversion to UTC datetime
6.  Missing values kept as NA where they are genuinely unknown
7.  Historical series merged into one long table and de-duplicated
8.  A separate DataFrame of rejected rows, with the reason recorded

No missing value is replaced with 0 unless zero is the correct value.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pandas as pd

import config

# Raw API field -> clean column name
MARKET_COLUMN_MAP = {
    "id": "crypto_id",
    "symbol": "symbol",
    "name": "coin_name",
    "current_price": "current_price",
    "market_cap": "market_cap",
    "market_cap_rank": "market_cap_rank",
    "fully_diluted_valuation": "fully_diluted_valuation",
    "total_volume": "total_volume",
    "high_24h": "high_24h",
    "low_24h": "low_24h",
    "price_change_24h": "price_change_24h",
    "price_change_percentage_24h": "price_change_percentage_24h",
    "circulating_supply": "circulating_supply",
    "total_supply": "total_supply",
    "max_supply": "max_supply",
    "last_updated": "last_updated",
}

NUMERIC_MARKET_COLUMNS = [
    "current_price", "market_cap", "market_cap_rank",
    "fully_diluted_valuation", "total_volume", "high_24h", "low_24h",
    "price_change_24h", "price_change_percentage_24h",
    "circulating_supply", "total_supply", "max_supply",
]


# ---------------------------------------------------------------------
# Loading raw files
# ---------------------------------------------------------------------
def load_json(path: Path) -> Any:
    """Read a JSON file produced by the extraction step."""
    return json.loads(Path(path).read_text(encoding="utf-8"))


def load_market_raw(raw_dir: Path | None = None) -> list[dict]:
    """Load data/raw/api/market_data.json."""
    raw_dir = Path(raw_dir) if raw_dir is not None else config.DATA_RAW_DIR
    path = raw_dir / "market_data.json"
    if not path.exists():
        raise FileNotFoundError(f"Raw market data not found: {path}")
    return load_json(path)


def load_metadata_raw(raw_dir: Path | None = None) -> dict:
    """Load data/raw/api/coin_metadata.json (empty dict if absent)."""
    raw_dir = Path(raw_dir) if raw_dir is not None else config.DATA_RAW_DIR
    path = raw_dir / "coin_metadata.json"
    return load_json(path) if path.exists() else {}


def load_history_raw(coin_id: str, raw_dir: Path | None = None) -> dict:
    """Load data/raw/api/historical_data_<coin_id>.json."""
    raw_dir = Path(raw_dir) if raw_dir is not None else config.DATA_RAW_DIR
    path = raw_dir / f"historical_data_{coin_id}.json"
    if not path.exists():
        raise FileNotFoundError(f"Historical data not found: {path}")
    return load_json(path)


# ---------------------------------------------------------------------
# Current market snapshot
# ---------------------------------------------------------------------
def clean_market_data(records: list[dict], extracted_at: pd.Timestamp | None = None) -> pd.DataFrame:
    """Convert the raw /coins/markets list into a clean DataFrame.

    Returns every row, including ones that later fail validation - the
    validation module is responsible for splitting valid from rejected.
    """
    if not records:
        return pd.DataFrame(columns=list(MARKET_COLUMN_MAP.values()))

    frame = pd.DataFrame(records)

    # 1. keep only the columns we need, renamed to snake_case
    present = {k: v for k, v in MARKET_COLUMN_MAP.items() if k in frame.columns}
    frame = frame[list(present)].rename(columns=present)

    # 2. de-duplicate on the coin id
    frame = frame.drop_duplicates(subset="crypto_id", keep="first")

    # 3. standardise text: ids lower case, symbols upper case, names trimmed
    frame["crypto_id"] = frame["crypto_id"].astype(str).str.strip().str.lower()
    frame["symbol"] = frame["symbol"].astype(str).str.strip().str.upper()
    frame["coin_name"] = frame["coin_name"].astype(str).str.strip()

    # 4. numeric conversion - anything unparseable becomes NA, not 0
    for column in NUMERIC_MARKET_COLUMNS:
        if column in frame.columns:
            frame[column] = pd.to_numeric(frame[column], errors="coerce")

    if "market_cap_rank" in frame.columns:
        frame["market_cap_rank"] = frame["market_cap_rank"].astype("Int64")

    # 5. timestamp conversion
    if "last_updated" in frame.columns:
        frame["last_updated"] = pd.to_datetime(
            frame["last_updated"], errors="coerce", utc=True
        )

    # 6. quote currency and extraction time are pipeline facts, not API fields
    frame["quote_currency"] = config.VS_CURRENCY.upper()
    frame["extracted_at"] = extracted_at or pd.Timestamp.now(tz="UTC")

    return frame.reset_index(drop=True)


# ---------------------------------------------------------------------
# Historical series
# ---------------------------------------------------------------------
def clean_history_for_coin(
    coin_id: str, payload: dict, quote_currency: str | None = None
) -> pd.DataFrame:
    """Turn one /market_chart response into a tidy long DataFrame.

    The API returns three parallel arrays (prices, market_caps,
    total_volumes) keyed by the same Unix timestamps. They are merged on
    the timestamp so each row is one observation.
    """
    quote_currency = (quote_currency or config.VS_CURRENCY).upper()

    prices = payload.get("prices") or []
    caps = payload.get("market_caps") or []
    volumes = payload.get("total_volumes") or []

    if not prices:
        return pd.DataFrame(
            columns=["crypto_id", "quote_currency", "recorded_at", "price",
                     "market_cap", "total_volume"]
        )

    price_df = pd.DataFrame(prices, columns=["ts", "price"])
    cap_df = pd.DataFrame(caps, columns=["ts", "market_cap"]) if caps else pd.DataFrame(columns=["ts", "market_cap"])
    vol_df = pd.DataFrame(volumes, columns=["ts", "total_volume"]) if volumes else pd.DataFrame(columns=["ts", "total_volume"])

    frame = price_df.merge(cap_df, on="ts", how="left").merge(vol_df, on="ts", how="left")

    # Unix milliseconds -> UTC datetime
    frame["recorded_at"] = pd.to_datetime(frame["ts"], unit="ms", utc=True)
    frame = frame.drop(columns=["ts"])

    frame["crypto_id"] = coin_id
    frame["quote_currency"] = quote_currency

    for column in ("price", "market_cap", "total_volume"):
        frame[column] = pd.to_numeric(frame[column], errors="coerce")

    frame = frame[["crypto_id", "quote_currency", "recorded_at",
                   "price", "market_cap", "total_volume"]]

    # Remove duplicate timestamps, keep the last observation for each
    frame = frame.sort_values("recorded_at").drop_duplicates(
        subset=["crypto_id", "recorded_at"], keep="last"
    )
    return frame.reset_index(drop=True)


def clean_history(coin_ids: list[str], raw_dir: Path | None = None) -> tuple[pd.DataFrame, list[str]]:
    """Clean every coin's history file and concatenate them.

    Returns (combined_frame, list_of_coins_without_history).
    """
    frames: list[pd.DataFrame] = []
    missing: list[str] = []

    for coin_id in coin_ids:
        try:
            payload = load_history_raw(coin_id, raw_dir)
        except FileNotFoundError:
            missing.append(coin_id)
            continue
        cleaned = clean_history_for_coin(coin_id, payload)
        if cleaned.empty:
            missing.append(coin_id)
            continue
        frames.append(cleaned)

    if not frames:
        return pd.DataFrame(
            columns=["crypto_id", "quote_currency", "recorded_at",
                     "price", "market_cap", "total_volume"]
        ), missing

    combined = pd.concat(frames, ignore_index=True)
    combined = combined.drop_duplicates(subset=["crypto_id", "recorded_at"], keep="last")
    combined = combined.sort_values(["crypto_id", "recorded_at"]).reset_index(drop=True)
    return combined, missing


# ---------------------------------------------------------------------
# Coin metadata
# ---------------------------------------------------------------------
def clean_metadata(metadata: dict, coin_ids: list[str] | None = None) -> pd.DataFrame:
    """Build the cryptocurrencies dimension table from coin_metadata.json.

    `category` holds CoinGecko's primary category (the first item in the
    categories list). The full list stays in the raw JSON.
    """
    rows = []
    ids = coin_ids or list(metadata.keys())

    for coin_id in ids:
        info = metadata.get(coin_id, {})
        categories = info.get("categories") or []
        genesis = info.get("genesis_date")

        rows.append({
            "crypto_id": coin_id,
            "coin_name": (info.get("name") or coin_id).strip(),
            "symbol": (info.get("symbol") or "").strip().upper(),
            "category": categories[0] if categories else None,
            "genesis_date": pd.to_datetime(genesis, errors="coerce") if genesis else pd.NaT,
            "source": info.get("source", "coingecko"),
        })

    frame = pd.DataFrame(rows)
    if not frame.empty:
        frame["genesis_date"] = pd.to_datetime(frame["genesis_date"], errors="coerce").dt.date
    return frame


# ---------------------------------------------------------------------
# Saving processed outputs
# ---------------------------------------------------------------------
def save_csv(frame: pd.DataFrame, filename: str, out_dir: Path | None = None) -> Path:
    """Write a DataFrame to data/processed/<filename>."""
    out_dir = Path(out_dir) if out_dir is not None else config.DATA_PROCESSED_DIR
    out_dir.mkdir(parents=True, exist_ok=True)
    path = out_dir / filename
    frame.to_csv(path, index=False, encoding="utf-8")
    return path
