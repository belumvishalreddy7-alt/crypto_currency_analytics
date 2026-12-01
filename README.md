# Cryptocurrency Market Data Analytics Using Python ETL and PostgreSQL

A complete, beginner-friendly ETL pipeline that extracts live cryptocurrency
market data from the CoinGecko API, cleans and validates it with pandas,
loads it into PostgreSQL, and answers business questions with SQL.

Built for a university ETL assignment (Extraction 3 marks + Transformation 7
marks + PostgreSQL SQL 5 marks).

---

## Contents

1. [Project introduction](#1-project-introduction)
2. [The business problem](#2-the-business-problem)
3. [Project objectives](#3-project-objectives)
4. [Technology stack](#4-technology-stack)
5. [ETL architecture](#5-etl-architecture)
6. [CoinGecko documentation links](#6-coingecko-documentation-links)
7. [Creating a CoinGecko account](#7-creating-a-coingecko-account)
8. [Generating an API key](#8-generating-an-api-key)
9. [API limitations and data coverage](#9-api-limitations-and-data-coverage)
10. [Installation on Windows](#10-installation-on-windows)
11. [Opening the project in VS Code](#11-opening-the-project-in-vs-code)
12. [Creating and activating a virtual environment](#12-creating-and-activating-a-virtual-environment)
13. [Installing the packages](#13-installing-the-packages)
14. [Creating the PostgreSQL database in pgAdmin 4](#14-creating-the-postgresql-database-in-pgadmin-4)
15. [Configuring .env](#15-configuring-env)
16. [Changing your PostgreSQL username and password](#16-changing-your-postgresql-username-and-password)
17. [Adding more cryptocurrencies](#17-adding-more-cryptocurrencies)
18. [Changing the quote currency](#18-changing-the-quote-currency)
19. [Running the ETL pipeline](#19-running-the-etl-pipeline)
20. [Database tables](#20-database-tables)
21. [Business SQL queries](#21-business-sql-queries)
22. [Generated CSV files and reports](#22-generated-csv-files-and-reports)
23. [Generated charts](#23-generated-charts)
24. [Running the automated tests](#24-running-the-automated-tests)
25. [Common errors and troubleshooting](#25-common-errors-and-troubleshooting)

---

## 1. Project introduction

This project builds a small but complete **ETL** (Extract, Transform, Load)
pipeline:

* **Extract** - call the CoinGecko REST API for current and historical
  cryptocurrency data.
* **Transform** - clean, validate and enrich it with pandas.
* **Load** - store it in a relational PostgreSQL database.
* **Analyse** - answer business questions with SQL and draw charts.

Ten cryptocurrencies are tracked by default: Bitcoin, Ethereum, Tether, BNB,
XRP, Solana, Dogecoin, Cardano, TRON and Avalanche. The list lives in
`coin_list.txt`, so it can be changed without touching any Python code.

---

## 2. The business problem

A crypto research desk, exchange or treasury team needs to answer questions
that a raw price feed cannot answer:

| Question | Why it matters |
|----------|----------------|
| Which coin actually dominates the market? | Concentration drives risk more than anything else |
| Is a daily move broad or narrow? | A rally on 2 coins is fragile; one on 14 is not |
| Which coins are liquid *relative to their size*? | Raw volume only favours big coins |
| Which coins outperform their own peer group? | A 5% gain means different things for a large and a small cap |
| Which coins are most volatile? | Risk sizing needs a measured number, not an impression |

Raw prices cannot answer these, because they are not comparable: Bitcoin
trades near 61,000 and Dogecoin near 0.059. The pipeline therefore creates
**scale-free** columns - percentage change, turnover ratio, share of market
- so different coins can be compared honestly. Those columns are what the
SQL analysis in section 21 uses.

---

## 3. Project objectives

* Integrate a real, documented REST API with authentication.
* Handle API failures, rate limits and timeouts without losing data.
* Clean and validate data with pandas, separating valid from rejected rows.
* Design a normalised PostgreSQL schema with keys and constraints.
* Load data **idempotently** - re-running must not create duplicates.
* Answer business questions with SQL: JOIN, GROUP BY, CTE, window functions.
* Produce charts and reports from real data only.
* Cover the code with automated tests that need no network or database.

---

## 4. Technology stack

| Layer | Technology |
|-------|-----------|
| Language | Python 3.11 or later |
| HTTP | `requests` |
| Data | `pandas`, `numpy` |
| Database | PostgreSQL 8.0+ (tested on PostgreSQL 16) |
| DB access | `SQLAlchemy`, `psycopg2-binary` |
| Charts | `matplotlib` |
| Config | `python-dotenv` |
| Tests | `pytest` |
| GUI | pgAdmin 4 |

Deliberately **not** used: Flask, Django, React, Streamlit, Docker, cloud
deployment, machine learning, orchestration frameworks. This is an ETL and
SQL project, not a web application.

---

## 5. ETL architecture

```
CoinGecko API
     |  extract  -> data/raw/api/*.json          (raw, never modified)
     v
 pandas clean + validate + metrics
     |  transform -> data/processed/*.csv        (+ reports)
     v
 PostgreSQL  (crypto_currency_analytics)
     |  load     -> 4 tables, idempotent upsert
     v
 SQL analysis + charts  -> outputs/charts, outputs/reports
```

| Folder | Responsibility |
|--------|----------------|
| `extraction/` | Talking to the API, saving raw JSON, logging |
| `transformation/` | Cleaning, validation, derived metrics |
| `database/` | Connection, schema, loading, running the SQL file |
| `visualization/` | Matplotlib charts |
| `sql/` | The business analysis queries |
| `tests/` | Pytest suite (mocked API, SQLite database) |
| `docs/` | Data sources, schema and workflow documentation |

More detail: [`docs/ETL_WORKFLOW.md`](docs/ETL_WORKFLOW.md).

---

## 6. CoinGecko documentation links

* Website - https://www.coingecko.com/
* Documentation - https://docs.coingecko.com/
* API reference - https://docs.coingecko.com/reference/introduction
* Developer dashboard - https://www.coingecko.com/en/developers/dashboard
* List of all coin ids - https://api.coingecko.com/api/v3/coins/list

---

## 7. Creating a CoinGecko account

1. Go to https://www.coingecko.com/ and click **Sign Up**.
2. Register with an email address and verify it.
3. Log in.

A Demo API key is free. The public endpoints used in this project also work
without a key, but the key raises the rate limit and is the recommended way
to authenticate.

---

## 8. Generating an API key

1. Open https://www.coingecko.com/en/developers/dashboard
2. Click **Add New Key**.
3. Choose the **Demo** plan and give the key a name, e.g. `CryptoETL`.
4. Copy the key - it looks like `CG-xxxxxxxxxxxxxxxxxxxx`.
5. Paste it into your `.env` file (section 15).

The key is sent in the `x-cg-demo-api-key` request header by
`extraction/coingecko_api.py`. **Never** paste the key into a Python file
and never commit `.env` to Git - it is already listed in `.gitignore`.

---

## 9. API limitations and data coverage

Be aware of these before interpreting any result:

| Limitation | Consequence |
|------------|-------------|
| Free tier allows roughly 10-30 calls per minute | The client pauses 1.5 s between calls and retries HTTP 429 |
| `/market_chart` history depends on the plan | This project requests `days=30` with `interval=daily` - 31 daily points per coin |
| The historical window is **not** the full history | No query in this project claims an all-time high or low. Statements like "highest price" always mean *highest price in the 30-day window* |
| `max_supply` is null for uncapped coins | Tether, Solana, TRON, Dogecoin and others have no hard cap. The pipeline stores `NULL`, never 0 |
| `genesis_date` is null for some coins | CoinGecko returns null for XRP, Solana, Cardano and Avalanche; the column stays `NULL` |
| Aggregated prices | CoinGecko aggregates across exchanges, so prices are a market view, not a single tradable quote |
| Market cap is not audited | Circulating supply is self-reported by projects |

If an endpoint is restricted or a date range is unavailable, the pipeline
**records the failure** in `extraction_metadata.json` and continues with
what it did get. It never substitutes invented data.

---

## 10. Installation on Windows

You need three things installed:

1. **Python 3.11 or newer** - https://www.python.org/downloads/
   During installation, tick **"Add python.exe to PATH"**.
   Verify in PowerShell:

   ```powershell
   python --version
   ```

2. **PostgreSQL with pgAdmin 4** - https://www.postgresql.org/download/windows/
   Remember the password you set for the `postgres` user; you will need it
   in section 15.

3. **VS Code** - https://code.visualstudio.com/

---

## 11. Opening the project in VS Code

1. Extract the ZIP somewhere sensible, e.g. `C:\Users\YourName\Projects\`.
2. Open VS Code.
3. **File -> Open Folder...** and select the `crypto_currency_analytics`
   folder (the one containing `main.py`).
4. Open a terminal: **Terminal -> New Terminal**.
   Make sure the terminal is PowerShell and that the prompt shows the
   project folder.

---

## 12. Creating and activating a virtual environment

A virtual environment keeps this project's packages separate from the rest
of your system.

Create it:

```powershell
python -m venv venv
```

Activate it:

```powershell
.\venv\Scripts\Activate.ps1
```

After activation the prompt starts with `(venv)`.

**If PowerShell blocks the script** with an execution-policy error, allow
it for this terminal session only, then activate again:

```powershell
Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass
.\venv\Scripts\Activate.ps1
```

To leave the environment later:

```powershell
deactivate
```

---

## 13. Installing the packages

With `(venv)` showing in the prompt:

```powershell
pip install -r requirements.txt
```

This installs `requests`, `pandas`, `numpy`, `SQLAlchemy`,
`psycopg2-binary`, `matplotlib`, `python-dotenv` and `pytest`.

Check that everything is installed:

```powershell
pip list
```

---

## 14. Creating the PostgreSQL database in pgAdmin 4

You can let the pipeline create the database for you (it does this
automatically on `--load`). To create it manually instead:

1. Open **pgAdmin 4** and connect to your local server.
2. Right-click **Databases -> Create -> Database...**
3. Name it exactly:

   ```
   crypto_currency_analytics
   ```

4. Click **Save**.
5. Select the new database and open **Tools -> Query Tool**.

You do **not** need to create the tables by hand - `python main.py --load`
creates all four tables, their constraints and their indexes. If you prefer
to do it manually, copy the DDL from
[`docs/DATABASE_SCHEMA.md`](docs/DATABASE_SCHEMA.md).

---

## 15. Configuring .env

The project reads all secrets from a file called `.env` in the project
root. A template is provided.

**Windows PowerShell:**

```powershell
Copy-Item .env.example .env
```

**Command Prompt:**

```cmd
copy .env.example .env
```

Open `.env` and fill in your own values:

```ini
COINGECKO_API_KEY=CG-your-real-key-here

DATABASE_URL=postgresql+psycopg2://postgres:YOUR_PASSWORD@localhost:5432/crypto_currency_analytics

VS_CURRENCY=usd

HISTORY_DAYS=30
```

Notes:

* `DATABASE_URL` format is
  `postgresql+psycopg2://USERNAME:PASSWORD@HOST:PORT/DATABASE`.
* If your password contains `@`, `:`, `/` or `#`, it must be
  percent-encoded (e.g. `p@ss` becomes `p%40ss`).
* `.env` is listed in `.gitignore` and is **not** included in the
  submitted ZIP. Only `.env.example` is.

---

## 16. Changing your PostgreSQL username and password

You never need to edit any Python file. Open `.env` and change the
username or password inside `DATABASE_URL`:

```ini
# different user
DATABASE_URL=postgresql+psycopg2://myuser:mypassword@localhost:5432/crypto_currency_analytics

# different port
DATABASE_URL=postgresql+psycopg2://postgres:mypassword@localhost:5433/crypto_currency_analytics
```

Save the file and run the pipeline again. Nothing else changes.

The same applies to the API key: edit `COINGECKO_API_KEY` in `.env`.

---

## 17. Adding more cryptocurrencies

Open `coin_list.txt` and add one **CoinGecko coin id** per line:

```
bitcoin
ethereum
tether
binancecoin
ripple
solana
dogecoin
cardano
tron
avalanche-2
litecoin
polkadot
chainlink
```

Rules the loader applies automatically:

* lines starting with `#` are comments
* blank lines are ignored
* surrounding spaces are trimmed
* duplicate ids are removed
* invalid ids are skipped with a message

To find a coin's id, look at the end of its CoinGecko URL
(`.../coins/litecoin` -> `litecoin`), or fetch the full list:
https://api.coingecko.com/api/v3/coins/list

No Python code needs to change.

---

## 18. Changing the quote currency

Set `VS_CURRENCY` in `.env`:

```ini
VS_CURRENCY=inr
```

Supported values include `usd`, `inr`, `eur`, `gbp`, `jpy`, `aud`, `cad`.
The currency is stored in the `quote_currency` column, so rows in different
currencies never mix.

After changing it, run the pipeline again. Existing rows for the old
currency stay in the database and are distinguished by `quote_currency`.

---

## 19. Running the ETL pipeline

Run everything:

```powershell
python main.py
```

That is the same as `python main.py --all`. It performs, in order:

1. read `coin_list.txt`
2. check API connectivity
3. extract current market data
4. extract historical data
5. extract coin metadata
6. save raw JSON
7. clean and standardise with pandas
8. validate and split valid / rejected rows
9. write the processed CSV files
10. write the data quality report
11. connect to PostgreSQL
12. create the tables
13. load `cryptocurrencies`
14. load `market_snapshots`
15. load `historical_prices`
16. record `extraction_logs`
17. run the business SQL
18. draw the charts
19. write the pipeline summary

### Running individual steps

```powershell
python main.py --extract     # only call the API
python main.py --transform   # only clean and write CSV files
python main.py --load        # only create tables and load PostgreSQL
python main.py --analyze     # only run SQL, charts and reports
```

`--transform`, `--load` and `--analyze` reuse the raw JSON already on disk,
so you can re-run them as often as you like without calling the API again.

### Expected console output

```
========================================================================
 STEP 3 - LOAD (PostgreSQL)
========================================================================
  Created database 'crypto_currency_analytics'
   connected: PostgreSQL 16.2 on x86_64-pc-windows
   tables created or already present
   loaded    10 rows into cryptocurrencies
   loaded    10 rows into market_snapshots
   loaded   310 rows into historical_prices
   loaded    22 rows into extraction_logs
   rows now in the database: cryptocurrencies=10, market_snapshots=10, historical_prices=310, extraction_logs=13
```

---

## 20. Database tables

Database: `crypto_currency_analytics`

| Table | Rows (10 coins) | Purpose |
|-------|-----------------|---------|
| `cryptocurrencies` | 10 | Coin identity: name, symbol, category, genesis date |
| `market_snapshots` | 10 per run | Current price, market cap, volume, 24h change, supply |
| `historical_prices` | 310 | Daily price, market cap, volume, daily return |
| `extraction_logs` | 1 per API call | What was requested, what succeeded, any error |

Key design points:

* `market_snapshots.crypto_id` and `historical_prices.crypto_id` are
  **foreign keys** to `cryptocurrencies.crypto_id`.
* `UNIQUE (crypto_id, quote_currency, extracted_at)` prevents the same
  snapshot being loaded twice.
* `UNIQUE (crypto_id, quote_currency, recorded_at)` prevents duplicate
  historical observations.
* Money columns use `NUMERIC`, not `FLOAT`, so sums and percentages are
  exact.
* `max_supply` is nullable, because uncapped coins genuinely have no value.

Full detail: [`docs/DATABASE_SCHEMA.md`](docs/DATABASE_SCHEMA.md).

---

## 21. Business SQL queries

`sql/business_queries.sql` contains **19 queries**. Run them in the pgAdmin
4 Query Tool, or let `python main.py --analyze` execute them all and write
the results to `outputs/reports/business_query_results.txt`.

| # | Query | SQL concepts |
|---|-------|--------------|
| 1 | Display all cryptocurrencies | `SELECT`, `ORDER BY` |
| 2 | Current prices of all coins | `JOIN`, subquery |
| 3 | Highest market capitalisation | `JOIN`, `ORDER BY`, `LIMIT` |
| 4 | Highest 24h trading volume | `JOIN`, `ORDER BY`, `LIMIT` |
| 5 | Biggest 24h gain and loss | `UNION ALL`, subqueries |
| 6 | Average current price | `AVG`, `MIN`, `MAX`, `GROUP BY` |
| 7 | Average market capitalisation | `AVG`, `SUM`, `GROUP BY` |
| 8 | Total volume by quote currency | `GROUP BY` |
| 9 | Historical average price per coin | `JOIN`, `AVG`, `GROUP BY` |
| 10 | Highest and lowest historical price per coin | `MAX`, `MIN`, `GROUP BY` |
| 11 | Full current market information | `JOIN`, `NULLIF` |
| 12 | Historical price details | `JOIN`, `ORDER BY`, `LIMIT` |
| 13 | Coins above average market cap | **CTE**, `CROSS JOIN` |
| 14 | Historical summary per coin | **CTE**, `ROW_NUMBER`, `CASE` |
| 15 | Rank by market cap and share of total | **`RANK()`**, `SUM() OVER` |
| 16 | Latest observation per coin | **`ROW_NUMBER()`**, `PARTITION BY` |
| 17 | Compare price with previous day | **`LAG()`** |
| 18 | Historical volatility ranking | `STDDEV_SAMP`, `HAVING` |
| 19 | Extraction audit summary | `GROUP BY`, `SUM`, `MIN`, `MAX` |

Each query has a comment explaining the business purpose. Example - query
15 answers "how concentrated is the market?":

```sql
SELECT
    c.coin_name,
    RANK() OVER (ORDER BY s.market_cap DESC) AS market_cap_rank,
    ROUND(100.0 * s.market_cap / SUM(s.market_cap) OVER (), 2) AS pct_of_total
FROM market_snapshots AS s
JOIN cryptocurrencies AS c ON c.crypto_id = s.crypto_id
WHERE s.extracted_at = (SELECT MAX(extracted_at) FROM market_snapshots)
ORDER BY s.market_cap DESC;
```

---

## 22. Generated CSV files and reports

### `data/processed/`

| File | Contents |
|------|----------|
| `cleaned_market_data.csv` | Cleaned current snapshot, with derived metrics |
| `historical_price_data.csv` | All daily observations with daily returns |
| `cryptocurrency_metadata.csv` | Coin name, symbol, category, genesis date |
| `historical_summary.csv` | Per coin: average/min/max price, volatility |
| `rejected_records.csv` | Rows that failed validation, with the reason |

### `outputs/reports/`

| File | Contents |
|------|----------|
| `data_quality_report.txt` | Every validation rule and its result |
| `transformation_summary.txt` | Row counts and per-coin historical summary |
| `business_query_results.txt` | Output of all 19 SQL queries |
| `chart_summary.txt` | Which charts were created, skipped, or failed and why |
| `pipeline_summary.txt` | Status of each pipeline step |

### `data/raw/api/`

The original API responses, kept exactly as received:
`market_data.json`, `historical_data_<coin>.json`, `coin_metadata.json`,
`extraction_metadata.json`. These are never modified by later steps, so the
transformation can always be re-run and re-checked.

---

## 23. Generated charts

`outputs/charts/` - created by `python main.py --analyze`.

| File | Chart |
|------|-------|
| `current_prices.png` | Current price by coin (log scale) |
| `market_cap.png` | Market capitalisation by coin |
| `volume_24h.png` | 24-hour trading volume by coin |
| `price_change_24h.png` | 24-hour percentage change (green/red) |
| `history_bitcoin.png` | Bitcoin price trend |
| `history_ethereum.png` | Ethereum price trend |
| `history_comparison.png` | All coins indexed to 100 at the start |
| `history_avg_price.png` | Historical average price by coin |
| `history_volume.png` | Daily traded volume over time |
| `history_volatility.png` | Daily volatility by coin |

Log scales are used where values span several orders of magnitude; the
chart summary records why. A chart whose data is missing is skipped and the
reason is written to `outputs/reports/chart_summary.txt` - never drawn from
made-up values.

---

## 24. Running the automated tests

```powershell
python -m pytest tests/ -v
```

The suite runs **offline**: API calls are mocked with a fake `requests`
session and the database tests use a temporary SQLite database. No API key
and no PostgreSQL server are needed.

What is covered (76 tests):

| File | Coverage |
|------|----------|
| `test_extraction.py` | coin list parsing, id validation, success, 429 retry, 404 not retried, timeout, invalid JSON, interval fallback, raw file writing, fail-fast on unreachable API |
| `test_cleaning.py` | renaming, de-duplication, text standardisation, numeric coercion, nulls preserved, timestamps, history merge, metadata |
| `test_validation.py` | every rejection rule and the reason recorded |
| `test_metrics.py` | turnover, market cap share, supply percentage, daily returns, volatility formula |
| `test_database.py` | schema creation, PK/FK/UNIQUE, loading, idempotency, NULL handling, SQL file parsing |

Quiet mode:

```powershell
python -m pytest tests/ -q
```

---

## 25. Common errors and troubleshooting

| Error | Cause | Fix |
|-------|-------|-----|
| `ModuleNotFoundError: No module named 'pandas'` | Virtual environment not activated, or packages not installed | Activate with `.\venv\Scripts\Activate.ps1`, then `pip install -r requirements.txt` |
| `Activate.ps1 cannot be loaded because running scripts is disabled` | PowerShell execution policy | `Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass` |
| `FileNotFoundError: Coin list not found` | Wrong working directory | `cd` into the folder containing `main.py` |
| `CoinGeckoError: HTTP 401` | Invalid or expired API key | Check `COINGECKO_API_KEY` in `.env` |
| `CoinGeckoError: HTTP 429` | Rate limit hit | Wait a minute; the client already retries. Reduce `SECONDS_BETWEEN_CALLS` usage or add a key |
| `API is unreachable` | No internet, or CoinGecko is down | Check your connection. The pipeline keeps the existing raw files |
| `Could not connect to PostgreSQL` | Server not running, or wrong password | Start PostgreSQL; check `DATABASE_URL` in `.env` |
| `database "crypto_currency_analytics" does not exist` | Database not created | The pipeline creates it on `--load`; otherwise create it in pgAdmin |
| `password authentication failed for user "postgres"` | Wrong password in `DATABASE_URL` | Fix it in `.env` (section 16) |
| `FATAL: password authentication failed` with a special character | Password not URL-encoded | Encode `@` as `%40`, `#` as `%23`, etc. |
| Charts missing | Data unavailable for that chart | Read `outputs/reports/chart_summary.txt` for the reason |
| `No module named 'psycopg2'` | Driver not installed | `pip install psycopg2-binary` |

### Checking the database directly

```sql
-- in pgAdmin 4, Query Tool, database crypto_currency_analytics
SELECT COUNT(*) FROM cryptocurrencies;     -- expect 10
SELECT COUNT(*) FROM market_snapshots;     -- expect 10 per run
SELECT COUNT(*) FROM historical_prices;    -- expect 310
SELECT * FROM extraction_logs ORDER BY extraction_id DESC LIMIT 10;
```

If you run the pipeline twice, the counts must **not** double - that is the
idempotency guarantee described in section 20.

---

## Project structure

```
crypto_currency_analytics/
├── main.py                    pipeline entry point
├── config.py                  configuration from .env
├── requirements.txt
├── coin_list.txt              coins to track
├── .env.example               template (copy to .env)
├── .gitignore
├── README.md
├── extraction/
│   └── coingecko_api.py       API client, retries, raw storage, logging
├── transformation/
│   ├── cleaning.py            cleaning and standardisation
│   ├── validation.py          valid / rejected split
│   └── metrics.py             derived metrics and reports
├── database/
│   ├── connection.py          engine and transactions
│   ├── schema.py              tables, keys, constraints, indexes
│   └── load_data.py           idempotent loading and SQL runner
├── visualization/
│   └── charts.py              10 Matplotlib charts
├── sql/
│   └── business_queries.sql   19 business queries
├── data/
│   ├── raw/api/               raw API JSON
│   └── processed/             cleaned CSV files
├── outputs/
│   ├── charts/                PNG charts
│   └── reports/               text reports
├── tests/                     76 pytest tests
└── docs/
    ├── DATA_SOURCES.md
    ├── DATABASE_SCHEMA.md
    └── ETL_WORKFLOW.md
```

---

## Academic integrity note

This project is for academic data analysis. It is **not** investment advice
and produces no trading signals or price predictions. The historical window
is a limited 30-day sample, not the complete history of any asset.
#   c r y p t o _ c u r r e n c y _ a n a l y t i c s  
 #   c r y p t o _ c u r r e n c y _ a n a l y t i c s  
 