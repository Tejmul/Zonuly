"""Every email the pipeline sent: date, company, person, address, and who approved it (review issue 12, 2026-12-05).

    .venv/bin/python scripts/sent_emails.py            # print the table and the totals
    .venv/bin/python scripts/sent_emails.py --csv      # also write data/reports/sent_emails_<date>.csv (gitignored)

"Approved by" reads Email.approved_by:
  human   your own Approve (the Queue, the notify bot) — recorded as "human" since 2026-12-05;
          before that the Queue left it empty, so an empty one on a mail sent before 26 Oct 2026
          (when the rules took over) is your click
  rules   the review rules (outreach/autoreview.py) or an approved pattern
  assistant  approved by the assistant on your instruction, after a line-by-line review (24 Oct)
Mail you sent yourself from your own sheet is not here — that is contact.mailed_by_tejmul_at
(`scripts/export_referrals_csv.py --sent-list`).
"""

from __future__ import annotations

import argparse
import csv
import sqlite3
import sys
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def who(approved_by: str | None) -> str:
    a = (approved_by or "").lower()
    if a == "human" or not a:
        return "human"
    if a.startswith("assistant"):
        return "assistant (on your instruction)"
    return "rules"


def rows(db: Path) -> list[dict]:
    con = sqlite3.connect(db)
    q = """select e.id, e.sent_at, co.name, c.name, e.to_email, e.status, e.kind, e.approved_by
           from email e left join company co on co.id = e.company_id left join contact c on c.id = e.contact_id
           where e.status in ('sent', 'replied') order by e.sent_at"""
    return [{"email_id": i, "sent_at": (s or "")[:16], "company": co or "", "person": p or "", "address": to,
             "status": st, "kind": k, "approved_by": who(a), "approved_by_raw": a or ""}
            for i, s, co, p, to, st, k, a in con.execute(q)]


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--csv", action="store_true")
    ap.add_argument("--db", default=str(ROOT / "jobhunter.db"))
    args = ap.parse_args()
    out = rows(Path(args.db))
    for r in out:
        print(f"{r['sent_at']}  {r['company'][:22]:<22} {r['person'][:22]:<22} {r['address']:<36} {r['kind']:<8} {r['approved_by']}")
    tally: dict[str, int] = {}
    for r in out:
        tally[r["approved_by"]] = tally.get(r["approved_by"], 0) + 1
    print(f"\n{len(out)} sent — " + " · ".join(f"{k} {v}" for k, v in sorted(tally.items())))
    if args.csv:
        path = ROOT / "data" / "reports" / f"sent_emails_{date.today().isoformat()}.csv"
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("w", newline="") as fh:
            w = csv.DictWriter(fh, fieldnames=list(out[0]) if out else ["email_id"])
            w.writeheader()
            w.writerows(out)
        print(f"written: {path}", file=sys.stderr)


if __name__ == "__main__":
    main()
