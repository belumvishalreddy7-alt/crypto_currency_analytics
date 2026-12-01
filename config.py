"""
config.py
=========
Central configuration for the ETL pipeline.

All secrets and environment-specific values are read from a `.env` file
(see `.env.example`). Nothing sensitive is hardcoded in the source code.

If `.env` is missing, sensible local defaults are used so that the
automated tests still run without any credentials.
"""

import os
from pathlib import Path

from dotenv import load_dotenv

# ---------------------------------------------------------------------
# Project paths
# ---------------------------------------------------------------------
PROJECT_ROOT = Path(__file__).resolve().parent

# Load .env from the project root. override=False means real environment
# variables win, which is what you want on a shared machine or CI.
load_dotenv(PROJECT_ROOT / ".env", override=False)

COIN_LIST_FILE = PROJECT_ROOT / "coin_list.txt"
SQL_DIR = PROJECT_ROOT / "sql"
BUSINESS_SQL_FILE = SQL_DIR / "business_queries.sql"

DATA_DIR = PROJECT_ROOT / "data"
DATA_RAW_DIR = DATA_DIR / "raw" / "api"
DATA_PROCESSED_DIR = DATA_DIR / "processed"

OUTPUTS_DIR = PROJECT_ROOT / "outputs"
CHARTS_DIR = OUTPUTS_DIR / "charts"
REPORTS_DIR = OUTPUTS_DIR / "reports"

# ---------------------------------------------------------------------
# CoinGecko API
# ---------------------------------------------------------------------
# Base URL for the public / Demo API. If you buy a Pro key, change this to
# https://pro-api.coingecko.com/api/v3 and set COINGECKO_API_BASE in .env.
BASE_URL = os.getenv("COINGECKO_API_BASE", "https://api.coingecko.com/api/v3").rstrip("/")

# Demo key is optional for the public endpoints, but sending it raises the
# rate limit and is the recommended way to authenticate.
API_KEY = os.getenv("COINGECKO_API_KEY", "").strip()

# Header name required by the Demo API.
API_KEY_HEADER = "x-cg-demo-api-key"

# Quote currency: usd, inr, eur, gbp ...
VS_CURRENCY = os.getenv("VS_CURRENCY", "usd").strip().lower()

# How many days of history to request from /coins/{id}/market_chart
try:
    HISTORY_DAYS = int(os.getenv("HISTORY_DAYS", "30"))
except ValueError:
    HISTORY_DAYS = 30

# Network behaviour
REQUEST_TIMEOUT = int(os.getenv("REQUEST_TIMEOUT", "30"))
MAX_RETRIES = int(os.getenv("MAX_RETRIES", "3"))
RETRY_BACKOFF_SECONDS = float(os.getenv("RETRY_BACKOFF_SECONDS", "2"))
# CoinGecko's free tier allows roughly 10-30 calls per minute.
SECONDS_BETWEEN_CALLS = float(os.getenv("SECONDS_BETWEEN_CALLS", "1.5"))

# ---------------------------------------------------------------------
# PostgreSQL
# ---------------------------------------------------------------------
DATABASE_URL = os.getenv(
    "DATABASE_URL",
    "postgresql+psycopg2://postgres:postgres@localhost:5432/crypto_currency_analytics",
)

# ---------------------------------------------------------------------
# Validation thresholds
# ---------------------------------------------------------------------
# A price above this is treated as suspicious for the coins tracked here.
MAX_REASONABLE_PRICE = float(os.getenv("MAX_REASONABLE_PRICE", "10000000"))
# A 24h move beyond this percentage is flagged as an outlier.
MAX_REASONABLE_CHANGE_PCT = float(os.getenv("MAX_REASONABLE_CHANGE_PCT", "100"))
# Minimum number of historical observations needed to compute volatility.
MIN_OBSERVATIONS_FOR_VOLATILITY = 10


def ensure_directories() -> None:
    """Create every output directory the pipeline writes to."""
    for directory in (DATA_RAW_DIR, DATA_PROCESSED_DIR, CHARTS_DIR, REPORTS_DIR):
        directory.mkdir(parents=True, exist_ok=True)


def api_headers() -> dict:
    """Build the request headers, including the API key when one is set."""
    headers = {"accept": "application/json"}
    if API_KEY:
        headers[API_KEY_HEADER] = API_KEY
    return headers
