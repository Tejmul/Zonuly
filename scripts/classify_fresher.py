"""Re-run the fresher classifier (jobhunter/fresher.py) over every stored role (2026-12-05, issue 1).

    python scripts/classify_fresher.py            # dry run: before/after counts, samples, nothing written
    python scripts/classify_fresher.py --apply    # write Job.fresher / Job.fresher_why

Before: "fresher" meant "the title is not senior" (Job.is_senior). After: fresher | not_fresher |
unknown, from what the posting says. Only the two new columns are written; no row is deleted.
"""

from __future__ import annotations

import argparse
import random
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sqlmodel import select  # noqa: E402

from jobhunter import fresher  # noqa: E402
from jobhunter.db import Job, get_session, init_db  # noqa: E402


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--apply", action="store_true")
    ap.add_argument("--samples", type=int, default=10)
    a = ap.parse_args()
    init_db()
    moved, tally, why = Counter(), Counter(), Counter()
    changed: list[tuple[int, str, str]] = []
    with get_session() as s:
        jobs = s.exec(select(Job)).all()
        for j in jobs:
            v = fresher.classify(j.title, j.description)
            before = "fresher (title not senior)" if not j.is_senior else "senior"
            moved[(before, v.status)] += 1
            tally[v.status] += 1
            why[(v.status, v.why if not v.why.startswith("asks") else "asks years")] += 1
            if not j.is_senior and v.status == fresher.NOT_FRESHER:
                changed.append((j.id, j.title, v.why))
            if a.apply:
                j.fresher = v.status
                j.fresher_why = (v.why + (f" — “{v.quote}”" if v.quote and v.quote != j.title else ""))[:400]
                s.add(j)
        if a.apply:
            s.commit()
    print(f"roles {sum(tally.values())}")
    for k, n in sorted(moved.items()):
        print(f"  {k[0]:28} -> {k[1]:12} {n:>6}")
    print("by reason:")
    for k, n in sorted(why.items(), key=lambda x: -x[1]):
        print(f"  {k[0]:12} {k[1]:58} {n:>6}")
    random.seed(1)
    print(f"\n{len(changed)} roles moved from fresher to not fresher; samples:")
    for jid, t, w in random.sample(changed, min(a.samples, len(changed))):
        print(f"  {jid:>6} {t[:55]:55} {w[:60]}")
    print("\napplied" if a.apply else "\ndry run — nothing written. Add --apply.")


if __name__ == "__main__":
    main()
