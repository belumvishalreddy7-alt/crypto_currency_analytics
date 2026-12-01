# Database Schema

Database name: **`crypto_currency_analytics`**
Database engine: **PostgreSQL 8.0+** (developed and tested against PostgreSQL 16)

The schema is defined once, in `database/schema.py`, using SQLAlchemy Core.
`database/schema.py` is the single source of truth: the tables below are
generated from it, so this document cannot drift away from the code.

---

## 1. Why four tables

| Table | Type | Purpose |
|-------|------|---------|
| `cryptocurrencies` | dimension | One row per coin: name, symbol, category, genesis date. |
| `market_snapshots` | fact | Current market data, one row per coin per extraction run. |
| `historical_prices` | fact | Daily observations, one row per coin per timestamp. |
| `extraction_logs` | audit | One row per API call: what was requested, what came back. |

Keeping identity (`cryptocurrencies`) separate from measurement
(`market_snapshots`, `historical_prices`) is what makes the JOIN queries in
`sql/business_queries.sql` meaningful: the coin name is stored once, not
repeated on every one of the 310 historical rows.

---

## 2. Entity relationships

```
cryptocurrencies
   crypto_id (PK)
        |
        | 1 : many           1 : many
        +------------> market_snapshots (crypto_id FK)
        |
        +------------> historical_prices (crypto_id FK)

extraction_logs   (no foreign key: a failed call may reference a coin
                   that never made it into the database)
```

---

## 3. Keys, constraints and indexes

### Primary keys
* `cryptocurrencies.crypto_id` - the CoinGecko id, e.g. `bitcoin`
* `market_snapshots.snapshot_id` - surrogate `SERIAL`
* `historical_prices.historical_id` - surrogate `SERIAL`
* `extraction_logs.extraction_id` - surrogate `SERIAL`

### Foreign keys
* `market_snapshots.crypto_id` -> `cryptocurrencies.crypto_id` (`ON DELETE CASCADE`)
* `historical_prices.crypto_id` -> `cryptocurrencies.crypto_id` (`ON DELETE CASCADE`)

The load order therefore has to be: cryptocurrencies first, then the two
fact tables. `database/load_data.py::load_all` enforces this.

### Unique constraints (this is what makes the load repeatable)
* `uq_market_snapshot (crypto_id, quote_currency, extracted_at)`
  One row per coin per extraction run. Re-running the loader updates that
  row instead of inserting a second one.
* `uq_historical_observation (crypto_id, quote_currency, recorded_at)`
  One row per coin per timestamp. Historical observations from earlier
  runs are never overwritten or duplicated.

### CHECK constraints
These are a second line of defence after the pandas validation step; they
reject impossible values even if something bypasses the pipeline.

* `current_price > 0`
* `market_cap > 0`
* `total_volume >= 0`
* `price > 0` (historical)
* `extraction_status IN ('success', 'failed', 'partial')`

### Indexes
* `idx_market_snapshots_crypto` on `market_snapshots.market_cap DESC` -
  most queries order by market cap.
* `idx_historical_crypto_time` on `historical_prices (crypto_id, recorded_at)` -
  the window-function queries partition by coin and order by time.

### Data types
* Money and prices use **`NUMERIC`**, never `FLOAT`, so no binary rounding
  error creeps into sums or percentages.
* `current_price` is `NUMERIC(24, 8)` - eight decimal places keeps values
  like `0.00000373` intact.
* Supply figures are `NUMERIC(30, 4)` because circulating supplies run into
  the hundreds of billions.
* All timestamps are `TIMESTAMP WITH TIME ZONE`, and the pipeline always
  writes UTC.
* `max_supply` and `total_supply` are **nullable**: a coin with no hard cap
  genuinely has no value there, and storing 0 would corrupt averages.

---

## 4. Generated DDL

```sql
CREATE TABLE cryptocurrencies (
	crypto_id VARCHAR(60) NOT NULL, 
	coin_name VARCHAR(120) NOT NULL, 
	symbol VARCHAR(20) NOT NULL, 
	category VARCHAR(120), 
	genesis_date DATE, 
	source VARCHAR(60) DEFAULT 'coingecko' NOT NULL, 
	created_at TIMESTAMP WITH TIME ZONE NOT NULL, 
	PRIMARY KEY (crypto_id)
);

CREATE TABLE market_snapshots (
	snapshot_id SERIAL NOT NULL, 
	crypto_id VARCHAR(60) NOT NULL, 
	quote_currency VARCHAR(10) NOT NULL, 
	current_price NUMERIC(24, 8) NOT NULL, 
	market_cap NUMERIC(26, 2) NOT NULL, 
	market_cap_rank INTEGER, 
	total_volume NUMERIC(26, 2) NOT NULL, 
	high_24h NUMERIC(24, 8), 
	low_24h NUMERIC(24, 8), 
	price_change_24h NUMERIC(24, 8), 
	price_change_percentage_24h NUMERIC(12, 4), 
	circulating_supply NUMERIC(30, 4), 
	total_supply NUMERIC(30, 4), 
	max_supply NUMERIC(30, 4), 
	last_updated TIMESTAMP WITH TIME ZONE, 
	extracted_at TIMESTAMP WITH TIME ZONE NOT NULL, 
	PRIMARY KEY (snapshot_id), 
	CONSTRAINT uq_market_snapshot UNIQUE (crypto_id, quote_currency, extracted_at), 
	CONSTRAINT ck_snapshot_price_positive CHECK (current_price > 0), 
	CONSTRAINT ck_snapshot_market_cap_positive CHECK (market_cap > 0), 
	CONSTRAINT ck_snapshot_volume_non_negative CHECK (total_volume >= 0), 
	FOREIGN KEY(crypto_id) REFERENCES cryptocurrencies (crypto_id) ON DELETE CASCADE
);

CREATE INDEX idx_market_snapshots_crypto ON market_snapshots (market_cap DESC);

CREATE TABLE historical_prices (
	historical_id SERIAL NOT NULL, 
	crypto_id VARCHAR(60) NOT NULL, 
	quote_currency VARCHAR(10) NOT NULL, 
	recorded_at TIMESTAMP WITH TIME ZONE NOT NULL, 
	price NUMERIC(24, 8) NOT NULL, 
	market_cap NUMERIC(26, 2), 
	total_volume NUMERIC(26, 2), 
	daily_return_percentage NUMERIC(14, 6), 
	PRIMARY KEY (historical_id), 
	CONSTRAINT uq_historical_observation UNIQUE (crypto_id, quote_currency, recorded_at), 
	CONSTRAINT ck_history_price_positive CHECK (price > 0), 
	FOREIGN KEY(crypto_id) REFERENCES cryptocurrencies (crypto_id) ON DELETE CASCADE
);

CREATE INDEX idx_historical_crypto_time ON historical_prices (crypto_id, recorded_at);

CREATE TABLE extraction_logs (
	extraction_id SERIAL NOT NULL, 
	source_name VARCHAR(60) NOT NULL, 
	endpoint VARCHAR(120) NOT NULL, 
	crypto_id VARCHAR(60), 
	extraction_status VARCHAR(20) NOT NULL, 
	records_extracted INTEGER DEFAULT '0' NOT NULL, 
	extraction_timestamp TIMESTAMP WITH TIME ZONE NOT NULL, 
	error_message VARCHAR(500), 
	PRIMARY KEY (extraction_id), 
	CONSTRAINT ck_extraction_status CHECK (extraction_status IN ('success', 'failed', 'partial'))
);
```

---

## 5. Creating the database

The pipeline does this for you (`python main.py --load`), but manually:

```sql
CREATE DATABASE crypto_currency_analytics;
```

Then either run `python main.py --load` (recommended - it creates the
tables, loads the data and records the extraction log) or copy the DDL
above into the pgAdmin 4 Query Tool.

---

## 6. Useful verification queries

```sql
-- how many rows are in each table
SELECT 'cryptocurrencies' AS table_name, COUNT(*) FROM cryptocurrencies
UNION ALL SELECT 'market_snapshots',  COUNT(*) FROM market_snapshots
UNION ALL SELECT 'historical_prices', COUNT(*) FROM historical_prices
UNION ALL SELECT 'extraction_logs',   COUNT(*) FROM extraction_logs;

-- prove the load is idempotent: run it twice, this number must not change
SELECT COUNT(*) FROM historical_prices;

-- confirm nulls are real nulls, not zeros
SELECT crypto_id, max_supply FROM market_snapshots WHERE max_supply IS NULL;
```
