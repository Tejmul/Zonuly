"""Fill Job.eligibility_level (P10.3, 2026-12-07) for every stored role: fresher | early_career | not_eligible.

    python scripts/level_roles.py            # dry run: counts by level, samples of early career, nothing written
    python scripts/level_roles.py --apply    # write Job.eligibility_level only

The stored fresher verdict (Job.fresher / Job.fresher_why) is kept as it is and read, so a role whose text was
read once and dropped (P0.2) keeps its years bar. Only the new column is written; no row is deleted.
"""

from __future__ import annotations

import argparse
import random
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sqlmodel import col, select  # noqa: E402

from jobhunter import fresher  # noqa: E402
from jobhunter.db import Job, get_session, init_db  # noqa: E402


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--apply", action="store_true")
    ap.add_argument("--samples", type=int, default=15)
    a = ap.parse_args()
    init_db()
    tally: Counter = Counter()
    open_tally: Counter = Counter()
    early: list[tuple[int, str, str]] = []
    with get_session() as s:
        ids = list(s.exec(select(Job.id)).all())
        for i in range(0, len(ids), 2000):
            for j in s.exec(select(Job).where(col(Job.id).in_(ids[i:i + 2000]))).all():
                lvl = fresher.level(j.title, j.description, j.fresher or fresher.UNKNOWN, j.fresher_why)
                tally[lvl] += 1
                if j.closed_at is None:
                    open_tally[lvl] += 1
                    if lvl == fresher.EARLY_CAREER:
                        early.append((j.id, j.title, j.fresher_why or ""))
                if a.apply and j.eligibility_level != lvl:
                    j.eligibility_level = lvl
                    s.add(j)
            if a.apply:
                s.commit()
    print(f"roles {sum(tally.values())} (open {sum(open_tally.values())})")
    for k in fresher.ELIGIBLE_LEVELS + (fresher.NOT_ELIGIBLE,):
        print(f"  {k:14} all {tally[k]:>7}   open {open_tally[k]:>7}")
    random.seed(7)
    print(f"\nopen early-career samples ({len(early)}):")
    for jid, t, w in random.sample(early, min(a.samples, len(early))):
        print(f"  {jid:>7} {t[:60]:60} {w[:50]}")
    print("\napplied" if a.apply else "\ndry run — nothing written. Add --apply.")


if __name__ == "__main__":
    main()
