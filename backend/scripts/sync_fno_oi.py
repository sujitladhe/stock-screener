"""
scripts/sync_fno_oi.py — end-of-day OI snapshot for the Market Breadth page.

RUN MANUALLY:
    cd backend
    venv/bin/python -m scripts.sync_fno_oi
    venv/bin/python -m scripts.sync_fno_oi --force     # fetch and overwrite again

CRON — 15:45 IST (= 10:15 UTC), Mon-Fri:
    15 10 * * 1-5 cd /home/ubuntu/Screener_project/backend && venv/bin/python -m scripts.sync_fno_oi >> /var/log/screener_fno_oi.log 2>&1

Takes about 2-3 minutes. The web app does not need to be running.
Safe to re-run: rows for the same day are updated, never duplicated.
"""

import argparse
import sys
from datetime import datetime

from app.database import SessionLocal
from app.oi_breadth_service import collect_snapshot


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--limit", type=int, default=None, help="Only the first N stocks (testing).")
    parser.add_argument("--force", action="store_true", help="Overwrite already saved data.")
    args = parser.parse_args()

    db = SessionLocal()
    try:
        print(f"[{datetime.now():%Y-%m-%d %H:%M:%S}] Collecting F&O OI snapshot...")
        s = collect_snapshot(db, limit=args.limit, force=args.force)
        if s["note"]:
            print(f"  {s['note']}")
        print(f"[{datetime.now():%Y-%m-%d %H:%M:%S}] Done. Day: {s['trade_date']}, "
              f"saved: {s['saved']}, skipped: {len(s['skipped'])}")
        if s["skipped"]:
            print(f"  Skipped (no complete data): {', '.join(s['skipped'])}")
    except Exception as e:
        print(f"Job FAILED: {e}", file=sys.stderr)
        sys.exit(1)
    finally:
        db.close()


if __name__ == "__main__":
    main()
