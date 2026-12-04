"""Re-read one-sided salaries stored as min == max (2026-12-05, review issue 5).

    python scripts/fix_salary_bounds.py            # dry run
    python scripts/fix_salary_bounds.py --apply

"up to $150K" was stored as min 132 / max 132 and shown as an exact figure. Only rows whose own
salary text re-parses to ONE bound are changed (the other bound becomes NULL); a range or an exact
figure is left as it is. Also reports any row with min > max (swapped) — there were none.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sqlmodel import select  # noqa: E402

from jobhunter import normalize as norm  # noqa: E402
from jobhunter.db import Job, get_session, init_db  # noqa: E402


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--apply", action="store_true")
    a = ap.parse_args()
    init_db()
    changed, swapped = [], 0
    with get_session() as s:
        for j in s.exec(select(Job).where(Job.salary_min_lpa.is_not(None) | Job.salary_max_lpa.is_not(None))).all():
            if j.salary_min_lpa is not None and j.salary_max_lpa is not None and j.salary_min_lpa > j.salary_max_lpa:
                swapped += 1
            if j.salary_min_lpa != j.salary_max_lpa or not j.salary_raw:
                continue
            sal = norm.parse_salary(j.salary_raw)
            if not sal.ok() or (sal.min_lpa is not None and sal.max_lpa is not None):
                continue
            changed.append((j.id, j.salary_raw[:50], j.salary_min_lpa, sal.min_lpa, sal.max_lpa))
            if a.apply:
                j.salary_min_lpa, j.salary_max_lpa = sal.min_lpa, sal.max_lpa
                s.add(j)
        if a.apply:
            s.commit()
    print(f"{len(changed)} one-sided salaries re-read; {swapped} rows with min > max")
    for r in changed[:15]:
        print("  ", r)
    print("applied" if a.apply else "dry run — add --apply")


if __name__ == "__main__":
    main()
