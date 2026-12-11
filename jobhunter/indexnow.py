"""IndexNow: tell Bing, Yandex, Seznam, Naver and the other IndexNow engines the moment a public role page appears or
goes away (2026-12-12, his ask: "Add IndexNow support … Call it after each job refresh run with the URLs of roles that
were added or closed … Also include the affected browse pages and /jobs").

The key is INDEXNOW_KEY (.env here, and the same value in the Vercel project, which serves it as
https://zonuly.tejmul.in/<key>.txt — dashboard/app/indexnow.txt/route.ts behind a rewrite in next.config.ts).
An IndexNow key is public by design: it only proves the site and the submitter are the same owner.

`submit(urls)` POSTs them to api.indexnow.org in batches of at most 10,000 and logs each response status. It never
raises: a failure is logged and returned, and the tick goes on.

`tick()` runs every tick, just before fresh_publish. It submits the roles added or closed in the window
(last submitted, cutoff], where the cutoff is the published_at of a fresh-rows push (fresh_publish.PUSHED_AT_KEY) that
is at least SETTLE_MIN old: by then the public instance has applied it (every 5 minutes) and the dashboard's cached
pages (revalidate 30 minutes) show it, so an engine that crawls at once finds the new page — or the 404 of a closed
one. A role added: it has a public page (public_jobs.public_filter). A role closed: it would have had one while open.
Each brings the browse pages it belongs to and /jobs. The first run starts at the cutoff without a backfill:
scripts/indexnow_submit_sitemap.py submits what is already public.

Layering: pipeline level (db, public_jobs — itself only db and normalize-level helpers); the tick calls it.
"""

from __future__ import annotations

import json
import logging
from datetime import datetime, timedelta, timezone

import httpx

from jobhunter import CONFIG
from jobhunter.db import Job, get_session, get_setting, set_setting

log = logging.getLogger(__name__)

_C = (CONFIG.get("indexnow") or {})
ENABLED = bool(_C.get("enabled", True))
ENDPOINT = str(_C.get("endpoint", "https://api.indexnow.org/indexnow"))
HOST = str(_C.get("host", "zonuly.tejmul.in"))
SITE = f"https://{HOST}"
#: the protocol's limit per request
BATCH = 10_000
#: a push is used only once it is this old (the public instance applies it within 5 min; pages revalidate in 30)
SETTLE_MIN = int(_C.get("settle_minutes", 40))
#: settings: the end of the last window submitted; the recent fresh pushes seen (published_at, newest last)
THROUGH_KEY = "indexnow:through"
PUSHES_KEY = "indexnow:pushes"
_KEEP_PUSHES = 12


def key() -> str:
    """INDEXNOW_KEY from the environment or .env (jobhunter.secret folds .env in; os.environ alone misses it)."""
    from jobhunter import secret

    return secret("INDEXNOW_KEY")


def key_location(k: str | None = None) -> str:
    return f"{SITE}/{k or key()}.txt"


def submit(urls) -> dict:
    """POST the URLs to IndexNow, at most BATCH per request. Logs every response status; never raises."""
    k = key()
    urls = list(dict.fromkeys(u for u in urls if u))
    if not urls:
        return {"submitted": 0}
    if not k:
        log.warning("indexnow: INDEXNOW_KEY is not set; %d URLs not submitted", len(urls))
        return {"skipped": "INDEXNOW_KEY is not set", "urls": len(urls)}
    statuses: list = []
    sent = 0
    for i in range(0, len(urls), BATCH):
        part = urls[i:i + BATCH]
        body = {"host": HOST, "key": k, "keyLocation": key_location(k), "urlList": part}
        try:
            r = httpx.post(ENDPOINT, json=body, timeout=30,
                           headers={"Content-Type": "application/json; charset=utf-8"})
            statuses.append(r.status_code)
            log.info("indexnow: %d URLs → HTTP %s %s", len(part), r.status_code, r.text[:200])
            if r.status_code in (200, 202):
                sent += len(part)
        except Exception as e:  # noqa: BLE001 — a failed ping must never break the job refresh
            statuses.append(f"{type(e).__name__}: {str(e)[:120]}")
            log.warning("indexnow: %d URLs not submitted: %s", len(part), e)
    out: dict = {"submitted": sent, "urls": len(urls), "status": statuses}
    if sent < len(urls):
        out["failed"] = len(urls) - sent
    return out


# ------------------------------------------------------------------ what changed

def _naive(d: datetime) -> datetime:
    return d.astimezone(timezone.utc).replace(tzinfo=None) if d.tzinfo else d


def _parse(s) -> datetime | None:
    try:
        return _naive(datetime.fromisoformat(str(s).replace("Z", "+00:00")))
    except (TypeError, ValueError):
        return None


def _had_page(stmt):
    """public_jobs.public_filter without the open test: the roles that have, or had while open, a public page."""
    from sqlalchemy import func
    from sqlmodel import col

    from jobhunter.public_jobs import MIN_TEXT

    return (stmt.where(func.length(Job.description) >= MIN_TEXT)
            .where((col(Job.is_senior).is_(None)) | (col(Job.is_senior) == False))  # noqa: E712
            .where((col(Job.fresher).is_(None)) | (col(Job.fresher) != "not_fresher"))
            .where((col(Job.eligibility_level).is_(None)) | (col(Job.eligibility_level) != "not_eligible")))


def changes(after: datetime, until: datetime) -> dict:
    """The URLs to submit for roles added or closed in (after, until]: each role's page, the browse pages it belongs
    to, and /jobs when anything changed."""
    from sqlmodel import col, select

    from jobhunter import public_jobs as pj

    after, until = _naive(after), _naive(until)
    with get_session() as s:
        added = s.exec(pj.public_filter(select(Job)).where(col(Job.first_seen_at) > after)
                       .where(col(Job.first_seen_at) <= until)).all()
        closed = s.exec(_had_page(select(Job)).where(col(Job.closed_at) > after)
                        .where(col(Job.closed_at) <= until)).all()
        roles, browse = [], []
        for j in [*added, *closed]:
            roles.append(f"{SITE}/jobs/{pj.slug(j.id, j.title, j.company_name)}")
            try:
                r = pj._row(j)
                browse += [f"{SITE}/jobs/{c.slug}" for c in pj.CATEGORIES if c.test(r)]
            except Exception:  # noqa: BLE001 — an odd posting still gets its own URL submitted
                pass
    urls = list(dict.fromkeys([*roles, *browse, *([f"{SITE}/jobs"] if roles else [])]))
    return {"added": len(added), "closed": len(closed), "urls": urls}


def _cutoff(now: datetime) -> datetime | None:
    """The newest fresh push at least SETTLE_MIN old. Each push seen is remembered, so a push that is too new this
    tick is used by a later one."""
    from jobhunter.fresh_publish import PUSHED_AT_KEY

    with get_session() as s:
        try:
            seen = [x for x in json.loads(get_setting(s, PUSHES_KEY) or "[]") if _parse(x)]
        except ValueError:
            seen = []
        latest = get_setting(s, PUSHED_AT_KEY)
        if latest and _parse(latest) and latest not in seen:
            seen = [*seen, latest][-_KEEP_PUSHES:]
            set_setting(s, PUSHES_KEY, json.dumps(seen))
    ready = [d for d in (_parse(x) for x in seen) if d <= now - timedelta(minutes=SETTLE_MIN)]
    return max(ready) if ready else None


def tick(now: datetime | None = None) -> dict:
    """Submit the roles added or closed since the last window, up to the newest settled fresh push. Never raises."""
    from jobhunter import access

    if access.PUBLIC:
        return {"skipped": "not from the public instance"}
    if not ENABLED:
        return {"skipped": "indexnow.enabled is off"}
    if not key():
        return {"skipped": "INDEXNOW_KEY is not set"}
    try:
        now = _naive(now or datetime.now(timezone.utc))
        cut = _cutoff(now)
        if cut is None:
            return {"skipped": "no fresh push has settled yet"}
        with get_session() as s:
            through = _parse(get_setting(s, THROUGH_KEY))
        if through is None:                  # first run: start here; the sitemap script covers what is already public
            with get_session() as s:
                set_setting(s, THROUGH_KEY, cut.isoformat(timespec="seconds"))
            return {"started_at": cut.isoformat(timespec="seconds")}
        if cut <= through:
            return {"skipped": "nothing new has settled", "through": through.isoformat(timespec="seconds")}
        ch = changes(through, cut)
        out = {"added": ch["added"], "closed": ch["closed"], **submit(ch["urls"])}
        if not out.get("failed"):            # a failed window is tried again next tick
            with get_session() as s:
                set_setting(s, THROUGH_KEY, cut.isoformat(timespec="seconds"))
        out["through"] = cut.isoformat(timespec="seconds")
    except Exception as e:  # noqa: BLE001 — the tick goes on
        log.exception("indexnow tick failed")
        return {"submitted": 0, "error": f"{type(e).__name__}: {str(e)[:200]}"}
    log.info("indexnow: %s", out)
    return out


__all__ = ["submit", "tick", "changes", "key", "key_location"]
