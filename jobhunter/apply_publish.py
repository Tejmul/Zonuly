"""The Apply list on GitHub (2026-12-08, his ask: "in the apply page when ever some one press refresh change the jobs
and also push the new data to github").

After a Refresh (and after the 07:30 list) the whole apply list — every card, every status, the count per status —
is written to data/public/apply.json and uploaded as the asset `apply.json` of the GitHub release `public-data` of
the repo (config `today10.publish`). A release asset, not a commit: the file is replaced in place, so the repo does
not grow with every click, and no CI run or deploy is started.

The public instance serves a snapshot (demo.db) cut at deploy time. Its GET /api/apply and the Today page's list
read this file instead whenever it was published after the snapshot was cut (`fetch` + `newer_than_snapshot`),
so the public page shows the latest list within a minute of a Refresh, without a redeploy. The file carries
what the public page already shows: no notes, no addresses.

Pushing needs the `gh` CLI signed in (it is, on his machine) — his sign-in, never the scrapers' read-only token
from .env. Never from the public instance.

Layering: pipeline level (today10, db); api and the schedule above.
"""

from __future__ import annotations

import json
import logging
import os
import shutil
import subprocess
import time
from datetime import datetime, timezone
from pathlib import Path

import httpx
from sqlmodel import col, select

from jobhunter import CONFIG, ROOT
from jobhunter.db import Application, Company, Job, get_session, init_db, utcnow

log = logging.getLogger(__name__)

_P = ((CONFIG.get("today10") or {}).get("publish") or {})
ENABLED = bool(_P.get("enabled", True))
REPO = str(_P.get("repo", "Tejmul/Zonuly"))
TAG = str(_P.get("release", "public-data"))
ASSET = str(_P.get("asset", "apply.json"))
CACHE_S = int(_P.get("cache_seconds", 60))
PATH = ROOT / "data" / "public" / ASSET
MAX_CARDS = 2000
VERSION = 1
#: card fields that stay on this machine
PRIVATE = ("notes",)

_cache: dict = {"at": 0.0, "data": None}


def url() -> str:
    return f"https://github.com/{REPO}/releases/download/{TAG}/{ASSET}"


# ------------------------------------------------------------------ writing (his machine)

def payload(now: datetime | None = None) -> dict:
    """Every application as an Apply-page card (newest first), plus `replaced` (closed by a Refresh or a re-run,
    hidden from a day's list) and the count per status."""
    from jobhunter import today10

    init_db()
    with get_session() as s:
        rows = s.exec(select(Application).order_by(col(Application.day).desc(), col(Application.rank))
                      .limit(MAX_CARDS)).all()
        cards = []
        for a in rows:
            c = today10.card(a, s.get(Job, a.job_id), s.get(Company, a.company_id) if a.company_id else None, now)
            for k in PRIVATE:
                c.pop(k, None)
            c["replaced"] = today10._replaced(a)
            cards.append(c)
        counts = today10.counts(s)
    at = (now or utcnow()).replace(tzinfo=timezone.utc)          # naive UTC, as the database keeps it
    return {"version": VERSION, "published_at": at.isoformat(timespec="seconds"), "day": today10.ist_day(now),
            "cards": cards, "counts": counts}


def _gh() -> str | None:
    """The gh CLI — launchd's PATH is short, so the usual Homebrew places are tried too."""
    return shutil.which("gh") or next((p for p in ("/opt/homebrew/bin/gh", "/usr/local/bin/gh") if Path(p).exists()),
                                      None)


#: .env carries a read-only GitHub token for the scrapers (loaded into os.environ); gh would take it over his own
#: sign-in and be refused ("Resource not accessible by personal access token"). Publishing is his account's.
_SCRAPER_TOKENS = ("GH_TOKEN", "GITHUB_TOKEN", "GH_ENTERPRISE_TOKEN", "GITHUB_ENTERPRISE_TOKEN")


def _run(args: list[str], timeout: int = 60) -> subprocess.CompletedProcess:
    env = {k: v for k, v in os.environ.items() if k not in _SCRAPER_TOKENS}
    return subprocess.run(args, cwd=ROOT, capture_output=True, text=True, timeout=timeout, env=env)


def push(path: Path, asset_url: str | None = None) -> dict:
    """Upload `path` as an asset of the release (named as the file), replacing the last one; the release is made
    the first time. Also used for the daily snapshot (jobhunter/snapshot_publish.py)."""
    gh = _gh()
    if gh is None:
        return {"pushed": False, "error": "the gh CLI is not installed"}
    if _run([gh, "release", "view", TAG, "-R", REPO]).returncode != 0:
        made = _run([gh, "release", "create", TAG, "-R", REPO, "--prerelease", "--title", "Public data",
                     "--notes", "What the public instance reads: apply.json (the Apply list, replaced on every "
                                "Refresh) and demo.db.gz (the daily snapshot). Written by jobhunter/apply_publish.py "
                                "and jobhunter/snapshot_publish.py."])
        if made.returncode != 0:
            return {"pushed": False, "error": f"release create: {(made.stderr or made.stdout).strip()[:300]}"}
    up = _run([gh, "release", "upload", TAG, str(path), "-R", REPO, "--clobber"], timeout=900)
    if up.returncode != 0:
        return {"pushed": False, "error": f"upload: {(up.stderr or up.stdout).strip()[:300]}"}
    return {"pushed": True, "url": asset_url or url()}


def publish(now: datetime | None = None) -> dict:
    """Write data/public/apply.json and push it to GitHub. Never raises: a failed push is reported, and the list
    on this machine is unaffected."""
    from jobhunter import access

    if access.PUBLIC:
        return {"pushed": False, "error": "not from the public instance"}
    if not ENABLED:
        return {"pushed": False, "skipped": "today10.publish.enabled is off"}
    try:
        data = payload(now)
        PATH.parent.mkdir(parents=True, exist_ok=True)
        PATH.write_text(json.dumps(data, ensure_ascii=False, separators=(",", ":")))
        out = push(PATH)
    except Exception as e:  # noqa: BLE001 — the refresh itself already happened
        log.exception("apply publish failed")
        out = {"pushed": False, "error": f"{type(e).__name__}: {str(e)[:200]}"}
    else:
        out |= {"cards": len(data["cards"]), "published_at": data["published_at"]}
    log.info("apply publish: %s", out)
    return out


# ------------------------------------------------------------------ reading (the public instance)

def valid(data) -> bool:
    return isinstance(data, dict) and data.get("version") == VERSION and isinstance(data.get("cards"), list) \
        and isinstance(data.get("counts"), dict) and isinstance(data.get("published_at"), str)


def fetch(force: bool = False) -> dict | None:
    """The published list, cached CACHE_S; None when it cannot be read (the snapshot is used then)."""
    if not force and time.monotonic() - _cache["at"] < CACHE_S:
        return _cache["data"]
    data = None
    try:
        # a changing query: github.com's edge keeps the plain URL's answer (even a 404, or the redirect to the
        # asset this upload replaced) for minutes
        r = httpx.get(url(), params={"v": int(time.time())}, follow_redirects=True, timeout=5,
                      headers={"User-Agent": "zonuly-public"})
        if r.status_code == 200:
            data = r.json()
    except Exception as e:  # noqa: BLE001
        log.info("apply.json not read: %s", e)
    data = data if valid(data) else None
    if data is None and _cache["data"] is not None:
        data = _cache["data"]                   # a blip keeps the last good copy
    _cache.update(at=time.monotonic(), data=data)
    return data


def _ts(s: str | None) -> datetime | None:
    try:
        d = datetime.fromisoformat(str(s).replace("Z", "+00:00"))
    except ValueError:
        return None
    return d if d.tzinfo else d.replace(tzinfo=timezone.utc)


def newer_than_snapshot(data: dict | None, meta: dict | None) -> bool:
    """Published after the snapshot this instance serves was cut (no stamp: the file wins)."""
    if not valid(data):
        return False
    pub = _ts(data["published_at"])
    built = _ts((meta or {}).get("built_at"))
    return pub is not None and (built is None or pub > built)


def published_for_public() -> dict | None:
    """On the public instance: the published list when it is newer than the snapshot, else None."""
    from jobhunter import access, snapshot

    if not access.PUBLIC:
        return None
    data = fetch()
    return data if newer_than_snapshot(data, snapshot.read_meta()) else None


def listing_from(data: dict, *, day: str | None = None, statuses: tuple[str, ...] | None = None,
                 limit: int = 50) -> list[dict]:
    """today10.listing over the published cards: a day (without the replaced rows), a status filter, or every
    live suggestion; newest list first, then rank."""
    from jobhunter import today10

    rows = list(data.get("cards") or [])
    if day:
        rows = [c for c in rows if c.get("day") == day]
    if statuses:
        rows = [c for c in rows if c.get("status") in statuses]
    elif not day:
        rows = [c for c in rows if c.get("status") in today10.LIVE]
    if day and not statuses:
        rows = [c for c in rows if not c.get("replaced")]
    rows.sort(key=lambda c: (c.get("rank") is None, c.get("rank") or 0))
    rows.sort(key=lambda c: c.get("day") or "", reverse=True)
    return [{k: v for k, v in c.items() if k != "replaced"} for c in rows[:limit]]


__all__ = ["fetch", "listing_from", "newer_than_snapshot", "payload", "publish", "published_for_public", "push",
           "url"]
