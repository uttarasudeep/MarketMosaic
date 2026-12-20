r"""CLI script to populate historical daily OHLCV data for tracked NSE companies.

Usage (from repository root):
    .\.venv\Scripts\python.exe backend\scripts\populate_historical_data.py
    .\.venv\Scripts\python.exe backend\scripts\populate_historical_data.py --symbol TCS --range 1y
"""

from __future__ import annotations

import argparse
from pathlib import Path
import sys

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.database import init_db  # noqa: E402
from app.services.market_data_ingestion import (  # noqa: E402
    DEFAULT_RANGE,
    DEFAULT_REQUEST_DELAY_SECONDS,
    ingest_historical_market_data,
)


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Populate historical daily OHLCV bars from Yahoo Finance chart JSON."
    )
    parser.add_argument(
        "--symbol",
        default=None,
        help="Optional single NSE ticker symbol (e.g. TCS). Defaults to all tracked companies.",
    )
    parser.add_argument(
        "--range",
        dest="range_period",
        default=DEFAULT_RANGE,
        help="Yahoo Finance range parameter (default: 1y).",
    )
    parser.add_argument(
        "--delay",
        type=float,
        default=DEFAULT_REQUEST_DELAY_SECONDS,
        help="Polite delay in seconds between sequential requests (default: 0.75).",
    )
    args = parser.parse_args()

    init_db()
    summary = ingest_historical_market_data(
        symbol=args.symbol,
        range_period=args.range_period,
        request_delay_seconds=args.delay,
    )

    print(
        f"Source: {summary.data_source} | Type: {summary.data_type} | "
        f"Range: {summary.range_requested} | Collected: {summary.collected_at}"
    )
    print("-" * 112)
    print(
        f"{'Symbol':<12} {'Yahoo Ticker':<15} {'Status':<8} "
        f"{'Fetched':>7} {'Inserted':>8} {'Skipped':>7} {'Rejected':>8}  "
        f"{'Earliest':<10} {'Latest':<10} Error"
    )
    print("-" * 112)
    for r in summary.company_reports:
        print(
            f"{r.symbol:<12} {r.yahoo_ticker:<15} {r.status:<8} "
            f"{r.fetched_count:>7} {r.inserted_count:>8} {r.skipped_count:>7} "
            f"{r.rejected_count:>8}  {(r.earliest_date or '-'):<10} "
            f"{(r.latest_date or '-'):<10} {r.error or ''}"
        )
    print("-" * 112)
    print(
        f"Succeeded: {summary.companies_succeeded} | Failed: {summary.companies_failed} | "
        f"Fetched: {summary.total_fetched} | Inserted: {summary.total_inserted} | "
        f"Skipped: {summary.total_skipped} | Rejected: {summary.total_rejected}"
    )
    return 0 if summary.companies_failed == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
