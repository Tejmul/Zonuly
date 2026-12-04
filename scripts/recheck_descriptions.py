"""Re-check every stored company description (2026-12-05, review issue 4).

    python scripts/recheck_descriptions.py            # dry run: counts by reason, samples
    python scripts/recheck_descriptions.py --apply    # mark failing ones missing

A failing description is not deleted: its text and the reason go to `extraction_reject`
(field "description", channel "recheck-2026-12-05") and `company.description` is cleared, so the
page shows it as missing rather than wrong. The rule is guardrails.description — the same one every
writer passes through (set_description). No model call is made (brief rule 4).
"""

from __future__ import annotations

import argparse
import random
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sqlmodel import select  # noqa: E402

from jobhunter import admission, guardrails  # noqa: E402
from jobhunter.db import Company, ExtractionReject, get_session, init_db  # noqa: E402

CHANNEL = "recheck-2026-12-05"


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--apply", action="store_true")
    a = ap.parse_args()
    init_db()
    why: Counter = Counter()
    failed: list[tuple[str, str, str]] = []
    with get_session() as s:
        companies = s.exec(select(Company)).all()
        known = {admission.name_key(c.name): c.id for c in companies}
        total = 0
        for c in companies:
            if not (c.description or "").strip():
                continue
            total += 1
            chk = guardrails.description(c.description, name=c.name, domain=c.domain, strict=False,
                                         known=known, self_id=c.id)
            if chk:
                continue
            reason = chk.reason
            why[reason.split(" (")[0].split(" ('")[0]] += 1
            failed.append((c.name, reason, c.description[:100]))
            if a.apply:
                s.add(ExtractionReject(company_id=c.id, field="description", value=c.description,
                                       reason=f"marked missing: {reason}"[:300], source="on record", channel=CHANNEL))
                c.description = None
                s.add(c)
        if a.apply:
            s.commit()
            done = guardrails.refresh_complete(s)
            s.commit()
            print("completeness refreshed:", done)
    print(f"{len(failed)} of {total} descriptions fail and are marked missing")
    for k, n in why.most_common():
        print(f"  {n:>5}  {k}")
    random.seed(9)
    print("\nsamples:")
    for n, r, d in random.sample(failed, min(15, len(failed))):
        print(f"  {n[:28]:28} {r[:40]:40} {d}")
    print("\napplied" if a.apply else "\ndry run — nothing written. Add --apply.")


if __name__ == "__main__":
    main()
