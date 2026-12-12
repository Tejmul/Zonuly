"""New jobs go live within the hour, not the next morning (2026-12-11, his ask: "once the scrapping is done … the data is
not getting pushed in GitHubs and it's not getting live … whenever a … nearest live posted job get scrapped and it does
not get on live, then it will be a problem"; his choice "Small 'new jobs' file").

The public instance serves a snapshot cut once a day (jobhunter/snapshot_publish.py, 08:12 IST): a role scraped at
09:00 waited about 23 hours. Now, at the end of every tick (every 30 minutes) his machine writes `fresh.json.gz`:

* every job first seen since the snapshot the public instance runs, and every job closed since then, as it is now;
* every company first seen since then (new jobs need their company row);

each made public by the same rules as the snapshot (scripts/make_demo_db.py): addresses replaced by their stand-ins
(`stand_in`, identical to make_demo_db._stand_in), selection_why never, and no posting text for a role the
pipeline never offers (senior, closed, not for a fresher, not eligible). It goes up beside demo.db.gz and apply.json
as an asset of the GitHub release `public-data`, only when the rows changed.

The public instance reads it every `poll_seconds` (default 300) and, when it was published after its own snapshot
was cut, writes the rows into its copy of the database (insert or update by id) and empties its response cache:
every page — Jobs, Roles, Companies, Today — then shows them with no change of its own (api._follow_fresh). The next daily snapshot
contains them anyway, and a file older than that snapshot is never applied (it would reopen a role the snapshot
closed).

Layering: pipeline level (db, apply_publish's push); the tick and the api call it; the api empties its cache.
"""

from __future__ import annotations

import gzip
import hashlib
import json
import logging
import re
import shutil
import sqlite3
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import httpx

from jobhunter import CONFIG, ROOT

log = logging.getLogger(__name__)

_F = (CONFIG.get("fresh_publish") or {})
ENABLED = bool(_F.get("enabled", True))
ASSET = str(_F.get("asset", "fresh.json.gz"))
POLL_S = int(_F.get("poll_seconds", 300))
MAX_JOBS = int(_F.get("max_jobs", 4000))
MAX_COMPANIES = int(_F.get("max_companies", 3000))
#: when no snapshot has been published from this machine yet: this far back
FALLBACK_HOURS = int(_F.get("fallback_hours", 48))
#: the public /tmp is small (it shares the instance's memory): apply only with this much room left after the rows
MIN_FREE_MB = int(_F.get("min_free_mb", 10))
PATH = ROOT / "data" / "public" / ASSET
#: the public instance, whose /api/health names the snapshot it serves (today10.publish.public_api)
PUBLIC_API = str(((CONFIG.get("today10") or {}).get("publish") or {}).get("public_api") or "").rstrip("/")
VERSION = 1
#: settings: when the snapshot now on GitHub was cut (written by snapshot_publish); the last file pushed (its hash)
SINCE_KEY = "fresh:snapshot_built_at"
PUSHED_KEY = "fresh:pushed_hash"
#: the published_at of the last file pushed: everything changed up to then is on its way to the public instance
#: (jobhunter/indexnow.py tells search engines about it once it has had time to arrive)
PUSHED_AT_KEY = "fresh:pushed_at"
#: on the public instance: the published_at of the last file applied
APPLIED_KEY = "fresh:applied_at"

# ------------------------------------------------------------------ the snapshot's public rules

_ADDRESS = re.compile(r"([A-Za-z0-9._%+\-]+)@([A-Za-z0-9.\-]+\.[A-Za-z]{2,})")


def stand_in(m: re.Match) -> str:
    """An address → its public stand-in: first letter + 7 hex of its hash, on the same domain. The same function as
    scripts/make_demo_db._stand_in (tests/test_fresh_publish.py holds them equal)."""
    local, domain = m.group(1), m.group(2)
    return f"{local[:1].lower()}{hashlib.sha1(m.group(0).lower().encode()).hexdigest()[:7]}@{domain.lower()}"


def mask(value):
    """Every address in a text value replaced by its stand-in; anything else unchanged."""
    return _ADDRESS.sub(stand_in, value) if isinstance(value, str) else value


def public_job(row: dict) -> dict:
    """A job row as the snapshot carries it (make_demo_db.slim): selection_why never; no posting text for a role the
    pipeline never offers; every address masked."""
    out = {k: mask(v) for k, v in row.items()}
    out["selection_why"] = None
    if (out.get("is_senior") or out.get("closed_at") or out.get("fresher") == "not_fresher"
            or out.get("eligibility_level") == "not_eligible"):
        out["description"] = None
    return out


def public_company(row: dict) -> dict:
    """A company row as the snapshot carries it: every address masked, no retry_state."""
    out = {k: mask(v) for k, v in row.items()}
    if "retry_state" in out:
        out["retry_state"] = None
    return out


# ------------------------------------------------------------------ writing (his machine)

def _utc(s) -> datetime | None:
    try:
        d = datetime.fromisoformat(str(s).replace("Z", "+00:00"))
    except (TypeError, ValueError):
        return None
    return d.astimezone(timezone.utc) if d.tzinfo else d.replace(tzinfo=timezone.utc)


def served_snapshot_at() -> datetime | None:
    """built_at of the snapshot the public instance is serving, from its /api/health; None when unreadable.

    2026-12-12 (deploy/oracle/PLAN.md §10): the deploy now runs on its own daily cron, so the publisher no longer
    knows when — or whether — a snapshot it uploaded went live. The live instance does."""
    if not PUBLIC_API:
        return None
    try:
        r = httpx.get(f"{PUBLIC_API}/api/health", timeout=20, headers={"User-Agent": "zonuly-publisher"})
        if r.status_code != 200:
            return None
        return _utc(((r.json() or {}).get("snapshot") or {}).get("built_at"))
    except (httpx.HTTPError, ValueError, AttributeError):
        return None


def since() -> datetime:
    """When the snapshot the public instance serves was cut, less an hour: what this file adds to. Read from the
    live instance first, then the stamp stored at the last upload that started a deploy; fallback FALLBACK_HOURS ago."""
    from jobhunter.db import get_session, get_setting

    at = served_snapshot_at()
    if at is None:
        with get_session() as s:
            at = _utc(get_setting(s, SINCE_KEY))
    # the stamp is written a minute or two after the copy is taken: an hour's overlap is re-sent, never lost
    return at - timedelta(hours=1) if at else datetime.now(timezone.utc) - timedelta(hours=FALLBACK_HOURS)


def mark_snapshot(stamp: str | None) -> None:
    """snapshot_publish, after a snapshot is uploaded: its built_at ("2026-12-10T22:39:47+00:00  commit …")."""
    from jobhunter.db import get_session, set_setting

    at = _utc((stamp or "").split()[0] if stamp else None)
    if at is None:
        return
    with get_session() as s:
        set_setting(s, SINCE_KEY, at.isoformat(timespec="seconds"))
        s.commit()


def rows(db_path: Path, after: datetime) -> dict:
    """The jobs first seen or closed after `after` (newest first, MAX_JOBS) and the companies first seen after it,
    made public. Read through a read-only connection: the tick is writing the same file."""
    # the database keeps naive UTC, written "YYYY-MM-DD HH:MM:SS.ffffff"
    cut = after.astimezone(timezone.utc).replace(tzinfo=None).isoformat(sep=" ")
    con = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True, timeout=30)
    con.row_factory = sqlite3.Row
    try:
        jobs = [public_job(dict(r)) for r in con.execute(
            "select * from job where first_seen_at > ? or closed_at > ? "
            "order by coalesce(first_seen_at, closed_at) desc limit ?", (cut, cut, MAX_JOBS))]
        companies = [public_company(dict(r)) for r in con.execute(
            "select * from company where first_seen_at > ? order by first_seen_at desc limit ?",
            (cut, MAX_COMPANIES))]
    finally:
        con.close()
    return {"jobs": jobs, "companies": companies}


def payload(now: datetime | None = None, db_path: Path | None = None) -> dict:
    from jobhunter.db import DB_PATH

    after = since()
    data = rows(db_path or DB_PATH, after)
    return {"version": VERSION, "published_at": (now or datetime.now(timezone.utc)).isoformat(timespec="seconds"),
            "since": after.isoformat(timespec="seconds"), **data}


def _hash(data: dict) -> str:
    body = json.dumps({k: data[k] for k in ("since", "jobs", "companies")}, sort_keys=True, default=str)
    return hashlib.sha256(body.encode()).hexdigest()[:16]


def publish(now: datetime | None = None) -> dict:
    """Write data/public/fresh.json.gz and push it, when its rows changed since the last push. Never raises."""
    from jobhunter import access
    from jobhunter import apply_publish as ap
    from jobhunter.db import get_session, get_setting, set_setting

    if access.PUBLIC:
        return {"pushed": False, "error": "not from the public instance"}
    if not ENABLED or not ap.ENABLED:
        return {"skipped": "fresh_publish.enabled is off"}
    try:
        data = payload(now)
        h = _hash(data)
        counts = {"jobs": len(data["jobs"]), "companies": len(data["companies"]), "since": data["since"]}
        with get_session() as s:
            if get_setting(s, PUSHED_KEY) == h:
                return {"skipped": "no change since the last push", **counts}
        PATH.parent.mkdir(parents=True, exist_ok=True)
        PATH.write_bytes(gzip.compress(json.dumps(data, ensure_ascii=False, separators=(",", ":"),
                                                  default=str).encode(), mtime=0))
        out = ap.push(PATH, url()) | counts | {"kb": round(PATH.stat().st_size / 1024)}
        if out.get("pushed"):
            with get_session() as s:
                set_setting(s, PUSHED_KEY, h)
                set_setting(s, PUSHED_AT_KEY, data["published_at"])
                s.commit()
    except Exception as e:  # noqa: BLE001 — the tick goes on; the next tick tries again
        log.exception("fresh publish failed")
        return {"pushed": False, "error": f"{type(e).__name__}: {str(e)[:200]}"}
    log.info("fresh publish: %s", out)
    return out


# ------------------------------------------------------------------ reading (the public instance)

def url() -> str:
    from jobhunter import apply_publish as ap

    return f"https://github.com/{ap.REPO}/releases/download/{ap.TAG}/{ASSET}"


def fetch() -> dict | None:
    """The published file, or None when it cannot be read or is not one."""
    try:
        r = httpx.get(url(), params={"v": int(time.time())}, follow_redirects=True, timeout=30,
                      headers={"User-Agent": "zonuly-public"})
        if r.status_code != 200:
            return None
        data = json.loads(gzip.decompress(r.content))
    except Exception as e:  # noqa: BLE001
        log.info("fresh file not read: %s", e)
        return None
    return data if valid(data) else None


def valid(data) -> bool:
    return isinstance(data, dict) and data.get("version") == VERSION and isinstance(data.get("published_at"), str) \
        and isinstance(data.get("jobs"), list) and isinstance(data.get("companies"), list)


def _upsert(con: sqlite3.Connection, table: str, items: list[dict]) -> int:
    """Insert or update by id, in the columns this copy has. A row that breaks another constraint is skipped."""
    have = [r[1] for r in con.execute(f'pragma table_info("{table}")')]
    n = 0
    for item in items:
        cols = [c for c in have if c in item]
        if "id" not in cols:
            continue
        sets = ", ".join(f'"{c}" = excluded."{c}"' for c in cols if c != "id")
        sql = (f'insert into "{table}" ({", ".join(chr(34) + c + chr(34) for c in cols)}) '
               f'values ({", ".join("?" for _ in cols)}) on conflict(id) do update set {sets}')
        try:
            con.execute(sql, [item[c] for c in cols])
            n += 1
        except sqlite3.DatabaseError as e:
            log.info("fresh %s %s skipped: %s", table, item.get("id"), e)
    return n


def apply(data: dict, db_path: Path | None = None) -> dict:
    """Write a published file's rows into this copy, when it is newer than both the snapshot and the last file
    applied. Companies first (a new job points at its company)."""
    from jobhunter import snapshot
    from jobhunter.db import DB_PATH, get_session, get_setting, set_setting

    if not valid(data):
        return {"applied": False, "why": "not a fresh file"}
    pub = _utc(data["published_at"])
    built = _utc((snapshot.read_meta() or {}).get("built_at"))
    with get_session() as s:
        last = _utc(get_setting(s, APPLIED_KEY))
    if pub is None or (built and pub <= built):
        return {"applied": False, "why": "older than the snapshot"}
    if last and pub <= last:
        return {"applied": False, "why": "already applied"}
    path = db_path or DB_PATH
    # the rows themselves plus the write-ahead log of them, and the floor left for the instance's own work
    need = len(json.dumps(data, default=str)) * 2 / 1_048_576 + MIN_FREE_MB
    free = shutil.disk_usage(path.parent).free / 1_048_576
    if free < need:
        return {"applied": False, "why": f"{free:.0f} MB free, {need:.0f} MB needed"}
    con = sqlite3.connect(path, timeout=30)
    try:
        with con:
            companies = _upsert(con, "company", data["companies"])
            jobs = _upsert(con, "job", data["jobs"])
        con.execute("pragma wal_checkpoint(TRUNCATE)")
    finally:
        con.close()
    with get_session() as s:
        set_setting(s, APPLIED_KEY, pub.isoformat(timespec="seconds"))
        s.commit()
    out = {"applied": True, "jobs": jobs, "companies": companies, "published_at": data["published_at"]}
    log.info("fresh rows applied: %s", out)
    return out


#: the last apply_latest result on this instance, for /api/health
_LAST: dict = {}


def apply_latest() -> dict:
    data = fetch()
    out = apply(data) if data is not None else {"applied": False, "why": "no file"}
    _LAST.clear()
    _LAST.update(out, checked_at=datetime.now(timezone.utc).isoformat(timespec="seconds"))
    return out


def status() -> dict:
    """For /api/health: on the public instance, the published_at of the last file applied and the last check;
    on his machine, what the next file adds to."""
    from jobhunter import access
    from jobhunter.db import get_session, get_setting

    with get_session() as s:
        if access.PUBLIC:
            from jobhunter.db import DB_PATH

            du = shutil.disk_usage(DB_PATH.parent)
            disk = {k: round(getattr(du, k) / 1_048_576, 1) for k in ("total", "used", "free")}
            disk["db_mb"] = round(DB_PATH.stat().st_size / 1_048_576, 1) if DB_PATH.exists() else None
            return {"applied_at": get_setting(s, APPLIED_KEY) or None, "last_check": dict(_LAST) or None,
                    "disk": disk}
        return {"since": get_setting(s, SINCE_KEY) or None, "pushed": get_setting(s, PUSHED_KEY) or None}


__all__ = ["publish", "mark_snapshot", "apply", "apply_latest", "status", "public_job", "stand_in", "mask"]
