"""Read what his n8n flow did with a ZoNuLy CSV (2026-12-06, master brief P5).

    python scripts/import_send_results.py <results.csv> [--dry-run]

Any column layout: the Email column and a Status / Result / State / Bounced column.
sent → the person is mailed forever (contact.mailed_by_tejmul_at); bounced → the address comes off the
contact and onto the email_removed blocklist; an applied-CSV row that went out → its Application becomes
referral_requested. The sheet is filed in data/merge_sent/ (that folder means SENT). The Today page
shows the bounce rate, verified apart from found (metrics.bounce_rate_by_status).
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from jobhunter import csvout, runs  # noqa: E402
from jobhunter.db import init_db  # noqa: E402


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("path", type=Path)
    ap.add_argument("--dry-run", action="store_true", help="count and match, write nothing")
    a = ap.parse_args()
    if not a.path.exists():
        sys.exit(f"no such file: {a.path}")
    init_db()
    with runs.track_run("csv.import_results", kind="export") as rec:
        out = csvout.import_results(a.path, dry_run=a.dry_run)
        rec.absorb(out)
    print(json.dumps(out, indent=1, default=str))


if __name__ == "__main__":
    main()
