"""
tests/conftest.py
=================
Shared fixtures for the test suite.

The tests never call the real CoinGecko API and never connect to
PostgreSQL:
  * API calls are mocked with a fake requests session
  * database tests run on a temporary SQLite database

That means the whole suite runs offline, with no API key and no database
server installed.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from sqlalchemy import create_engine

import config
from database import schema


# ---------------------------------------------------------------------
# Sample API payloads
# ---------------------------------------------------------------------
@pytest.fixture
def sample_market_records() -> list[dict]:
    """Two well-formed /coins/markets records."""
    return [
        {
            "id": "bitcoin",
            "symbol": "btc",
            "name": "Bitcoin",
            "current_price": 61016.0,
            "market_cap": 1227665324681.0,
            "market_cap_rank": 1,
            "fully_diluted_valuation": 1227666056897.0,
            "total_volume": 36337296363.0,
            "high_24h": 61407.0,
            "low_24h": 57848.0,
            "price_change_24h": 1963.72,
            "price_change_percentage_24h": 3.32539,
            "circulating_supply": 20119731.0,
            "total_supply": 20119743.0,
            "max_supply": 21000000.0,
            "last_updated": "2026-12-01T14:56:53.000Z",
        },
        {
            "id": "ethereum",
            "symbol": "eth",
            "name": "Ethereum",
            "current_price": 1707.95,
            "market_cap": 208805323851.0,
            "market_cap_rank": 2,
            "fully_diluted_valuation": 208805323851.0,
            "total_volume": 13624956720.0,
            "high_24h": 1719.5,
            "low_24h": 1618.54,
            "price_change_24h": 68.93,
            "price_change_percentage_24h": 4.20537,
            "circulating_supply": 122268511.8377297,
            "total_supply": 122268511.8377297,
            "max_supply": None,          # uncapped coin - a real null
            "last_updated": "2026-12-01T14:56:53.000Z",
        },
    ]


@pytest.fixture
def sample_history_payload() -> dict:
    """A small /market_chart response: 3 daily observations."""
    return {
        "prices": [
            [1793577600000, 78293.83909746421],
            [1793664000000, 76709.40534304293],
            [1793750400000, 77384.58950168235],
        ],
        "market_caps": [
            [1793577600000, 1574242243775.331],
            [1793664000000, 1542414730327.468],
            [1793750400000, 1556024640015.7776],
        ],
        "total_volumes": [
            [1793577600000, 17319044842.82968],
            [1793664000000, 25203436215.776497],
            [1793750400000, 25023186364.77107],
        ],
    }


@pytest.fixture
def sample_metadata() -> dict:
    return {
        "bitcoin": {
            "id": "bitcoin", "symbol": "btc", "name": "Bitcoin",
            "categories": ["Smart Contract Platform", "Layer 1 (L1)"],
            "genesis_date": "2009-01-03", "source": "coingecko",
        },
        "ethereum": {
            "id": "ethereum", "symbol": "eth", "name": "Ethereum",
            "categories": ["Smart Contract Platform"],
            "genesis_date": "2015-07-30", "source": "coingecko",
        },
    }


# ---------------------------------------------------------------------
# Fake HTTP layer
# ---------------------------------------------------------------------
class FakeResponse:
    """Minimal stand-in for requests.Response."""

    def __init__(self, status_code: int = 200, payload=None,
                 headers: dict | None = None, text: str = ""):
        self.status_code = status_code
        self._payload = payload
        self.headers = headers or {}
        self.text = text or (json.dumps(payload) if payload is not None else "")

    def json(self):
        if self._payload is None:
            raise ValueError("no json body")
        return self._payload


class FakeSession:
    """Records calls and returns queued responses in order."""

    def __init__(self, responses):
        self.responses = list(responses)
        self.calls: list[dict] = []

    def get(self, url, params=None, headers=None, timeout=None):
        self.calls.append({"url": url, "params": params, "headers": headers,
                           "timeout": timeout})
        if not self.responses:
            raise AssertionError("FakeSession ran out of queued responses")
        result = self.responses.pop(0)
        if isinstance(result, Exception):
            raise result
        return result


@pytest.fixture
def fake_response():
    return FakeResponse


@pytest.fixture
def fake_session():
    return FakeSession


# ---------------------------------------------------------------------
# Temporary project directories
# ---------------------------------------------------------------------
@pytest.fixture
def temp_raw_dir(tmp_path: Path) -> Path:
    raw = tmp_path / "raw" / "api"
    raw.mkdir(parents=True)
    return raw


@pytest.fixture
def temp_processed_dir(tmp_path: Path) -> Path:
    processed = tmp_path / "processed"
    processed.mkdir(parents=True)
    return processed


@pytest.fixture
def coin_list_file(tmp_path: Path) -> Path:
    path = tmp_path / "coin_list.txt"
    path.write_text(
        "# a comment line\n"
        "bitcoin\n"
        "\n"
        "ethereum\n"
        "  bitcoin  \n"      # duplicate, padded
        "solana\n"
        "Invalid ID!\n",     # must be skipped
        encoding="utf-8",
    )
    return path


# ---------------------------------------------------------------------
# SQLite database
# ---------------------------------------------------------------------
@pytest.fixture
def sqlite_engine():
    """A temporary in-memory SQLite database with the project schema."""
    engine = create_engine("sqlite:///:memory:", future=True)
    schema.create_schema(engine)
    yield engine
    engine.dispose()


@pytest.fixture
def patched_config(monkeypatch, tmp_path):
    """Point config's output directories at a temporary folder."""
    raw = tmp_path / "data" / "raw" / "api"
    processed = tmp_path / "data" / "processed"
    charts = tmp_path / "outputs" / "charts"
    reports = tmp_path / "outputs" / "reports"
    for directory in (raw, processed, charts, reports):
        directory.mkdir(parents=True, exist_ok=True)

    monkeypatch.setattr(config, "DATA_RAW_DIR", raw)
    monkeypatch.setattr(config, "DATA_PROCESSED_DIR", processed)
    monkeypatch.setattr(config, "CHARTS_DIR", charts)
    monkeypatch.setattr(config, "REPORTS_DIR", reports)
    return {"raw": raw, "processed": processed,
            "charts": charts, "reports": reports}
