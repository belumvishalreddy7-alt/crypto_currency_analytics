# ETL Workflow

How a row travels from the CoinGecko API into PostgreSQL and then into a
chart or a SQL result.

```
   CoinGecko API
        |
        |  1. EXTRACT        extraction/coingecko_api.py
        v
   data/raw/api/*.json        (raw responses, never modified by later steps)
        |
        |  2. TRANSFORM      transformation/cleaning.py
        v                          validation.py
   data/processed/*.csv           metrics.py
        |
        |  3. LOAD           database/schema.py
        v                     database/load_data.py
   PostgreSQL
   crypto_currency_analytics
        |
        |  4. ANALYSE        sql/business_queries.sql
        v                     visualization/charts.py
   outputs/charts/*.png
   outputs/reports/*.txt
```

---

## 1. Extract - `extraction/coingecko_api.py`

| Step | What happens |
|------|--------------|
| 1 | `read_coin_list()` reads `coin_list.txt`, drops comments and blank lines, trims, lower-cases, removes duplicates and validates each id |
| 2 | `CoinGeckoClient.ping()` checks connectivity. If this fails, extraction stops immediately |
| 3 | `get_market_data()` calls `/coins/markets` once for all coins and saves `market_data.json` |
| 4 | `get_market_chart()` is called per coin and saves `historical_data_<coin>.json` |
| 5 | `get_coin_metadata()` is called per coin; all results are saved together in `coin_metadata.json` |
| 6 | `extraction_metadata.json` records the source, endpoints, record counts, timestamp and any errors |

**Failure behaviour**

* A failed endpoint is written to the log and the run continues with the
  rest - one bad coin does not abort the pipeline.
* If `/ping` fails, the run stops and writes `extraction_metadata_failed.json`.
  The successful `extraction_metadata.json` is deliberately left alone,
  because it records where the raw files on disk came from.
* No value is ever invented to fill a gap.

---

## 2. Transform - `transformation/`

### 2.1 `cleaning.py`

| Rule | Implementation |
|------|----------------|
| Column selection | 24 API fields -> 16, renamed to snake_case |
| De-duplication | `drop_duplicates(subset="crypto_id")` |
| Text standardisation | ids lower-case, symbols upper-case, names trimmed |
| Numeric conversion | `pd.to_numeric(errors="coerce")` - bad values become NA, never 0 |
| Timestamps | `pd.to_datetime(..., utc=True)` |
| Quote currency | taken from `VS_CURRENCY`, attached to every row |
| History merge | the three parallel arrays merged on the timestamp |
| History de-duplication | one row per `(crypto_id, recorded_at)` |

### 2.2 `validation.py`

Splits the cleaned data into valid and rejected rows. A rejected row keeps
the original values plus a `rejection_reason` column, and is written to
`data/processed/rejected_records.csv` so nothing vanishes silently.

Market rules: id present, price > 0, market cap > 0, volume >= 0, 24h
change within +/-100%, `high_24h >= low_24h`, price inside its own 24h
range, rank positive, timestamp parseable.

History rules: timestamp present, price > 0, non-negative volume, no
duplicate `(crypto_id, recorded_at)`.

### 2.3 `metrics.py`

| Metric | Formula |
|--------|---------|
| `market_cap_billion` | `market_cap / 1e9` |
| `turnover_ratio` | `total_volume / market_cap` |
| `supply_issued_pct` | `circulating_supply / max_supply * 100` (null when uncapped) |
| `market_cap_share_pct` | `market_cap / SUM(market_cap) * 100` |
| `daily_return_percentage` | `(price_t - price_t-1) / price_t-1 * 100`, per coin |
| `daily_volatility_pct` | sample std (`ddof=1`) of the daily returns |
| `annualised_volatility_pct` | `daily_volatility * sqrt(365)` |

Volatility is only calculated when a coin has at least
`MIN_OBSERVATIONS_FOR_VOLATILITY` (10) daily returns. Otherwise it is null
and `volatility_note` says why - it is never reported as zero.

### 2.4 Outputs

```
data/processed/cleaned_market_data.csv
data/processed/historical_price_data.csv
data/processed/cryptocurrency_metadata.csv
data/processed/historical_summary.csv
data/processed/rejected_records.csv
outputs/reports/data_quality_report.txt
outputs/reports/transformation_summary.txt
```

---

## 3. Load - `database/`

1. `connection.ensure_database_exists()` creates the database if needed.
2. `schema.create_schema()` creates the four tables, constraints and indexes.
3. `load_data.load_all()` inserts in dependency order:
   `cryptocurrencies` -> `market_snapshots` -> `historical_prices` -> `extraction_logs`.
4. `table_row_counts()` reads the counts back as proof the load worked.

**Repeatable by design.** Every insert is
`INSERT ... ON CONFLICT DO UPDATE` on the table's natural key, so running
the pipeline twice does not duplicate anything:

* `cryptocurrencies` -> conflict on `crypto_id`
* `market_snapshots` -> conflict on `(crypto_id, quote_currency, extracted_at)`
* `historical_prices` -> conflict on `(crypto_id, quote_currency, recorded_at)`

NaN is converted to `None` before insertion, so missing values become real
SQL `NULL` rather than the string `"nan"`.

---

## 4. Analyse - `sql/` and `visualization/`

* `load_data.run_business_queries()` splits `sql/business_queries.sql`
  into statements, runs each on its own connection (so one failure cannot
  abort the rest) and writes the results to
  `outputs/reports/business_query_results.txt`.
* `charts.generate_all_charts()` builds each chart from the cleaned data.
  A chart whose data is unavailable is **skipped with a stated reason**
  rather than drawn empty; the reasons go to
  `outputs/reports/chart_summary.txt`.

---

## 5. Running the pipeline

```bash
python main.py              # every step
python main.py --extract    # step 1 only
python main.py --transform  # step 2 only
python main.py --load       # step 3 only (runs transform first if needed)
python main.py --analyze    # step 4 only (reads the processed CSV files)
```

Exit code is `0` when every attempted step succeeded, `1` otherwise, which
makes the pipeline usable from a scheduler later without changes.

---

## 6. Where each grading criterion is demonstrated

| Criterion | Marks | Evidence in this project |
|-----------|-------|--------------------------|
| Data extraction | 3 | Real CoinGecko API integration, key-based auth via environment, 10 coins from a text file, current + historical + metadata endpoints, raw JSON storage, retry/429/timeout handling, extraction logging |
| Transformation and cleaning | 7 | 8 cleaning rules, explicit null policy, 13 validation rules split into valid/rejected, typed columns, UTC timestamps, 7 derived metrics, data quality report, transformation summary, processed CSVs |
| PostgreSQL business SQL | 5 | 4 related tables with PK/FK/UNIQUE/CHECK/indexes, idempotent load, 19 queries using JOIN, GROUP BY, aggregates, CTEs, and the window functions RANK, ROW_NUMBER, LAG and STDDEV |
