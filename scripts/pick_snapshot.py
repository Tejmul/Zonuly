#!/usr/bin/env python3
"""Which snapshot the deploy ships (2026-12-08): the committed demo.db.gz, or the daily one his machine uploads to the
GitHub release `public-data` (jobhunter/snapshot_publish.py).

The release copy replaces demo.db.gz in this checkout only when
  * its stamp is newer than the committed one's, and
  * its schema signature is the one the code in this checkout declares (snapshot.schema_signature) —
so a PR that changes the schema keeps its own rebuilt snapshot, and a copy cut from another branch is never shipped.
Anything unreadable (no release yet, a network error) leaves the committed file alone.

    python scripts/pick_snapshot.py             # in CI, before the smoke test and the build
"""

from __future__ import annotations

import gzip
import json
import shutil
import sqlite3
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from jobhunter import CONFIG  # noqa: E402

# 2026-12-12 (deploy/oracle/PLAN.md §10): the same release the publishers upload to (today10.publish), now the
# data-only repo Tejmul/zonuly-data, not a constant of its own.
_P = ((CONFIG.get("today10") or {}).get("publish") or {})
REPO = str(_P.get("repo", "Tejmul/Zonuly"))
TAG = str(_P.get("release", "public-data"))
URL = f"https://github.com/{REPO}/releases/download/{TAG}/demo.db.gz"
META_KEY = "snapshot:meta"


def stamp_of(gz: Path) -> dict | None:
    """The stamp make_demo_db.py wrote into the snapshot, or None."""
    with tempfile.TemporaryDirectory() as d:
        db = Path(d) / "s.db"
        try:
            with gzip.open(gz, "rb") as src, open(db, "wb") as dst:
                shutil.copyfileobj(src, dst)
            con = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
            try:
                row = con.execute("select value from setting where key = ?", (META_KEY,)).fetchone()
            finally:
                con.close()
        except (OSError, sqlite3.Error, EOFError):
            return None
    try:
        return json.loads(row[0]) if row else None
    except (TypeError, ValueError):
        return None


def choose(committed: dict | None, release: dict | None, schema_now: str) -> tuple[str, str]:
    """("release" | "committed", why) — pure."""
    if not release:
        return "committed", "no readable release snapshot"
    if release.get("schema") != schema_now:
        return "committed", f"release schema {release.get('schema')} is not this code's {schema_now}"
    if committed and str(release.get("built_at", "")) <= str(committed.get("built_at", "")):
        return "committed", "the committed snapshot is as new or newer"
    return "release", f"release cut {release.get('built_at')} from {release.get('git_sha')}"


def main() -> int:
    from jobhunter import snapshot

    here = ROOT / "demo.db.gz"
    with tempfile.TemporaryDirectory() as d:
        got = Path(d) / "release.db.gz"
        try:
            with urllib.request.urlopen(f"{URL}?v={int(time.time())}", timeout=120) as r, open(got, "wb") as f:
                shutil.copyfileobj(r, f)
            release = stamp_of(got)
        except OSError as e:
            release = None
            print(f"release snapshot not read: {e}")
        which, why = choose(stamp_of(here), release, snapshot.schema_signature())
        if which == "release":
            shutil.copyfile(got, here)
        print(f"shipping the {which} snapshot: {why}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
