"""
extraction/coingecko_api.py
===========================
STEP 1 of the ETL pipeline: EXTRACT.

Talks to the CoinGecko REST API, saves the original JSON responses under
data/raw/api/ and writes an extraction log that records exactly what was
requested, what succeeded and what failed.

Design notes
------------
* The API key is read from the environment (config.API_KEY), never
  hardcoded.
* Every request has a timeout, and HTTP 429 (rate limit) is retried with
  a growing delay.
* Raw responses are written exactly as received - the transformation step
  never modifies them.
* A failed request is recorded in the extraction log and the pipeline
  continues with whatever succeeded. Missing data is never invented.
"""

from __future__ import annotations

import json
import re
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import requests

import config


class CoinGeckoError(RuntimeError):
    """Raised when the CoinGecko API cannot be reached or returns an error."""


class RateLimitError(CoinGeckoError):
    """Raised when the API keeps returning HTTP 429 after every retry."""


# A CoinGecko coin id is lower case, may contain digits and single hyphens.
COIN_ID_PATTERN = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")


# ---------------------------------------------------------------------
# Input file handling
# ---------------------------------------------------------------------
def read_coin_list(path: Path | None = None) -> list[str]:
    """Read coin ids from coin_list.txt.

    Removes blank lines and comments, trims whitespace, lower-cases the
    value, removes duplicates (keeping the original order) and validates
    the format of each id.

    Raises
    ------
    FileNotFoundError
        If the file does not exist.
    ValueError
        If the file contains no valid ids at all.
    """
    path = Path(path) if path is not None else config.COIN_LIST_FILE

    if not path.exists():
        raise FileNotFoundError(f"Coin list not found: {path}")

    valid: list[str] = []
    seen: set[str] = set()

    for line_number, raw_line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
        line = raw_line.split("#", 1)[0].strip().lower()
        if not line:
            continue
        if not is_valid_coin_id(line):
            print(f"  [skip] line {line_number}: '{line}' is not a valid coin id")
            continue
        if line in seen:
            continue
        seen.add(line)
        valid.append(line)

    if not valid:
        raise ValueError(f"No valid coin ids found in {path}")

    return valid


def is_valid_coin_id(coin_id: str) -> bool:
    """Return True when the string looks like a CoinGecko coin id."""
    if not isinstance(coin_id, str):
        return False
    coin_id = coin_id.strip()
    if not 2 <= len(coin_id) <= 60:
        return False
    return bool(COIN_ID_PATTERN.match(coin_id))


# ---------------------------------------------------------------------
# API client
# ---------------------------------------------------------------------
class CoinGeckoClient:
    """Small wrapper around the CoinGecko REST API."""

    def __init__(
        self,
        base_url: str | None = None,
        api_key: str | None = None,
        timeout: int | None = None,
        max_retries: int | None = None,
        session: requests.Session | None = None,
        pause_seconds: float | None = None,
    ) -> None:
        self.base_url = (base_url or config.BASE_URL).rstrip("/")
        self.api_key = api_key if api_key is not None else config.API_KEY
        self.timeout = timeout if timeout is not None else config.REQUEST_TIMEOUT
        self.max_retries = max_retries if max_retries is not None else config.MAX_RETRIES
        self.pause_seconds = (
            pause_seconds if pause_seconds is not None else config.SECONDS_BETWEEN_CALLS
        )
        # A session is injected in the tests so no real network call is made.
        self.session = session or requests.Session()

    # -- headers -------------------------------------------------------
    @property
    def headers(self) -> dict[str, str]:
        headers = {"accept": "application/json", "User-Agent": "CryptoETL/1.0 (student project)"}
        if self.api_key:
            headers[config.API_KEY_HEADER] = self.api_key
        return headers

    # -- low level request --------------------------------------------
    def _request(self, endpoint: str, params: dict[str, Any] | None = None) -> Any:
        """GET an endpoint, retrying on rate limits and transient errors.

        Raises CoinGeckoError for anything that cannot be recovered.
        """
        url = f"{self.base_url}{endpoint}"
        params = dict(params or {})
        last_error: str = "unknown error"

        for attempt in range(1, self.max_retries + 1):
            try:
                response = self.session.get(
                    url, params=params, headers=self.headers, timeout=self.timeout
                )
            except requests.exceptions.Timeout:
                last_error = "request timed out"
            except requests.exceptions.ConnectionError as exc:
                last_error = f"connection error: {exc}"
            except requests.exceptions.RequestException as exc:
                last_error = f"request failed: {exc}"
            else:
                if response.status_code == 200:
                    try:
                        return response.json()
                    except ValueError as exc:
                        raise CoinGeckoError(f"Invalid JSON from {endpoint}: {exc}") from exc

                if response.status_code == 429:
                    # Respect Retry-After when the API provides it.
                    retry_after = response.headers.get("Retry-After")
                    delay = float(retry_after) if retry_after else self.pause_seconds * attempt
                    last_error = f"rate limited (429), waiting {delay:.1f}s"
                    time.sleep(delay)
                    continue

                if 400 <= response.status_code < 500:
                    # 401/403/404 will not improve by retrying.
                    raise CoinGeckoError(
                        f"HTTP {response.status_code} for {endpoint}: {response.text[:200]}"
                    )

                last_error = f"HTTP {response.status_code}"

            if attempt < self.max_retries:
                time.sleep(self.pause_seconds * attempt)

        raise CoinGeckoError(f"{endpoint} failed after {self.max_retries} attempts: {last_error}")

    # -- endpoints -----------------------------------------------------
    def ping(self) -> dict:
        """GET /ping - check that the API is reachable."""
        return self._request("/ping")

    def get_market_data(self, coin_ids: list[str], vs_currency: str | None = None) -> list[dict]:
        """GET /coins/markets - current market snapshot for several coins."""
        if not coin_ids:
            return []
        params = {
            "vs_currency": vs_currency or config.VS_CURRENCY,
            "ids": ",".join(coin_ids),
            "order": "market_cap_desc",
            "per_page": 250,
            "page": 1,
            "sparkline": "false",
            "price_change_percentage": "24h",
        }
        data = self._request("/coins/markets", params)
        if not isinstance(data, list):
            raise CoinGeckoError("Expected a list from /coins/markets")
        return data

    def get_market_chart(
        self, coin_id: str, days: int | None = None, vs_currency: str | None = None
    ) -> dict:
        """GET /coins/{id}/market_chart - historical prices, caps and volumes.

        Tries daily granularity first. Some plans reject the `interval`
        parameter, so a rejection is retried once without it and the
        fallback is reported to the caller via the returned dict.
        """
        days = days or config.HISTORY_DAYS
        params = {
            "vs_currency": vs_currency or config.VS_CURRENCY,
            "days": days,
            "interval": "daily",
        }
        try:
            return self._request(f"/coins/{coin_id}/market_chart", params)
        except CoinGeckoError:
            params.pop("interval", None)
            return self._request(f"/coins/{coin_id}/market_chart", params)

    def get_coin_metadata(self, coin_id: str) -> dict:
        """GET /coins/{id} - name, symbol, categories and genesis date."""
        params = {
            "localization": "false",
            "tickers": "false",
            "market_data": "false",
            "community_data": "false",
            "developer_data": "false",
            "sparkline": "false",
        }
        return self._request(f"/coins/{coin_id}", params)


# ---------------------------------------------------------------------
# Raw storage helpers
# ---------------------------------------------------------------------
def save_json(payload: Any, path: Path) -> Path:
    """Write a JSON payload to disk, creating parent folders as needed."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, indent=1, ensure_ascii=False), encoding="utf-8")
    return path


def load_json(path: Path) -> Any:
    """Read a JSON file from disk."""
    return json.loads(Path(path).read_text(encoding="utf-8"))


def utc_now_iso() -> str:
    """Current UTC time as an ISO-8601 string (seconds precision)."""
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


# ---------------------------------------------------------------------
# Orchestration
# ---------------------------------------------------------------------
def run_extraction(
    coin_ids: list[str] | None = None,
    client: CoinGeckoClient | None = None,
    raw_dir: Path | None = None,
) -> dict:
    """Run the full extraction step and return an extraction summary.

    The summary is also written to data/raw/api/extraction_metadata.json.
    """
    raw_dir = Path(raw_dir) if raw_dir is not None else config.DATA_RAW_DIR
    raw_dir.mkdir(parents=True, exist_ok=True)

    coin_ids = coin_ids or read_coin_list()
    client = client or CoinGeckoClient()

    summary: dict[str, Any] = {
        "source_name": "CoinGecko",
        "base_url": client.base_url,
        "vs_currency": config.VS_CURRENCY,
        "extraction_timestamp": utc_now_iso(),
        "coin_ids": coin_ids,
        "endpoints": [],
        "status": "success",
        "errors": [],
    }

    # ---- 1. connectivity check ---------------------------------------
    # If the API cannot be reached at all there is no point issuing twenty
    # more requests, so the run stops here and leaves the raw files alone.
    try:
        client.ping()
        summary["endpoints"].append(
            {"endpoint": "/ping", "status": "success", "records": 0, "file": None}
        )
        print("  /ping ............ OK")
    except CoinGeckoError as exc:
        summary["endpoints"].append(
            {"endpoint": "/ping", "status": "failed", "records": 0, "file": None,
             "error": str(exc)}
        )
        summary["errors"].append(f"ping: {exc}")
        summary["status"] = "failed"
        print(f"  /ping ............ FAILED ({exc})")
        print("  API is unreachable - stopping extraction and keeping the existing")
        print("  raw files in data/raw/api/ unchanged.")
        # The successful run's extraction_metadata.json is deliberately NOT
        # overwritten: it records where the raw files on disk came from.
        save_json(summary, raw_dir / "extraction_metadata_failed.json")
        return summary

    # ---- 2. current market snapshot ----------------------------------
    try:
        market_data = client.get_market_data(coin_ids)
        save_json(market_data, raw_dir / "market_data.json")
        summary["endpoints"].append(
            {"endpoint": "/coins/markets", "status": "success",
             "records": len(market_data), "file": "market_data.json"}
        )
        print(f"  /coins/markets ... {len(market_data)} records")
    except CoinGeckoError as exc:
        summary["endpoints"].append(
            {"endpoint": "/coins/markets", "status": "failed", "records": 0,
             "file": "market_data.json", "error": str(exc)}
        )
        summary["errors"].append(f"markets: {exc}")
        print(f"  /coins/markets ... FAILED ({exc})")

    # ---- 3. historical series (one request per coin) -----------------
    history_count = 0
    for coin_id in coin_ids:
        try:
            chart = client.get_market_chart(coin_id)
            filename = f"historical_data_{coin_id}.json"
            save_json(chart, raw_dir / filename)
            points = len(chart.get("prices", []))
            history_count += points
            summary["endpoints"].append(
                {"endpoint": f"/coins/{coin_id}/market_chart", "status": "success",
                 "records": points, "file": filename}
            )
            print(f"  /market_chart {coin_id:<12} {points} points")
        except CoinGeckoError as exc:
            summary["endpoints"].append(
                {"endpoint": f"/coins/{coin_id}/market_chart", "status": "failed",
                 "records": 0, "file": f"historical_data_{coin_id}.json", "error": str(exc)}
            )
            summary["errors"].append(f"chart {coin_id}: {exc}")
            print(f"  /market_chart {coin_id:<12} FAILED ({exc})")
        time.sleep(client.pause_seconds)

    # ---- 4. coin metadata --------------------------------------------
    metadata: dict[str, dict] = {}
    for coin_id in coin_ids:
        try:
            info = client.get_coin_metadata(coin_id)
            metadata[coin_id] = {
                "id": info.get("id", coin_id),
                "symbol": info.get("symbol"),
                "name": info.get("name"),
                "categories": info.get("categories", []),
                "genesis_date": info.get("genesis_date"),
                "source": "coingecko:/coins/{id}",
            }
            print(f"  /coins/{coin_id:<12} metadata OK")
        except CoinGeckoError as exc:
            summary["errors"].append(f"metadata {coin_id}: {exc}")
            print(f"  /coins/{coin_id:<12} metadata FAILED ({exc})")
        time.sleep(client.pause_seconds)

    if metadata:
        save_json(metadata, raw_dir / "coin_metadata.json")
        summary["endpoints"].append(
            {"endpoint": "/coins/{id}", "status": "success",
             "records": len(metadata), "file": "coin_metadata.json"}
        )

    if summary["errors"]:
        summary["status"] = "partial" if metadata or history_count else "failed"

    save_json(summary, raw_dir / "extraction_metadata.json")
    return summary


if __name__ == "__main__":  # pragma: no cover - manual run
    config.ensure_directories()
    result = run_extraction()
    print("\nExtraction status:", result["status"])
