"""
scripts/sync_fno_candles.py — nightly job for the Market Breadth page.

1. Refreshes which stocks are F&O (from Angel's instrument master).
2. Stores each F&O stock's finished daily candle (~200 stocks, ~2-3 minutes).

Prerequisites: sync_instruments.py and sync_angel_mapping.py have been run.

RUN MANUALLY:
    cd backend
    python -m scripts.sync_fno_candles
    python -m scripts.sync_fno_candles --limit 10      # quick test

CRON — after market close (16:30 IST = 11:00 UTC), Mon-Fri:
    0 11 * * 1-5 cd /path/to/backend && venv/bin/python -m scripts.sync_fno_candles >> /var/log/screener_fno_candles.log 2>&1

RE-RUNNING: safe any time. Stocks that already have the latest trading day's
candle are skipped, so after a partial failure a re-run fetches only the
stocks that failed. Use --force to re-fetch everything.

NOTE: run it after 15:45 IST so the same day's candle is included; if it
runs earlier, that day's candle is skipped and picked up by the next run
(the job re-fetches the last 7 days every time, so nothing is lost).
"""

import argparse
import sys
from datetime import datetime

from app.database import SessionLocal
from app.fno_service import refresh_fno_list, sync_fno_candles


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--limit", type=int, default=None)
    parser.add_argument("--force", action="store_true",
                        help="Fetch every stock again, even if already up to date.")
    args = parser.parse_args()

    db = SessionLocal()
    try:
        print(f"[{datetime.now():%Y-%m-%d %H:%M:%S}] Refreshing F&O stock list...")
        fno = refresh_fno_list(db)
        print(f"  F&O underlyings: {fno['fno_underlyings']}, matched to our stocks: {fno['matched']}")
        if fno["unmatched"]:
            print(f"  Unmatched (not tracked): {', '.join(fno['unmatched'])}")

        print(f"[{datetime.now():%Y-%m-%d %H:%M:%S}] Syncing daily candles...")
        s = sync_fno_candles(db, limit=args.limit, force=args.force)
        print(f"[{datetime.now():%Y-%m-%d %H:%M:%S}] Done. Fetched: {s['total']}, already up to date: {s['skipped']}, failed: {s['failed_count']}")
        for f in s["failed"]:
            print(f"  - {f['symbol']}: {f['error']}")
        if s["failed_count"] > max(1, s["total"] * 0.05):
            print("WARNING: failure rate > 5%.", file=sys.stderr)
    except Exception as e:
        print(f"Job FAILED: {e}", file=sys.stderr)
        sys.exit(1)
    finally:
        db.close()


if __name__ == "__main__":
    main()
