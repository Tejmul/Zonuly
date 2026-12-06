"""Open ATS slug datasets → candidate boards, ONLY when the dataset's licence allows it (master brief P2.2).

    python scripts/import_slug_datasets.py              # check every dataset's licence, import the allowed ones
    python scripts/import_slug_datasets.py --check      # licences only

A repository with no licence is all rights reserved: it is reported and skipped, never imported. Every
imported slug enters ats_board as a candidate (index_discover.verify reads it live and names it from the
board's own metadata before the poll ever sees it — about half of such lists are dead). The source and
licence are recorded in discovered_via ("dataset:<repo>:<licence>").

Checked 2026-12-06: lybrian/company-dataset, pa-nuzz/company-dataset, datakit457/ats-company-slugs — none
carries a licence, so none is imported.
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from jobhunter import index_discover, runs  # noqa: E402

DATASETS = ["lybrian/company-dataset", "pa-nuzz/company-dataset", "datakit457/ats-company-slugs"]
#: licences that allow reuse of the data with attribution
ALLOWED = {"MIT", "Apache-2.0", "BSD-2-Clause", "BSD-3-Clause", "CC0-1.0", "CC-BY-4.0", "Unlicense", "ODbL-1.0",
           "PDDL-1.0", "ISC"}


def licence(repo: str) -> str | None:
    out = subprocess.run(["gh", "api", f"repos/{repo}", "--jq", ".license.spdx_id"], capture_output=True, text=True)
    v = out.stdout.strip()
    return None if out.returncode or v in ("", "null", "NOASSERTION") else v


def _files(repo: str) -> list[str]:
    out = subprocess.run(["gh", "api", f"repos/{repo}/git/trees/HEAD?recursive=1", "--jq",
                          '.tree[] | select(.type=="blob") | .path'], capture_output=True, text=True)
    return [p for p in out.stdout.split() if p.endswith((".csv", ".json", ".txt"))]


def _raw(repo: str, path: str) -> str:
    out = subprocess.run(["gh", "api", f"repos/{repo}/contents/{path}", "-H", "Accept: application/vnd.github.raw"],
                         capture_output=True, text=True)
    return out.stdout


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--check", action="store_true")
    a = ap.parse_args()
    report = {}
    found = index_discover.Found()
    for repo in DATASETS:
        lic = licence(repo)
        if lic not in ALLOWED:
            report[repo] = {"licence": lic, "imported": 0, "why": "no licence: all rights reserved" if not lic
                            else f"licence {lic} not in the allowed list"}
            continue
        if a.check:
            report[repo] = {"licence": lic, "imported": "allowed (not run: --check)"}
            continue
        before = len(found.boards)
        for path in _files(repo):
            for url in re.findall(r"https?://[^\s\"',]+", _raw(repo, path)):
                hit = index_discover.slug_from_url(url)
                if hit:
                    found.board(hit[0], hit[1], f"dataset:{repo}:{lic}")
        report[repo] = {"licence": lic, "slugs": len(found.boards) - before}
    if found.boards and not a.check:
        with runs.track_run("index.datasets", kind="discover") as rec:
            added = index_discover.store_candidates(found)
            rec.add(new=sum(added.values()))
        report["candidates_added"] = added
    print(json.dumps(report, indent=1))


if __name__ == "__main__":
    main()
