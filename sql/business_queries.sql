-- =====================================================================
--  CRYPTOCURRENCY MARKET DATA ANALYTICS
--  sql/business_queries.sql
--
--  Business analysis queries for the PostgreSQL database
--  crypto_currency_analytics.
--
--  Run them in pgAdmin 4 (Query Tool) or with:
--      psql -U postgres -d crypto_currency_analytics -f sql/business_queries.sql
--
--  Tables used
--    cryptocurrencies   one row per coin
--    market_snapshots   current market data, one row per coin per run
--    historical_prices  daily observations, one row per coin per day
--    extraction_logs    audit trail of the extraction step
--
--  IMPORTANT: market_snapshots can hold more than one snapshot over time
--  (one per extraction run). Queries that describe "current" data
--  therefore filter on the newest extracted_at value.
-- =====================================================================


-- =====================================================================
-- SECTION 1: BASIC QUERIES
-- =====================================================================

-- Q1. Display all available cryptocurrencies.
-- Purpose: confirm which coins the pipeline is tracking and show the
-- reference data attached to each one.
SELECT
    c.crypto_id,
    c.coin_name,
    c.symbol,
    c.category,
    c.genesis_date,
    c.source
FROM cryptocurrencies AS c
ORDER BY c.coin_name;


-- Q2. Display current market prices of all cryptocurrencies.
-- Purpose: the headline view - latest price and 24h move for every coin.
SELECT
    c.coin_name,
    c.symbol,
    s.current_price,
    s.quote_currency,
    s.price_change_percentage_24h
FROM market_snapshots AS s
JOIN cryptocurrencies AS c ON c.crypto_id = s.crypto_id
WHERE s.extracted_at = (SELECT MAX(extracted_at) FROM market_snapshots)
ORDER BY s.current_price DESC;


-- Q3. Find the cryptocurrency with the highest market capitalisation.
-- Purpose: identify the market leader.
SELECT
    c.coin_name,
    c.symbol,
    s.market_cap,
    s.market_cap_rank
FROM market_snapshots AS s
JOIN cryptocurrencies AS c ON c.crypto_id = s.crypto_id
WHERE s.extracted_at = (SELECT MAX(extracted_at) FROM market_snapshots)
ORDER BY s.market_cap DESC
LIMIT 1;


-- Q4. Find the cryptocurrency with the highest 24-hour trading volume.
-- Purpose: show which coin is being traded most actively right now.
SELECT
    c.coin_name,
    c.symbol,
    s.total_volume,
    s.quote_currency
FROM market_snapshots AS s
JOIN cryptocurrencies AS c ON c.crypto_id = s.crypto_id
WHERE s.extracted_at = (SELECT MAX(extracted_at) FROM market_snapshots)
ORDER BY s.total_volume DESC
LIMIT 1;


-- Q5. Find the cryptocurrencies with the highest 24-hour price increase
--     and the largest 24-hour decrease.
-- Purpose: separate the day's winners from its losers.
(
    SELECT
        c.coin_name,
        s.price_change_percentage_24h,
        'biggest gain' AS label
    FROM market_snapshots AS s
    JOIN cryptocurrencies AS c ON c.crypto_id = s.crypto_id
    WHERE s.extracted_at = (SELECT MAX(extracted_at) FROM market_snapshots)
    ORDER BY s.price_change_percentage_24h DESC
    LIMIT 1
)
UNION ALL
(
    SELECT
        c.coin_name,
        s.price_change_percentage_24h,
        'biggest loss' AS label
    FROM market_snapshots AS s
    JOIN cryptocurrencies AS c ON c.crypto_id = s.crypto_id
    WHERE s.extracted_at = (SELECT MAX(extracted_at) FROM market_snapshots)
    ORDER BY s.price_change_percentage_24h ASC
    LIMIT 1
);


-- =====================================================================
-- SECTION 2: GROUP BY AND AGGREGATE QUERIES
-- =====================================================================

-- Q6. Calculate the average current price of the selected cryptocurrencies.
-- Purpose: a single summary figure for the tracked set.
-- Note: the average is skewed by Bitcoin, which is why the median is
-- shown next to it for comparison.
SELECT
    COUNT(*)                        AS coins,
    ROUND(AVG(s.current_price), 4)  AS average_current_price,
    ROUND(MIN(s.current_price), 8)  AS lowest_price,
    ROUND(MAX(s.current_price), 2)  AS highest_price,
    s.quote_currency
FROM market_snapshots AS s
WHERE s.extracted_at = (SELECT MAX(extracted_at) FROM market_snapshots)
GROUP BY s.quote_currency;


-- Q7. Calculate average market capitalisation.
-- Purpose: how large is the average tracked coin, and how much does one
-- coin distort that average?
SELECT
    s.quote_currency,
    COUNT(*)                                   AS coins,
    ROUND(AVG(s.market_cap) / 1e9, 2)          AS avg_market_cap_billions,
    ROUND(SUM(s.market_cap) / 1e9, 2)          AS total_market_cap_billions,
    ROUND(MAX(s.market_cap) / 1e9, 2)          AS largest_market_cap_billions
FROM market_snapshots AS s
WHERE s.extracted_at = (SELECT MAX(extracted_at) FROM market_snapshots)
GROUP BY s.quote_currency;


-- Q8. Calculate total trading volume by quote currency.
-- Purpose: verify the volume totals per currency, which matters if the
-- pipeline is run with VS_CURRENCY=inr as well as usd.
SELECT
    s.quote_currency,
    COUNT(*)                             AS snapshots,
    ROUND(SUM(s.total_volume) / 1e9, 2)  AS total_volume_billions,
    ROUND(AVG(s.total_volume) / 1e6, 2)  AS avg_volume_millions
FROM market_snapshots AS s
GROUP BY s.quote_currency
ORDER BY total_volume_billions DESC;


-- Q9. Calculate cryptocurrency-wise historical average prices.
-- Purpose: compare each coin's average price across the historical window.
SELECT
    c.coin_name,
    c.symbol,
    COUNT(*)                        AS observations,
    ROUND(AVG(h.price), 8)          AS avg_historical_price,
    h.quote_currency
FROM historical_prices AS h
JOIN cryptocurrencies AS c ON c.crypto_id = h.crypto_id
GROUP BY c.coin_name, c.symbol, h.quote_currency
ORDER BY avg_historical_price DESC;


-- Q10. Find the highest and lowest historical prices for each cryptocurrency.
-- Purpose: show the trading range inside the historical window, which is
-- NOT the all-time high or low of the asset.
SELECT
    c.coin_name,
    ROUND(MAX(h.price), 8) AS highest_price,
    ROUND(MIN(h.price), 8) AS lowest_price,
    ROUND(MAX(h.price) - MIN(h.price), 8) AS price_range,
    COUNT(*)               AS observations
FROM historical_prices AS h
JOIN cryptocurrencies AS c ON c.crypto_id = h.crypto_id
GROUP BY c.coin_name
ORDER BY price_range DESC;


-- =====================================================================
-- SECTION 3: JOIN QUERIES
-- =====================================================================

-- Q11. Join cryptocurrencies and market_snapshots to display complete
--      current market information.
-- Purpose: the main reporting view - identity, price, size, liquidity and
-- risk indicators in one table.
SELECT
    c.coin_name,
    c.symbol,
    c.category,
    s.current_price,
    s.market_cap,
    s.market_cap_rank,
    s.total_volume,
    s.high_24h,
    s.low_24h,
    s.price_change_percentage_24h,
    ROUND(s.total_volume / NULLIF(s.market_cap, 0), 6) AS turnover_ratio,
    s.last_updated
FROM cryptocurrencies AS c
JOIN market_snapshots AS s ON s.crypto_id = c.crypto_id
WHERE s.extracted_at = (SELECT MAX(extracted_at) FROM market_snapshots)
ORDER BY s.market_cap DESC;


-- Q12. Join cryptocurrencies and historical_prices to display historical
--      price details.
-- Purpose: attach the coin name and symbol to each observation so the
-- history is readable without a second lookup.
SELECT
    c.coin_name,
    c.symbol,
    h.recorded_at,
    h.price,
    h.market_cap,
    h.total_volume,
    h.daily_return_percentage
FROM historical_prices AS h
JOIN cryptocurrencies AS c ON c.crypto_id = h.crypto_id
WHERE h.crypto_id = 'bitcoin'
ORDER BY h.recorded_at DESC
LIMIT 15;


-- =====================================================================
-- SECTION 4: COMMON TABLE EXPRESSION (CTE) QUERIES
-- =====================================================================

-- Q13. Use a CTE to identify cryptocurrencies whose market capitalisation
--      is above the average market capitalisation.
-- Purpose: the mean market cap is pulled up by the largest coins, so
-- "above average" identifies genuine giants rather than healthy coins.
WITH latest_snapshot AS (
    SELECT crypto_id, market_cap, current_price
    FROM market_snapshots
    WHERE extracted_at = (SELECT MAX(extracted_at) FROM market_snapshots)
),
market_stats AS (
    SELECT AVG(market_cap) AS average_market_cap
    FROM latest_snapshot
)
SELECT
    c.coin_name,
    l.market_cap,
    ROUND(l.market_cap / 1e9, 2)      AS market_cap_billions,
    ROUND(m.average_market_cap / 1e9, 2) AS average_market_cap_billions,
    ROUND(l.market_cap - m.average_market_cap, 2) AS above_average_by
FROM latest_snapshot AS l
JOIN cryptocurrencies AS c ON c.crypto_id = l.crypto_id
CROSS JOIN market_stats AS m
WHERE l.market_cap > m.average_market_cap
ORDER BY l.market_cap DESC;


-- Q14. Use a CTE to calculate cryptocurrency-wise historical price summaries.
-- Purpose: one reusable summary row per coin - average, extremes, first
-- and last price, and the change across the whole window.
WITH price_summary AS (
    SELECT
        crypto_id,
        COUNT(*)      AS observations,
        AVG(price)    AS avg_price,
        MIN(price)    AS min_price,
        MAX(price)    AS max_price,
        AVG(total_volume) AS avg_volume
    FROM historical_prices
    GROUP BY crypto_id
),
first_last AS (
    SELECT
        crypto_id,
        MAX(CASE WHEN rn_asc  = 1 THEN price END) AS first_price,
        MAX(CASE WHEN rn_desc = 1 THEN price END) AS last_price
    FROM (
        SELECT
            crypto_id,
            price,
            ROW_NUMBER() OVER (PARTITION BY crypto_id ORDER BY recorded_at ASC)  AS rn_asc,
            ROW_NUMBER() OVER (PARTITION BY crypto_id ORDER BY recorded_at DESC) AS rn_desc
        FROM historical_prices
    ) AS numbered
    GROUP BY crypto_id
)
SELECT
    c.coin_name,
    p.observations,
    ROUND(p.avg_price, 8)  AS avg_price,
    ROUND(p.min_price, 8)  AS min_price,
    ROUND(p.max_price, 8)  AS max_price,
    ROUND(f.first_price, 8) AS first_price,
    ROUND(f.last_price, 8)  AS last_price,
    ROUND((f.last_price - f.first_price) / NULLIF(f.first_price, 0) * 100, 2) AS period_change_pct
FROM price_summary AS p
JOIN first_last AS f ON f.crypto_id = p.crypto_id
JOIN cryptocurrencies AS c ON c.crypto_id = p.crypto_id
ORDER BY period_change_pct DESC;


-- =====================================================================
-- SECTION 5: WINDOW FUNCTION QUERIES
-- =====================================================================

-- Q15. Use RANK() to rank cryptocurrencies by market capitalisation and
--      show each coin's share of the tracked market.
-- Purpose: concentration analysis - how much of the value sits in the
-- top one, three and ten coins.
SELECT
    c.coin_name,
    c.symbol,
    s.market_cap,
    RANK() OVER (ORDER BY s.market_cap DESC) AS market_cap_rank,
    ROUND(100.0 * s.market_cap / SUM(s.market_cap) OVER (), 2) AS pct_of_total,
    ROUND(SUM(s.market_cap) OVER (
              ORDER BY s.market_cap DESC
              ROWS BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW
          ) / 1e9, 2) AS running_total_billions
FROM market_snapshots AS s
JOIN cryptocurrencies AS c ON c.crypto_id = s.crypto_id
WHERE s.extracted_at = (SELECT MAX(extracted_at) FROM market_snapshots)
ORDER BY s.market_cap DESC;


-- Q16. Use ROW_NUMBER() to identify the latest available historical
--      observation for each cryptocurrency.
-- Purpose: "what was the most recent recorded price per coin?"
SELECT
    coin_name,
    symbol,
    recorded_at,
    price,
    total_volume
FROM (
    SELECT
        c.coin_name,
        c.symbol,
        h.recorded_at,
        h.price,
        h.total_volume,
        ROW_NUMBER() OVER (
            PARTITION BY h.crypto_id
            ORDER BY h.recorded_at DESC
        ) AS row_number
    FROM historical_prices AS h
    JOIN cryptocurrencies AS c ON c.crypto_id = h.crypto_id
) AS ranked
WHERE row_number = 1
ORDER BY coin_name;


-- Q17. Use LAG() to compare each historical price with the previous
--      observation for the same coin.
-- Purpose: measure day-over-day movement directly in SQL and check it
-- against the daily_return_percentage stored by the pipeline.
SELECT
    c.coin_name,
    h.recorded_at,
    h.price,
    LAG(h.price) OVER (
        PARTITION BY h.crypto_id
        ORDER BY h.recorded_at
    ) AS previous_price,
    ROUND(
        (h.price - LAG(h.price) OVER (
            PARTITION BY h.crypto_id
            ORDER BY h.recorded_at
        )) / NULLIF(LAG(h.price) OVER (
            PARTITION BY h.crypto_id
            ORDER BY h.recorded_at
        ), 0) * 100, 4
    ) AS change_pct_calculated,
    h.daily_return_percentage AS change_pct_stored
FROM historical_prices AS h
JOIN cryptocurrencies AS c ON c.crypto_id = h.crypto_id
WHERE h.crypto_id = 'ethereum'
ORDER BY h.recorded_at;


-- =====================================================================
-- SECTION 6: EXTRA QUERIES (data quality and risk)
-- =====================================================================

-- Q18. Historical volatility ranking.
-- Purpose: risk comparison. Volatility is the standard deviation of the
-- stored daily returns, so coins with too few observations are excluded by
-- the HAVING clause rather than shown as zero.
SELECT
    c.coin_name,
    COUNT(*)                                          AS observations,
    ROUND(STDDEV_SAMP(h.daily_return_percentage), 4)  AS daily_volatility_pct,
    ROUND((STDDEV_SAMP(h.daily_return_percentage) * SQRT(365))::numeric, 2) AS annualised_volatility_pct
FROM historical_prices AS h
JOIN cryptocurrencies AS c ON c.crypto_id = h.crypto_id
WHERE h.daily_return_percentage IS NOT NULL
GROUP BY c.coin_name
HAVING COUNT(*) >= 10
ORDER BY daily_volatility_pct DESC;


-- Q19. Extraction audit summary.
-- Purpose: prove the extraction step ran and show how many records each
-- endpoint produced.
SELECT
    source_name,
    extraction_status,
    COUNT(*)                   AS calls,
    SUM(records_extracted)     AS records,
    MIN(extraction_timestamp)  AS first_call,
    MAX(extraction_timestamp)  AS last_call
FROM extraction_logs
GROUP BY source_name, extraction_status
ORDER BY calls DESC;
