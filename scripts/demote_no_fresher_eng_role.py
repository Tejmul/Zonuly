"""Tier 1/2 needs a fresher engineering role (review issue 7, 2026-12-05).

latch.bio was #1 on /companies as "T1 ready to ask" on one role, "AI Biologist", scored 40/100 as
not an engineering title. Tier 1/2 is a pay grade; a company with no fresher engineering role
(fresher.eligible) now grades PROSPECT, with the reason written on the row. targeting.grade_company
applies the same rule on every future grade; this applies it to the stored grades now, and nothing
else — no other column is re-derived. Dry run by default.

    .venv/bin/python scripts/demote_no_fresher_eng_role.py [--apply]
"""

from __future__ import annotations

import argparse
import sys
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from sqlmodel import col, select  # noqa: E402

from jobhunter import fresher  # noqa: E402
from jobhunter.db import Company, Job, get_session, init_db  # noqa: E402


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--apply", action="store_true")
    args = ap.parse_args()
    init_db()
    with get_session() as s:
        graded = s.exec(select(Company).where(col(Company.tier).in_(["tier1", "tier2"]))).all()
        ids = [c.id for c in graded]
        jobs = defaultdict(list)
        for j in s.exec(select(Job.company_id, Job.title, Job.fresher).where(col(Job.company_id).in_(ids))).all():
            jobs[j.company_id].append(j)
        todo = [c for c in graded if not any(fresher.eligible(j) for j in jobs.get(c.id, []))]
        print(f"tier 1/2 companies: {len(graded)}; with no fresher engineering role: {len(todo)}")
        for c in todo[:15]:
            print(f"  #{c.id} {c.name} ({c.tier}) roles={len(jobs.get(c.id, []))}")
        if not args.apply:
            print("dry run — pass --apply to write")
            return
        for c in todo:
            c.tier_reason = f"pays enough ({c.tier_reason}) but no fresher engineering role is open"[:500]
            c.tier = "prospect"
            s.add(c)
        s.commit()
        print(f"demoted to prospect: {len(todo)}")


if __name__ == "__main__":
    main()
