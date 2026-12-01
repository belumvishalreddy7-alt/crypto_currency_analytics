"""
tests/test_extraction.py
========================
Extraction tests: input file handling, API client behaviour and the
raw-storage helpers. All HTTP traffic is faked.
"""

from __future__ import annotations

import json

import pytest
import requests

from extraction import coingecko_api
from extraction.coingecko_api import CoinGeckoClient, CoinGeckoError


# ---------------------------------------------------------------------
# Input file handling
# ---------------------------------------------------------------------
def test_read_coin_list_cleans_and_deduplicates(coin_list_file):
    coins = coingecko_api.read_coin_list(coin_list_file)
    assert coins == ["bitcoin", "ethereum", "solana"]


def test_read_coin_list_missing_file_raises(tmp_path):
    with pytest.raises(FileNotFoundError):
        coingecko_api.read_coin_list(tmp_path / "does_not_exist.txt")


def test_read_coin_list_empty_file_raises(tmp_path):
    path = tmp_path / "empty.txt"
    path.write_text("# only a comment\n\n", encoding="utf-8")
    with pytest.raises(ValueError):
        coingecko_api.read_coin_list(path)


@pytest.mark.parametrize("value,expected", [
    ("bitcoin", True),
    ("avalanche-2", True),
    ("usd-coin", True),
    ("BTC", False),        # upper case is normalised before validation,
    ("bad id", False),     # but the pattern itself rejects spaces
    ("coin--x", False),
    ("", False),
    ("a", False),
    (None, False),
])
def test_is_valid_coin_id(value, expected):
    assert coingecko_api.is_valid_coin_id(value) is expected


# ---------------------------------------------------------------------
# API client
# ---------------------------------------------------------------------
def test_get_market_data_returns_list_and_sends_params(fake_session, fake_response):
    session = fake_session([fake_response(payload=[{"id": "bitcoin"}])])
    client = CoinGeckoClient(session=session, api_key="test-key", pause_seconds=0)

    result = client.get_market_data(["bitcoin", "ethereum"], vs_currency="usd")

    assert result == [{"id": "bitcoin"}]
    call = session.calls[0]
    assert call["url"].endswith("/coins/markets")
    assert call["params"]["ids"] == "bitcoin,ethereum"
    assert call["params"]["vs_currency"] == "usd"
    assert call["headers"]["x-cg-demo-api-key"] == "test-key"
    assert call["timeout"] is not None


def test_api_key_header_absent_when_no_key(fake_session, fake_response):
    session = fake_session([fake_response(payload=[])])
    client = CoinGeckoClient(session=session, api_key="", pause_seconds=0)
    client.get_market_data(["bitcoin"])
    assert "x-cg-demo-api-key" not in session.calls[0]["headers"]


def test_rate_limit_is_retried_then_succeeds(fake_session, fake_response):
    session = fake_session([
        fake_response(status_code=429, headers={"Retry-After": "0"}),
        fake_response(payload=[{"id": "bitcoin"}]),
    ])
    client = CoinGeckoClient(session=session, max_retries=3, pause_seconds=0)

    result = client.get_market_data(["bitcoin"])

    assert result == [{"id": "bitcoin"}]
    assert len(session.calls) == 2


def test_rate_limit_exhausts_retries(fake_session, fake_response):
    session = fake_session([
        fake_response(status_code=429, headers={"Retry-After": "0"}),
        fake_response(status_code=429, headers={"Retry-After": "0"}),
    ])
    client = CoinGeckoClient(session=session, max_retries=2, pause_seconds=0)

    with pytest.raises(CoinGeckoError):
        client.get_market_data(["bitcoin"])


def test_client_error_is_not_retried(fake_session, fake_response):
    session = fake_session([fake_response(status_code=404, text="not found")])
    client = CoinGeckoClient(session=session, max_retries=3, pause_seconds=0)

    with pytest.raises(CoinGeckoError) as excinfo:
        client.get_market_data(["no-such-coin"])

    assert "404" in str(excinfo.value)
    assert len(session.calls) == 1  # no pointless retries on a 404


def test_connection_error_is_retried_then_raises(fake_session):
    session = fake_session([
        requests.exceptions.ConnectionError("boom"),
        requests.exceptions.ConnectionError("boom"),
    ])
    client = CoinGeckoClient(session=session, max_retries=2, pause_seconds=0)

    with pytest.raises(CoinGeckoError):
        client.ping()

    assert len(session.calls) == 2


def test_invalid_json_raises(fake_session, fake_response):
    session = fake_session([fake_response(payload=None)])
    client = CoinGeckoClient(session=session, pause_seconds=0)

    with pytest.raises(CoinGeckoError):
        client.get_market_data(["bitcoin"])


def test_market_chart_falls_back_without_interval(fake_session, fake_response):
    session = fake_session([
        fake_response(status_code=400, text="interval not supported"),
        fake_response(payload={"prices": [[1, 2.0]]}),
    ])
    client = CoinGeckoClient(session=session, pause_seconds=0)

    result = client.get_market_chart("bitcoin", days=30)

    assert result["prices"] == [[1, 2.0]]
    assert "interval" in session.calls[0]["params"]
    assert "interval" not in session.calls[1]["params"]


# ---------------------------------------------------------------------
# Raw storage and orchestration
# ---------------------------------------------------------------------
def test_save_and_load_json_roundtrip(tmp_path):
    payload = {"prices": [[1, 2.0]], "note": "üñïçødé"}
    path = coingecko_api.save_json(payload, tmp_path / "nested" / "file.json")

    assert path.exists()
    assert coingecko_api.load_json(path) == payload


def test_run_extraction_writes_raw_files(fake_session, fake_response, temp_raw_dir):
    session = fake_session([
        fake_response(payload={"gecko_says": "(V3) To the Moon!"}),   # ping
        fake_response(payload=[{"id": "bitcoin"}, {"id": "ethereum"}]),  # markets
        fake_response(payload={"prices": [[1, 2.0]]}),                 # chart btc
        fake_response(payload={"prices": [[1, 3.0]]}),                 # chart eth
        fake_response(payload={"id": "bitcoin", "categories": ["L1"]}),   # meta btc
        fake_response(payload={"id": "ethereum", "categories": ["L1"]}),  # meta eth
    ])
    client = CoinGeckoClient(session=session, pause_seconds=0)

    summary = coingecko_api.run_extraction(
        ["bitcoin", "ethereum"], client=client, raw_dir=temp_raw_dir
    )

    assert summary["status"] == "success"
    assert (temp_raw_dir / "market_data.json").exists()
    assert (temp_raw_dir / "historical_data_bitcoin.json").exists()
    assert (temp_raw_dir / "coin_metadata.json").exists()
    assert (temp_raw_dir / "extraction_metadata.json").exists()

    saved = json.loads((temp_raw_dir / "market_data.json").read_text())
    assert len(saved) == 2


def test_run_extraction_stops_when_ping_fails(fake_session, fake_response, temp_raw_dir):
    session = fake_session([fake_response(status_code=500, text="down")])
    client = CoinGeckoClient(session=session, max_retries=1, pause_seconds=0)

    summary = coingecko_api.run_extraction(
        ["bitcoin"], client=client, raw_dir=temp_raw_dir
    )

    assert summary["status"] == "failed"
    assert len(session.calls) == 1          # no further calls attempted
    # the successful provenance file must not be overwritten
    assert not (temp_raw_dir / "extraction_metadata.json").exists()
    assert (temp_raw_dir / "extraction_metadata_failed.json").exists()
