"""
transformation/validation.py
============================
Validation rules applied after cleaning.

Two jobs:
  * split the cleaned data into VALID and REJECTED rows
  * return a readable list of checks so the data quality report can show
    exactly what was tested and what it found

A row is rejected when a rule that must hold fails. Rejected rows are
saved to data/processed/rejected_records.csv with the reason, so nothing
disappears silently.
"""

from __future__ import annotations

import pandas as pd

import config

REJECTION_COLUMN = "rejection_reason"


def _empty_like(frame: pd.DataFrame) -> pd.DataFrame:
    """Return an empty copy of frame with the rejection column added."""
    empty = frame.iloc[0:0].copy()
    empty[REJECTION_COLUMN] = pd.Series(dtype="object")
    return empty


def _reason_series(frame: pd.DataFrame) -> pd.Series:
    """Build a per-row rejection reason ('' when the row is valid)."""
    reasons = pd.Series([""] * len(frame), index=frame.index, dtype="object")

    def add(mask: pd.Series, message: str) -> None:
        # Only append to rows that have no reason yet, so the first
        # failure is the one reported.
        target = mask.fillna(False) & (reasons == "")
        reasons.loc[target] = message

    # --- identity -----------------------------------------------------
    add(frame["crypto_id"].isna() | (frame["crypto_id"].astype(str).str.strip() == ""),
        "missing crypto_id")

    # --- price --------------------------------------------------------
    add(frame["current_price"].isna(), "missing current_price")
    add(frame["current_price"] <= 0, "current_price must be greater than zero")
    add(frame["current_price"] > config.MAX_REASONABLE_PRICE,
        f"current_price above the sanity limit of {config.MAX_REASONABLE_PRICE:,.0f}")

    # --- market cap ---------------------------------------------------
    add(frame["market_cap"].isna(), "missing market_cap")
    add(frame["market_cap"] <= 0, "market_cap must be greater than zero")

    # --- volume -------------------------------------------------------
    add(frame["total_volume"].isna(), "missing total_volume")
    add(frame["total_volume"] < 0, "total_volume cannot be negative")

    # --- percentage change -------------------------------------------
    change = frame["price_change_percentage_24h"]
    add(change.notna() & (change.abs() > config.MAX_REASONABLE_CHANGE_PCT),
        f"24h change beyond +/-{config.MAX_REASONABLE_CHANGE_PCT}%")

    # --- 24h range consistency ---------------------------------------
    both_range = frame["high_24h"].notna() & frame["low_24h"].notna()
    add(both_range & (frame["high_24h"] < frame["low_24h"]),
        "high_24h is lower than low_24h")

    inside = both_range & frame["current_price"].notna()
    add(inside & ((frame["current_price"] > frame["high_24h"]) |
                  (frame["current_price"] < frame["low_24h"])),
        "current_price outside its own 24h high/low range")

    # --- rank ---------------------------------------------------------
    rank = frame["market_cap_rank"]
    add(rank.notna() & (rank <= 0), "market_cap_rank must be positive")

    # --- timestamp ----------------------------------------------------
    add(frame["last_updated"].isna(), "missing or unparseable last_updated")

    return reasons


def validate_market_data(frame: pd.DataFrame) -> tuple[pd.DataFrame, pd.DataFrame, list[dict]]:
    """Split the cleaned market snapshot into valid and rejected rows.

    Returns
    -------
    (valid_frame, rejected_frame, checks)
        checks is a list of dicts: rule, passed, failed_rows, description.
    """
    if frame.empty:
        return frame, _empty_like(frame), []

    reasons = _reason_series(frame)
    rejected_mask = reasons != ""

    valid = frame.loc[~rejected_mask].copy()
    rejected = frame.loc[rejected_mask].copy()
    rejected[REJECTION_COLUMN] = reasons.loc[rejected_mask]

    checks = _build_checks(frame, rejected)
    return valid.reset_index(drop=True), rejected.reset_index(drop=True), checks


def _build_checks(frame: pd.DataFrame, rejected: pd.DataFrame) -> list[dict]:
    """Summarise each rule so the report can show pass/fail per rule."""
    total = len(frame)
    failed = len(rejected)
    return [
        {"rule": "Rows received from cleaning", "passed": True,
         "failed_rows": 0, "description": f"{total} rows inspected"},
        {"rule": "Unique crypto_id", "passed": frame["crypto_id"].is_unique,
         "failed_rows": int(total - frame["crypto_id"].nunique()),
         "description": "no duplicate coin ids"},
        {"rule": "current_price > 0", "passed": bool((frame["current_price"] > 0).all()),
         "failed_rows": int((frame["current_price"] <= 0).sum() + frame["current_price"].isna().sum()),
         "description": "every price is positive"},
        {"rule": "market_cap > 0", "passed": bool((frame["market_cap"] > 0).all()),
         "failed_rows": int((frame["market_cap"] <= 0).sum() + frame["market_cap"].isna().sum()),
         "description": "every market cap is positive"},
        {"rule": "total_volume >= 0", "passed": bool((frame["total_volume"] >= 0).all()),
         "failed_rows": int((frame["total_volume"] < 0).sum()),
         "description": "no negative trading volume"},
        {"rule": "Rows rejected", "passed": failed == 0, "failed_rows": failed,
         "description": "rows that failed at least one rule"},
    ]


def validate_history(frame: pd.DataFrame) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Split historical observations into valid and rejected rows."""
    empty = frame.iloc[0:0].copy()
    empty[REJECTION_COLUMN] = pd.Series(dtype="object")

    if frame.empty:
        return frame, empty

    reasons = pd.Series([""] * len(frame), index=frame.index, dtype="object")

    def add(mask: pd.Series, message: str) -> None:
        target = mask.fillna(False) & (reasons == "")
        reasons.loc[target] = message

    add(frame["recorded_at"].isna(), "missing or unparseable recorded_at")
    add(frame["price"].isna(), "missing price")
    add(frame["price"] <= 0, "price must be greater than zero")
    add(frame["market_cap"].notna() & (frame["market_cap"] <= 0),
        "market_cap must be greater than zero when present")
    add(frame["total_volume"].notna() & (frame["total_volume"] < 0),
        "total_volume cannot be negative")

    mask = reasons != ""
    valid = frame.loc[~mask].copy()
    rejected = frame.loc[mask].copy()
    rejected[REJECTION_COLUMN] = reasons.loc[mask]

    # duplicate observations for the same coin and timestamp are rejected
    duplicates = valid.duplicated(subset=["crypto_id", "recorded_at"], keep="last")
    if duplicates.any():
        dup_rows = valid.loc[duplicates].copy()
        dup_rows[REJECTION_COLUMN] = "duplicate observation for this coin and timestamp"
        rejected = pd.concat([rejected, dup_rows], ignore_index=True)
        valid = valid.loc[~duplicates]

    return valid.reset_index(drop=True), rejected.reset_index(drop=True)
