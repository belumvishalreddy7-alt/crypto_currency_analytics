# Data Sources

## 1. Primary source: CoinGecko API

| Item | Value |
|------|-------|
| Provider | CoinGecko |
| Website | https://www.coingecko.com/ |
| Documentation | https://docs.coingecko.com/ |
| API reference | https://docs.coingecko.com/reference/introduction |
| Base URL (Demo/public) | `https://api.coingecko.com/api/v3` |
| Base URL (Pro, optional) | `https://pro-api.coingecko.com/api/v3` |
| Authentication | Demo API key in the `x-cg-demo-api-key` header |
| Cost | Free tier available |

The API key is **optional** for the public endpoints used here, but
supplying it raises the rate limit. The key is read from the
`COINGECKO_API_KEY` environment variable and is never written into the
source code.

To get a Demo key:
1. Create an account at https://www.coingecko.com/
2. Open the Developer Dashboard: https://www.coingecko.com/en/developers/dashboard
3. Click **Add New Key**, choose the Demo plan, and copy the key.
4. Put it in `.env` as `COINGECKO_API_KEY=...`

---

## 2. Endpoints used

| # | Endpoint | Purpose | Used for |
|---|----------|---------|----------|
| 1 | `GET /ping` | Connectivity check | Fail fast when the API is unreachable |
| 2 | `GET /coins/markets` | Current market data for many coins | `market_snapshots` |
| 3 | `GET /coins/{id}/market_chart` | Historical prices, market caps and volumes | `historical_prices` |
| 4 | `GET /coins/{id}` | Coin metadata: name, symbol, categories, genesis date | `cryptocurrencies` |

### 2.1 `/coins/markets`

Request parameters used:

```
vs_currency=usd            # from VS_CURRENCY
ids=bitcoin,ethereum,...   # from coin_list.txt
order=market_cap_desc
per_page=250
sparkline=false
price_change_percentage=24h
```

Fields kept (24 returned, 16 kept):

| API field | Stored as | Notes |
|-----------|-----------|-------|
| `id` | `crypto_id` | primary key of the dimension table |
| `symbol` | `symbol` | upper-cased during cleaning |
| `name` | `coin_name` | trimmed |
| `current_price` | `current_price` | `NUMERIC(24,8)` |
| `market_cap` | `market_cap` | `NUMERIC(26,2)` |
| `market_cap_rank` | `market_cap_rank` | integer |
| `fully_diluted_valuation` | `fully_diluted_valuation` | kept in the processed CSV only |
| `total_volume` | `total_volume` | 24h volume |
| `high_24h` / `low_24h` | same | used for a cross-field consistency check |
| `price_change_24h` | `price_change_24h` | absolute change |
| `price_change_percentage_24h` | `price_change_percentage_24h` | percentage change |
| `circulating_supply` / `total_supply` / `max_supply` | same | `max_supply` is null for uncapped coins |
| `last_updated` | `last_updated` | ISO-8601 -> UTC timestamp |

Deliberately dropped: `image`, `roi`, `ath`, `atl`, `market_cap_change_24h`,
`fully_diluted_valuation` (CSV only), `preview_url`, `external_urls`. They
add no analytical value for this assignment and `roi` is a nested object
that is null for most coins.

### 2.2 `/coins/{id}/market_chart`

```
vs_currency=usd
days=30
interval=daily
```

Returns three parallel arrays keyed by Unix milliseconds:
`prices`, `market_caps`, `total_volumes`. The transformation merges them
on the timestamp so each row is one observation with all three values.

If a plan rejects the `interval` parameter, the client retries once
without it and the fallback is visible in the logs.

### 2.3 `/coins/{id}`

Called with `localization=false`, `tickers=false`, `market_data=false`,
`community_data=false`, `developer_data=false`, `sparkline=false` so the
response stays small. Only `id`, `symbol`, `name`, `categories` and
`genesis_date` are kept.

---

## 3. Rate limits and how the pipeline respects them

| Constraint | How the code handles it |
|------------|-------------------------|
| ~10-30 calls per minute on the free tier | 1.5 s pause between calls (`SECONDS_BETWEEN_CALLS`) |
| HTTP 429 rate limit | Retried up to `MAX_RETRIES` times, honouring `Retry-After` when present |
| Transient 5xx errors | Retried with a growing delay |
| 401 / 403 / 404 | **Not** retried - the request will never succeed, so it is reported immediately |
| API entirely unreachable | The `/ping` check fails and extraction stops at once, leaving the existing raw files untouched |

---

## 4. Data actually used in this submission

| Item | Value |
|------|-------|
| Coins | 10 (see `coin_list.txt`) |
| Quote currency | USD |
| Current snapshot | 1 December 2026, 14:56 UTC |
| Historical window | 30 days, daily granularity, 31 observations per coin |
| Total historical observations | 310 |
| Raw files | `data/raw/api/` |
| Extraction record | `data/raw/api/extraction_metadata.json` |

> **Important limitation.** The historical window is **the last 30 days as
> returned by CoinGecko**, not the full trading history of any asset.
> Nothing in this project should be read as the complete history of
> Bitcoin or any other coin, and no query claims to show all-time highs or
> lows. Those come from a different endpoint and are out of scope here.

---

## 5. Honest note on how the raw files in this ZIP were obtained

The extraction code (`extraction/coingecko_api.py`) is complete and
implements authentication, retries, timeouts and logging as described
above. The JSON files in `data/raw/api/` are **real responses from these
same CoinGecko endpoints**, captured on 1 December 2026.

They were captured in an environment without outbound API access, so the
`requests`-based code path could not be executed there end to end. The
raw layer is therefore genuine API output, but the extraction step itself
has not been run against the live API in that environment. Everything
downstream - cleaning, validation, metrics, the PostgreSQL load, all 19
SQL queries and all 10 charts - was executed for real against this data.

On a machine with internet access, `python main.py --extract` performs the
same calls with the same code and overwrites these files with a fresh
snapshot.

The extraction unit tests use mocked HTTP responses, so they verify the
client logic (success, 429 retry, 404, timeout, invalid JSON, interval
fallback) without any network access.

---

## 6. What is deliberately *not* used

* No web scraping of CoinGecko HTML pages.
* No other API or data provider.
* No hand-written or estimated values anywhere in the dataset.
* No investment advice, price prediction or trading signal is derived
  from this data. The project is an academic data-engineering exercise.
