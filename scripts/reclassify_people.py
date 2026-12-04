"""Re-run the people role rules (jobhunter/contacts/roles.py) over every contact (2026-12-05, issue 2).

    python scripts/reclassify_people.py            # dry run: counts per bucket before/after, samples
    python scripts/reclassify_people.py --apply    # write role_class, seniority, referral_rank, evidence

Rules only, no model call, and only where the person's TITLE decides: anyone else keeps the label
they have (an earlier model answer is not wiped). No row is deleted.
"""

from __future__ import annotations

import argparse
import random
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sqlmodel import select  # noqa: E402

from jobhunter.contacts import roles  # noqa: E402
from jobhunter.db import Contact, get_session, init_db, utcnow  # noqa: E402


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--apply", action="store_true")
    ap.add_argument("--samples", type=int, default=15)
    a = ap.parse_args()
    init_db()
    before, after, moves = Counter(), Counter(), Counter()
    changed: list[tuple[str, str, str]] = []
    with get_session() as s:
        for c in s.exec(select(Contact)).all():
            old = c.role_class or "(none)"
            before[old] += 1
            # only the TITLE decides here (issue 2 is about titles); a change the research notes
            # would cause (a job URL saying "frontend-engineer") is not this fix's to make
            v = roles._title_verdict(c.role.strip()) if (c.role or "").strip() else None
            if v is None:
                v = roles.classify(c.role, name=c.name, email=c.email, bio=c.research_notes)
                new = c.role_class if c.role_class is not None else v.role_class
            else:
                new = v.role_class
            after[new] += 1
            if new != old:
                moves[(old, new)] += 1
                changed.append((old, new, (c.role or c.research_notes or "")[:70]))
            if a.apply and new == v.role_class:
                c.role_class, c.seniority, c.referral_rank = v.role_class, v.seniority, v.referral_rank
                c.role_evidence = v.evidence
                c.is_recruiter = v.role_class in ("recruiter", "tech_recruiter")
                c.classified_at = utcnow()
                s.add(c)
        if a.apply:
            s.commit()
    print(f"{'bucket':18} {'before':>7} {'after':>7}")
    for k in sorted(set(before) | set(after), key=lambda k: -after[k]):
        print(f"{k:18} {before[k]:>7} {after[k]:>7}")
    print("\nmoves:")
    for (o, n), k in sorted(moves.items(), key=lambda x: -x[1]):
        print(f"  {o:16} -> {n:16} {k:>6}")
    random.seed(2)
    print("\nsamples:")
    for o, n, t in random.sample(changed, min(a.samples, len(changed))):
        print(f"  {o:15} -> {n:15} {t}")
    print("\napplied" if a.apply else "\ndry run — nothing written. Add --apply.")


if __name__ == "__main__":
    main()
