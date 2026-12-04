"""Fill empty structured funding fields from the funding text already stored (review issue 6, 2026-12-05).

latch.bio's header said "RAISED —" while its own funding text read "Total Funding: USD 163,200,000 -
Series b (2026-04-01): USD 130.". The text was saved; the fields the header reads were not.

Only EMPTY fields are filled: a stored figure is never overwritten. Every amount passes
guardrails.funding_amount (no debt, no grant, no revenue), and a round figure cut at the decimal
("USD 130.") stays empty rather than guessed. Dry run by default.

    .venv/bin/python scripts/backfill_funding.py            # counts + samples
    .venv/bin/python scripts/backfill_funding.py --apply    # write
"""

from __future__ import annotations

import argparse
import sqlite3
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from jobhunter import guardrails  # noqa: E402

FIELDS = {"amount_usd_m": "funding_amount_usd_m", "total_usd_m": "funding_total_usd_m",
          "announced": "funding_announced", "stage": "funding_stage"}


def plan(con: sqlite3.Connection) -> list[tuple[int, str, dict]]:
    rows = con.execute(
        "SELECT id, name, funding_evidence, funding_amount_usd_m, funding_total_usd_m, funding_announced, funding_stage "
        "FROM company WHERE funding_evidence IS NOT NULL AND funding_evidence != ''").fetchall()
    out = []
    for cid, name, ev, amt, total, ann, stage in rows:
        have = {"amount_usd_m": amt, "total_usd_m": total, "announced": ann, "stage": stage}
        parsed = guardrails.parse_funding_text(ev)
        fill = {k: v for k, v in parsed.items() if v is not None and have[k] in (None, "")}
        if fill:
            out.append((cid, name, fill))
    return out


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--apply", action="store_true")
    ap.add_argument("--db", default=str(ROOT / "jobhunter.db"))
    args = ap.parse_args()
    con = sqlite3.connect(args.db)
    todo = plan(con)
    per = {k: sum(1 for _, _, f in todo if k in f) for k in FIELDS}
    print(f"companies to fill: {len(todo)}")
    for k, n in per.items():
        print(f"  {FIELDS[k]:<22} {n}")
    for cid, name, fill in todo[:12]:
        print(f"  #{cid} {name}: {fill}")
    if not args.apply:
        print("dry run — pass --apply to write")
        return
    with con:
        for cid, _, fill in todo:
            sets = ", ".join(f"{FIELDS[k]} = ?" for k in fill)
            con.execute(f"UPDATE company SET {sets} WHERE id = ?", [*fill.values(), cid])
    print(f"written: {len(todo)} companies")


if __name__ == "__main__":
    main()
