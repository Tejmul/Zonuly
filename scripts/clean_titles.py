"""P4 backfill (2026-12-06): run the title cleaner and the new fresher / software rules over every stored role.

    python scripts/clean_titles.py            # dry run: what would change, by defect, with examples
    python scripts/clean_titles.py --apply    # write it (take a backup first: run.py backup)

Nothing is deleted. A title is rewritten; a role that is cut short, a placeholder, or no longer a
software title is flagged in job.title_issue (truncated | placeholder | not_software) and is never
offered as a CSV role or in Today's 10; its fresher verdict is recomputed under the new rules.
"""

from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlmodel import col, select  # noqa: E402

from jobhunter import fresher, runs  # noqa: E402
from jobhunter import normalize as norm  # noqa: E402
from jobhunter.db import Job, get_session, init_db  # noqa: E402

BATCH = 500


def plan_row(job: Job) -> dict:
    """What the rules say about one stored role: the new title, the issue flag, the fresher verdict."""
    c = norm.clean_title(job.title, job.company_name)
    issue = "truncated" if c.truncated else "placeholder" if c.placeholder else (
        "not_software" if not norm.title_relevant(c.title) else None)
    v = fresher.classify(c.title, (job.description or "") + (f"\nExperience: {c.exp_hint}" if c.exp_hint else ""))
    return {"title": c.title, "fixes": c.fixes, "ago_days": c.ago_days, "issue": issue, "fresher": v.status,
            "fresher_why": v.why}


def run(apply: bool) -> dict:
    init_db()
    out: dict = {"rows": 0, "title_changed": 0, "by_fix": Counter(), "by_issue": Counter(),
                 "fresher_changed": Counter(), "examples": {}}
    with get_session() as s:
        ids = list(s.exec(select(Job.id).order_by(col(Job.id))).all())
    for i in range(0, len(ids), BATCH):
        with get_session() as s:
            for job in s.exec(select(Job).where(col(Job.id).in_(ids[i:i + BATCH]))).all():
                out["rows"] += 1
                p = plan_row(job)
                changed = False
                if p["title"] != job.title:
                    out["title_changed"] += 1
                    for f in p["fixes"]:
                        out["by_fix"][f] += 1
                        out["examples"].setdefault(f, [])
                        if len(out["examples"][f]) < 6:
                            out["examples"][f].append([job.title, p["title"]])
                    if apply:
                        job.title = p["title"]       # the db hook re-runs the fresher verdict on a title change
                    changed = True
                if p["issue"]:
                    out["by_issue"][p["issue"]] += 1
                    out["examples"].setdefault(f"issue:{p['issue']}", [])
                    if len(out["examples"][f"issue:{p['issue']}"]) < 6:
                        out["examples"][f"issue:{p['issue']}"].append([job.title, job.company_name])
                if p["issue"] != job.title_issue:
                    if apply:
                        job.title_issue = p["issue"]
                    changed = True
                if p["fresher"] == fresher.UNKNOWN and job.fresher and not job.description:
                    p["fresher"] = job.fresher       # no text left to read: the verdict made from it stands
                if p["fresher"] != job.fresher:
                    key = f"{job.fresher}->{p['fresher']}"
                    out["fresher_changed"][key] += 1
                    ex = out["examples"].setdefault(f"fresher:{key}", [])
                    if len(ex) < 8:
                        ex.append([job.title, p["fresher_why"]])
                    if apply:
                        job.fresher, job.fresher_why = p["fresher"], p["fresher_why"][:400]
                    changed = True
                if job.posted_at is None and p["ago_days"] is not None:
                    out["by_fix"]["posted_at from title"] += 1
                if apply and changed:
                    s.add(job)
            if apply:
                s.commit()
    for k in ("by_fix", "by_issue", "fresher_changed"):
        out[k] = dict(out[k])
    return out


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--apply", action="store_true", help="write the changes (default: dry run)")
    args = ap.parse_args()
    with runs.track_run("backfill.clean_titles", kind="enrich") as rec:
        out = run(args.apply)
        rec.add(fetched=out["rows"], updated=out["title_changed"] if args.apply else 0)
        rec.note(apply=args.apply, by_fix=out["by_fix"], by_issue=out["by_issue"], fresher=out["fresher_changed"])
    out["mode"] = "applied" if args.apply else "dry run"
    print(json.dumps(out, indent=1, ensure_ascii=False))


if __name__ == "__main__":
    main()
