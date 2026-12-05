"""Fill company / job first_seen_* for rows written before the columns existed (2026-12-06, WP2).

Best available value, marked first_seen_backfilled = 1 so nothing mistakes it for a stamped one:

  company.first_seen_at      created_at (set once on insert, never rewritten)
  company.first_seen_source  "india.<india_source>" when India discovery found it, else the source
                             of its oldest stored posting, else "unknown"
  job.first_seen_at          scraped_at (set on insert; no writer refreshes it)
  job.first_seen_source      job.source

Only rows whose first_seen_at is still empty are touched; nothing is overwritten or deleted.
Back up the database first. Dry run by default:

    python scripts/backfill_first_seen.py            # counts only
    python scripts/backfill_first_seen.py --apply
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from sqlalchemy import text  # noqa: E402

from jobhunter.db import engine, init_db  # noqa: E402

COUNTS = {
    "companies": "SELECT count(*) FROM company",
    "companies_first_seen": "SELECT count(*) FROM company WHERE first_seen_at IS NOT NULL",
    "companies_backfilled": "SELECT count(*) FROM company WHERE first_seen_backfilled = 1",
    "jobs": "SELECT count(*) FROM job",
    "jobs_first_seen": "SELECT count(*) FROM job WHERE first_seen_at IS NOT NULL",
    "jobs_backfilled": "SELECT count(*) FROM job WHERE first_seen_backfilled = 1",
}

COMPANY_SQL = """
UPDATE company SET
  first_seen_at = created_at,
  first_seen_source = COALESCE(
      CASE WHEN india_source IS NOT NULL AND india_source != '' THEN 'india.' || india_source END,
      (SELECT j.source FROM job j WHERE j.company_id = company.id ORDER BY j.id LIMIT 1),
      'unknown'),
  first_seen_backfilled = 1
WHERE first_seen_at IS NULL
"""

JOB_SQL = """
UPDATE job SET first_seen_at = scraped_at, first_seen_source = source, first_seen_backfilled = 1
WHERE first_seen_at IS NULL
"""


def counts(conn) -> dict[str, int]:
    return {k: int(conn.execute(text(q)).scalar() or 0) for k, q in COUNTS.items()}


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--apply", action="store_true", help="write (default: show what would change)")
    args = ap.parse_args()
    init_db()     # the columns and their indexes, if this file predates them
    with engine.begin() as conn:
        before = counts(conn)
        print("before:", before)
        todo_c = before["companies"] - before["companies_first_seen"]
        todo_j = before["jobs"] - before["jobs_first_seen"]
        print(f"would backfill {todo_c} companies and {todo_j} jobs")
        if not args.apply:
            print("dry run — nothing written (use --apply)")
            return 0
        conn.execute(text(COMPANY_SQL))
        conn.execute(text(JOB_SQL))
        after = counts(conn)
    print("after: ", after)
    with engine.connect() as conn:
        rows = conn.execute(text("SELECT first_seen_source, count(*) n FROM company WHERE first_seen_backfilled = 1 "
                                 "GROUP BY 1 ORDER BY n DESC LIMIT 15")).all()
    print("companies by backfilled first source (top 15):")
    for src, n in rows:
        print(f"  {n:>6}  {src}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
