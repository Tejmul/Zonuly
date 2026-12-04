"""Quarantine stored "people" who are page headings (2026-12-05, review issue 3).

    python scripts/quarantine_headings.py            # dry run: counts, 20 quarantined + 20 kept samples
    python scripts/quarantine_headings.py --apply    # mark them; strip HTML from titles

A quarantined row is kept (contact.quarantined = 1, quarantine_reason) and never shown, counted or
mailed; nothing is deleted. The rule is guardrails.lead_name — the same one the flush hook runs on
every new or changed contact. HTML fragments are also stripped from contact.role and job.title.
"""

from __future__ import annotations

import argparse
import random
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sqlmodel import select  # noqa: E402

from jobhunter import guardrails  # noqa: E402
from jobhunter.db import Contact, Job, get_session, init_db  # noqa: E402


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--apply", action="store_true")
    a = ap.parse_args()
    init_db()
    why, only_page = Counter(), 0
    caught, kept = [], []
    roles_cleaned = titles_cleaned = 0
    with get_session() as s:
        for c in s.exec(select(Contact)).all():
            chk = guardrails.lead_name(c.name, notes=c.research_notes, name_source=c.name_source,
                                       has_profile=bool(c.github or c.linkedin or c.handle))
            if not chk:
                reason = chk.reason.split(" (")[0]
                why[reason] += 1
                if reason.startswith("read off a page") and guardrails.lead_name(c.name, name_source=c.name_source):
                    only_page += 1           # the name alone reads as a person: caught by the page only
                caught.append((c.id, c.name, (c.role or "")[:40], reason))
                if a.apply and not c.quarantined:
                    c.quarantined, c.quarantine_reason = True, f"name: {chk.reason}"[:300]
                    s.add(c)
            elif c.name:
                kept.append((c.id, c.name, (c.role or "")[:40]))
            clean = guardrails.strip_html(c.role) if c.role else None
            if c.role and clean != c.role.strip():
                roles_cleaned += 1
                if a.apply:
                    c.role = clean
                    s.add(c)
        for j in s.exec(select(Job)).all():
            clean = guardrails.strip_html(j.title) if j.title else None
            if j.title and clean and clean != j.title.strip():
                titles_cleaned += 1
                if a.apply:
                    j.title = clean
                    s.add(j)
        if a.apply:
            s.commit()
    print(f"quarantined {len(caught)} of {len(caught) + len(kept)} named rows")
    for k, n in why.most_common():
        print(f"  {k:45} {n:>5}")
    print(f"  of which the name alone reads as a person (caught by the page rule only): {only_page}")
    print(f"titles with HTML cleaned: people {roles_cleaned}, roles {titles_cleaned}")
    random.seed(11)
    print("\n20 QUARANTINED")
    for r in random.sample(caught, min(20, len(caught))):
        print(f"  {r[0]:>6} {r[1][:40]:40} {r[3][:45]:45} {r[2]}")
    print("\n20 KEPT")
    for r in random.sample(kept, min(20, len(kept))):
        print(f"  {r[0]:>6} {r[1][:40]:40} {r[2]}")
    print("\napplied" if a.apply else "\ndry run — nothing written. Add --apply.")


if __name__ == "__main__":
    main()
