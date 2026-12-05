"""The nightly backup (2026-12-06, master brief P0.2): an online copy of jobhunter.db, compressed,
with a fixed retention — and a WAL checkpoint so the -wal file never grows without limit.

    data/backups/jobhunter-daily-<YYYYMMDD-HHMM>.db.zst

The copy uses SQLite's online backup API (consistent while other jobs write), then zstd (gzip when
the zstd binary is missing), verified before the plain copy is removed. Retention applies ONLY to
the files this job makes (`jobhunter-daily-*`): config `backup.keep_newest` (default 1 — Tejmul,
2026-12-06) plus, if `backup.keep_weeks` is set, the newest of each ISO week for that many weeks. Hand-made backups (`jobhunter-before-*` and the rest) are never touched here.

Refuses (a skipped run) when free disk space is under twice the database's size.
"""

from __future__ import annotations

import fcntl
import gzip
import logging
import re
import shutil
import sqlite3
import subprocess
from datetime import datetime, timedelta
from pathlib import Path

from jobhunter import CONFIG, ROOT, runs

log = logging.getLogger(__name__)

DIR = ROOT / "data" / "backups"
PREFIX = "jobhunter-daily-"
_B = CONFIG.get("backup") or {}
#: 2026-12-06, Tejmul: "we need 1 backup for database" — one file, the newest (the brief's 3 + weekly is
#: still available through config: backup.keep_newest / backup.keep_weeks)
KEEP_NEWEST = int(_B.get("keep_newest", 1))
KEEP_WEEKS = int(_B.get("keep_weeks", 0))
LOCK = ROOT / "data" / "backup.lock"
_NAME = re.compile(rf"^{PREFIX}(\d{{8}}-\d{{4}})\.db\.(zst|gz)$")


def _compress(src: Path) -> Path:
    """src → src.zst (or .gz), verified; the plain copy is removed only after the check passes."""
    zstd = shutil.which("zstd")
    if zstd:
        dst = src.with_name(src.name + ".zst")
        subprocess.run([zstd, "-q", "-T0", "-6", "--long=27", str(src), "-o", str(dst)], check=True)
        subprocess.run([zstd, "-q", "-t", "--long=27", str(dst)], check=True)
    else:
        dst = src.with_name(src.name + ".gz")
        with open(src, "rb") as fi, gzip.open(dst, "wb", compresslevel=6) as fo:
            shutil.copyfileobj(fi, fo, 1 << 20)
        with gzip.open(dst, "rb") as fi:
            while fi.read(1 << 20):
                pass
    src.unlink()
    return dst


def to_keep(names: list[str], now: datetime | None = None, *, newest: int | None = None,
            weeks: int | None = None) -> set[str]:
    """Which of this job's backup files the retention keeps: the newest `newest`, plus the newest of each
    ISO week inside the last `weeks` weeks. Pure (names only), so the test can pin it."""
    now = now or datetime.now()
    newest = KEEP_NEWEST if newest is None else newest
    weeks_back = KEEP_WEEKS if weeks is None else weeks
    dated = sorted(((datetime.strptime(m.group(1), "%Y%m%d-%H%M"), n) for n in names if (m := _NAME.match(n))),
                   reverse=True)
    keep = {n for _, n in dated[:max(1, newest)]}
    seen: set = set()
    for at, n in dated:
        if not weeks_back or now - at > timedelta(weeks=weeks_back):
            continue
        wk = at.isocalendar()[:2]
        if wk not in seen:
            seen.add(wk)
            keep.add(n)
    return keep


def rotate(directory: Path = DIR, now: datetime | None = None) -> list[str]:
    """Remove this job's own backups the retention does not keep; returns the names removed."""
    names = [p.name for p in directory.glob(f"{PREFIX}*")]
    keep = to_keep(names, now)
    gone = []
    for n in names:
        if _NAME.match(n) and n not in keep:
            (directory / n).unlink()
            gone.append(n)
    return gone


def run() -> dict:
    """One backup: checkpoint, online copy, compress, verify, rotate. A scrape_run row (`backup`)."""
    from jobhunter.db import DB_PATH, checkpoint

    DIR.mkdir(parents=True, exist_ok=True)
    LOCK.parent.mkdir(exist_ok=True)
    with open(LOCK, "a") as fh, runs.track_run("backup", kind="backup") as rec:
        try:
            fcntl.flock(fh, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            rec.skip("another backup is running")
            return {"skipped": "another backup is running"}
        size = DB_PATH.stat().st_size
        free = shutil.disk_usage(DIR).free
        if free < 2 * size:
            rec.skip(f"only {free / 1e9:.1f} GB free for a {size / 1e9:.1f} GB database")
            return {"skipped": rec.skipped}
        before = checkpoint()
        out = DIR / f"{PREFIX}{datetime.now():%Y%m%d-%H%M}.db"
        src = sqlite3.connect(f"file:{DB_PATH}?mode=ro", uri=True, timeout=30)
        dst = sqlite3.connect(out)
        try:
            src.backup(dst, pages=4096, sleep=0.05)     # small steps: writers get their turn
        finally:
            dst.close()
            src.close()
        packed = _compress(out)
        removed = rotate()
        res = {"file": str(packed), "db_mb": round(size / 1e6), "backup_mb": round(packed.stat().st_size / 1e6),
               "removed": removed, "checkpoint": before, "free_gb": round(shutil.disk_usage(DIR).free / 1e9, 1)}
        rec.add(new=1)
        rec.note(**res)
        log.info("backup: %s", res)
        return res


__all__ = ["rotate", "run", "to_keep"]
