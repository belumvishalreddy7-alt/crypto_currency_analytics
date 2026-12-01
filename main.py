"""
main.py
=======
Entry point for the cryptocurrency ETL pipeline.

    python main.py             # same as --all
    python main.py --all       # extract, transform, load, analyse
    python main.py --extract   # step 1: call the CoinGecko API
    python main.py --transform # step 2: clean, validate, write CSV files
    python main.py --load      # step 3: create tables and load PostgreSQL
    python main.py --analyze   # step 4: run the SQL, charts and reports

Each step can be run on its own. --transform and --load read the raw JSON
that --extract saved, so the pipeline can be re-run without hitting the
API again.
"""

from __future__ import annotations

import argparse
import sys
import traceback
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd

import config
from database import connection, load_data, schema
from extraction import coingecko_api
from transformation import cleaning, metrics, validation
from visualization import charts


# ---------------------------------------------------------------------
# Small console helpers
# ---------------------------------------------------------------------
def banner(text: str) -> None:
    print()
    print("=" * 72)
    print(f" {text}")
    print("=" * 72)


def note(text: str) -> None:
    print(f"   {text}")


# ---------------------------------------------------------------------
# STEP 1: EXTRACT
# ---------------------------------------------------------------------
def step_extract() -> dict:
    """Call the CoinGecko API and save the raw JSON responses."""
    banner("STEP 1 - EXTRACT (CoinGecko API)")

    coin_ids = coingecko_api.read_coin_list()
    note(f"{len(coin_ids)} coin ids read from coin_list.txt")
    note(f"quote currency: {config.VS_CURRENCY.upper()}")

    if not config.API_KEY:
        note("COINGECKO_API_KEY is not set - using the public endpoints without a key")
        note("(the Demo key only raises the rate limit; the endpoints still work)")

    try:
        summary = coingecko_api.run_extraction(coin_ids)
    except Exception as exc:  # noqa: BLE001 - report and keep the old raw files
        print(f"   Extraction failed: {type(exc).__name__}: {exc}")
        print("   Existing raw files in data/raw/api/ were left untouched.")
        return {"status": "failed", "error": str(exc), "coin_ids": coin_ids}

    note(f"extraction status: {summary['status']}")
    if summary.get("errors"):
        note(f"{len(summary['errors'])} error(s) recorded in extraction_metadata.json")
    return summary


# ---------------------------------------------------------------------
# STEP 2: TRANSFORM
# ---------------------------------------------------------------------
def step_transform(coin_ids: list[str] | None = None) -> dict:
    """Clean, validate and enrich the raw data; write CSV files and reports."""
    banner("STEP 2 - TRANSFORM (clean, validate, enrich)")

    config.ensure_directories()

    if coin_ids is None:
        try:
            coin_ids = coingecko_api.read_coin_list()
        except (FileNotFoundError, ValueError) as exc:
            print(f"   Cannot read coin_list.txt: {exc}")
            return {"status": "failed", "error": str(exc)}

    # ---- 2a. load the raw files -------------------------------------
    try:
        raw_market = cleaning.load_market_raw()
    except FileNotFoundError as exc:
        print(f"   {exc}")
        print("   Run 'python main.py --extract' first.")
        return {"status": "failed", "error": str(exc)}

    metadata_raw = cleaning.load_metadata_raw()
    note(f"{len(raw_market)} raw market records loaded")

    # ---- 2b. clean ---------------------------------------------------
    market = cleaning.clean_market_data(raw_market)
    note(f"{len(market)} rows after cleaning and de-duplication")

    history, missing_history = cleaning.clean_history(coin_ids)
    note(f"{len(history)} historical observations for "
         f"{history['crypto_id'].nunique() if not history.empty else 0} coins")
    if missing_history:
        note(f"no historical data for: {', '.join(missing_history)}")

    metadata_frame = cleaning.clean_metadata(metadata_raw, coin_ids)
    metadata_frame["created_at"] = pd.Timestamp.now(tz="UTC")
    note(f"{len(metadata_frame)} coin metadata rows")

    # ---- 2c. validate ------------------------------------------------
    market_valid, market_rejected, checks = validation.validate_market_data(market)
    note(f"market snapshot: {len(market_valid)} valid, {len(market_rejected)} rejected")

    history_valid, history_rejected = validation.validate_history(history)
    note(f"historical data: {len(history_valid)} valid, {len(history_rejected)} rejected")

    # ---- 2d. metrics -------------------------------------------------
    market_valid = metrics.add_market_metrics(market_valid)
    history_valid = metrics.compute_daily_returns(history_valid)
    history_summary = metrics.summarise_history(history_valid)

    # ---- 2e. write the processed files -------------------------------
    paths = {}
    paths["market"] = cleaning.save_csv(market_valid, "cleaned_market_data.csv")
    paths["history"] = cleaning.save_csv(history_valid, "historical_price_data.csv")
    paths["metadata"] = cleaning.save_csv(metadata_frame, "cryptocurrency_metadata.csv")
    paths["summary"] = cleaning.save_csv(history_summary, "historical_summary.csv")

    rejected_frames = [f for f in (market_rejected, history_rejected) if not f.empty]
    if rejected_frames:
        rejected = pd.concat(rejected_frames, ignore_index=True)
    else:
        rejected = pd.DataFrame(columns=["crypto_id", "rejection_reason"])
    paths["rejected"] = cleaning.save_csv(rejected, "rejected_records.csv")

    # ---- 2f. reports --------------------------------------------------
    quality_report = metrics.build_data_quality_report(
        market_valid, market_rejected, history_valid, history_rejected,
        checks, missing_history,
    )
    quality_path = config.REPORTS_DIR / "data_quality_report.txt"
    quality_path.write_text(quality_report, encoding="utf-8")

    summary_path = config.REPORTS_DIR / "transformation_summary.txt"
    summary_path.write_text(
        _transformation_summary(market_valid, history_valid, history_summary,
                                market_rejected, history_rejected, missing_history),
        encoding="utf-8",
    )

    note(f"CSV files written to {config.DATA_PROCESSED_DIR}")
    note(f"reports written to {config.REPORTS_DIR}")

    return {
        "status": "success",
        "market": market_valid,
        "history": history_valid,
        "metadata": metadata_frame,
        "history_summary": history_summary,
        "market_rejected": market_rejected,
        "history_rejected": history_rejected,
        "paths": {k: str(v) for k, v in paths.items()},
        "missing_history": missing_history,
    }


def _transformation_summary(market, history, summary, market_rejected,
                            history_rejected, missing_history) -> str:
    lines = [
        "=" * 70,
        " TRANSFORMATION SUMMARY",
        "=" * 70,
        f" Generated at : {datetime.now(timezone.utc).strftime('%Y-%m-%d %H:%M:%S UTC')}",
        f" Quote currency: {config.VS_CURRENCY.upper()}",
        "",
        f" Coins in current snapshot : {len(market)}",
        f" Rejected market rows      : {len(market_rejected)}",
        f" Historical observations   : {len(history)}",
        f" Rejected history rows     : {len(history_rejected)}",
        f" Coins with history        : {history['crypto_id'].nunique() if not history.empty else 0}",
    ]
    if missing_history:
        lines.append(f" Coins without history     : {', '.join(missing_history)}")
    lines.append("")

    if not summary.empty:
        lines.append(" Historical summary (per coin)")
        lines.append("-" * 70)
        lines.append(
            f" {'coin':<14}{'obs':>5}{'avg price':>16}{'change %':>12}{'volatility %':>15}"
        )
        for _, row in summary.iterrows():
            volatility = row["daily_volatility_pct"]
            volatility_text = f"{volatility:.3f}" if pd.notna(volatility) else "n/a"
            lines.append(
                f" {row['crypto_id']:<14}{int(row['observations']):>5}"
                f"{row['avg_price']:>16,.6g}{row['period_change_pct']:>12.2f}"
                f"{volatility_text:>15}"
            )
        lines.append("")
        notes = summary[summary["volatility_note"] != ""]
        if not notes.empty:
            lines.append(" Volatility not calculated:")
            for _, row in notes.iterrows():
                lines.append(f"   - {row['crypto_id']}: {row['volatility_note']}")
            lines.append("")

    lines.append("=" * 70)
    return "\n".join(lines)


# ---------------------------------------------------------------------
# STEP 3: LOAD
# ---------------------------------------------------------------------
def step_load(transformed: dict | None = None) -> dict:
    """Create the database and tables, then load the transformed data."""
    banner("STEP 3 - LOAD (PostgreSQL)")

    if transformed is None:
        transformed = step_transform()
        if transformed.get("status") != "success":
            return {"status": "failed", "error": "transform step did not succeed"}

    # ---- 3a. connect --------------------------------------------------
    try:
        connection.ensure_database_exists()
        engine = connection.get_engine()
        ok, message = connection.test_connection(engine)
    except Exception as exc:  # noqa: BLE001
        print(f"   Could not connect to PostgreSQL: {type(exc).__name__}: {exc}")
        print("   Check DATABASE_URL in your .env file.")
        return {"status": "failed", "error": str(exc)}

    if not ok:
        print(f"   Database connection failed: {message}")
        print("   Check that PostgreSQL is running and DATABASE_URL is correct.")
        return {"status": "failed", "error": message}

    note(f"connected: {message}")

    # ---- 3b. create tables -------------------------------------------
    schema.create_schema(engine)
    note("tables created or already present")

    # ---- 3c. load -----------------------------------------------------
    extraction_summary = None
    metadata_path = config.DATA_RAW_DIR / "extraction_metadata.json"
    if metadata_path.exists():
        extraction_summary = cleaning.load_json(metadata_path)

    counts = load_data.load_all(
        engine,
        transformed["metadata"],
        transformed["market"],
        transformed["history"],
        extraction_summary,
    )
    for table, count in counts.items():
        note(f"loaded {count:>5} rows into {table}")

    # ---- 3d. verify ---------------------------------------------------
    actual = load_data.table_row_counts(engine)
    note("rows now in the database: "
         + ", ".join(f"{k}={v}" for k, v in actual.items()))

    return {"status": "success", "counts": counts, "actual": actual, "engine": engine}


# ---------------------------------------------------------------------
# STEP 4: ANALYSE
# ---------------------------------------------------------------------
def step_analyze(engine=None, transformed: dict | None = None) -> dict:
    """Run the business SQL, generate the charts and write the reports."""
    banner("STEP 4 - ANALYSE (SQL, charts, reports)")

    config.ensure_directories()
    results: dict = {"status": "success"}

    # ---- 4a. business SQL --------------------------------------------
    if engine is None:
        try:
            engine = connection.get_engine()
            ok, message = connection.test_connection(engine)
        except Exception as exc:  # noqa: BLE001
            ok, message = False, str(exc)

        if not ok:
            print(f"   Skipping SQL analysis - database unavailable ({message})")
            results["sql"] = {"status": "skipped", "reason": message}
            engine = None

    if engine is not None:
        query_results = load_data.run_business_queries(engine)
        note(f"{len(query_results)} queries executed")
        sql_report = config.REPORTS_DIR / "business_query_results.txt"
        sql_report.write_text(_format_query_results(query_results), encoding="utf-8")
        note(f"results written to {sql_report.name}")
        results["sql"] = {"status": "success", "queries": len(query_results),
                          "report": str(sql_report)}

    # ---- 4b. charts ---------------------------------------------------
    market, history, summary = _analysis_inputs(transformed)
    chart_results = charts.generate_all_charts(market, history, summary)
    created = sum(1 for c in chart_results if c["status"] == "created")
    note(f"{created} of {len(chart_results)} charts created")

    chart_report = config.REPORTS_DIR / "chart_summary.txt"
    chart_report.write_text(_format_chart_summary(chart_results), encoding="utf-8")
    results["charts"] = chart_results

    return results


def _analysis_inputs(transformed: dict | None):
    """Get market / history / summary frames, from memory or from CSV."""
    if transformed and transformed.get("status") == "success":
        return (transformed["market"], transformed["history"],
                transformed["history_summary"])

    market = pd.read_csv(config.DATA_PROCESSED_DIR / "cleaned_market_data.csv")
    history = pd.read_csv(config.DATA_PROCESSED_DIR / "historical_price_data.csv",
                          parse_dates=["recorded_at"])
    summary_path = config.DATA_PROCESSED_DIR / "historical_summary.csv"
    summary = pd.read_csv(summary_path) if summary_path.exists() else pd.DataFrame()
    return market, history, summary


def _format_query_results(results) -> str:
    lines = ["=" * 78, " BUSINESS SQL QUERY RESULTS", "=" * 78, ""]
    for index, (title, frame) in enumerate(results, start=1):
        lines.append("-" * 78)
        lines.append(f"[{index}] {title}")
        lines.append("-" * 78)
        if frame.empty:
            lines.append("  (no rows returned)")
        else:
            lines.append(frame.to_string(index=False, max_rows=40))
        lines.append("")
    return "\n".join(lines)


def _format_chart_summary(results) -> str:
    lines = ["=" * 70, " CHART SUMMARY", "=" * 70, ""]
    for item in results:
        lines.append(f" {item['chart']:<22} {item['status']:<9} {item['path'] or ''}")
        if item.get("note"):
            lines.append(f" {'':<22} note: {item['note']}")
    lines.append("")
    skipped = [c for c in results if c["status"] != "created"]
    if skipped:
        lines.append(" Charts not created and why:")
        for item in skipped:
            lines.append(f"   - {item['chart']}: {item['note']}")
    lines.append("=" * 70)
    return "\n".join(lines)


# ---------------------------------------------------------------------
# Pipeline summary
# ---------------------------------------------------------------------
def write_pipeline_summary(stages: dict) -> Path:
    lines = [
        "=" * 72,
        " PIPELINE EXECUTION SUMMARY",
        "=" * 72,
        f" Run at        : {datetime.now(timezone.utc).strftime('%Y-%m-%d %H:%M:%S UTC')}",
        f" Quote currency: {config.VS_CURRENCY.upper()}",
        f" Database      : {config.DATABASE_URL.split('@')[-1]}",
        "",
    ]
    for name, value in stages.items():
        lines.append(f" {name:<12} {value}")
    lines.append("")
    lines.append("=" * 72)
    text = "\n".join(lines)

    path = config.REPORTS_DIR / "pipeline_summary.txt"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


# ---------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------
def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Cryptocurrency Market Data Analytics - Python ETL pipeline"
    )
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--all", action="store_true",
                       help="run every step (default)")
    group.add_argument("--extract", action="store_true",
                       help="call the CoinGecko API and save raw JSON")
    group.add_argument("--transform", action="store_true",
                       help="clean, validate and write CSV files")
    group.add_argument("--load", action="store_true",
                       help="create tables and load PostgreSQL")
    group.add_argument("--analyze", action="store_true",
                       help="run SQL queries, charts and reports")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    config.ensure_directories()

    stages: dict[str, str] = {}
    transformed = None

    try:
        if args.extract:
            summary = step_extract()
            stages["extract"] = summary.get("status", "unknown")
            return 0 if summary.get("status") != "failed" else 1

        if args.transform:
            transformed = step_transform()
            stages["transform"] = transformed.get("status", "unknown")
            write_pipeline_summary(stages)
            return 0 if transformed.get("status") == "success" else 1

        if args.load:
            loaded = step_load()
            stages["load"] = loaded.get("status", "unknown")
            write_pipeline_summary(stages)
            return 0 if loaded.get("status") == "success" else 1

        if args.analyze:
            analysed = step_analyze()
            stages["analyze"] = analysed.get("status", "unknown")
            write_pipeline_summary(stages)
            return 0

        # ---- default: --all -------------------------------------------
        summary = step_extract()
        stages["extract"] = summary.get("status", "unknown")

        transformed = step_transform()
        stages["transform"] = transformed.get("status", "unknown")

        loaded = step_load(transformed) if transformed.get("status") == "success" else {}
        stages["load"] = loaded.get("status", "skipped")

        analysed = step_analyze(loaded.get("engine"), transformed)
        stages["analyze"] = analysed.get("status", "unknown")

        summary_path = write_pipeline_summary(stages)

        banner("PIPELINE FINISHED")
        for name, value in stages.items():
            note(f"{name:<10} {value}")
        note(f"summary written to {summary_path}")

        return 0 if all(v in ("success", "partial", "skipped") for v in stages.values()) else 1

    except KeyboardInterrupt:
        print("\nInterrupted by user.")
        return 130
    except Exception as exc:  # noqa: BLE001 - last-resort reporting
        print(f"\nUnexpected error: {type(exc).__name__}: {exc}")
        traceback.print_exc()
        return 1


if __name__ == "__main__":
    sys.exit(main())
