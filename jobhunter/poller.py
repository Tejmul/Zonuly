"""The freshness poll (2026-12-06, master brief P1): which roles are open NOW.

Every known hosted board (ats_board) is read from its public JSON on a tier schedule:

    hot   every 3 h   a fresher engineering role seen in the last 30 days, a funding event in the
                      last 90, or YC says the company is hiring
    warm  daily       any engineering role
    cold  weekly      no engineering role for 60 days

One read is a *snapshot*. Only a **complete** one (the board answered 200 with its whole list in the
shape we expect) can say a role is gone:

    complete   every role on it: last_seen_at = now, missing_count = 0 (a closed one is reopened);
               every role of this board NOT on it: missing_count += 1 → at 2, closed_at + close_reason
               'missing_from_board'. New postings go through pipeline.persist (the usual gates).
    unchanged  304, or the sorted URL list hashes the same as last time: last_seen_at only.
    error      429 / 5xx / timeout / 401 / 403 / not JSON / an unexpected shape: nothing about the
               roles changes — a miss is never counted on one.
    gone       404 / 410 for the whole board.     ┐ a board that answered before has *moved* (the
    moved      a redirect to another host (BambooHR → bamboohr.com): ┘ company left that ATS): the
               careers pass is asked to find the new board (no model, keyless search only). Its roles
               are closed ('board_gone') only after two rediscoveries found nothing. A board that never
               answered is 'dead'.

A role is "seen" on a snapshot by its URL or by its fingerprint (company + title): a role that moved
from one URL to another on the same board is not closed.

Layering: pipeline level — scrapers (the parsers), normalize, fresher and db below; tick, schedule,
the CLI and the API above.
"""

from __future__ import annotations

import asyncio
import hashlib
import logging
import time
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from urllib.parse import urlparse

import httpx
from sqlalchemy import or_, update
from sqlmodel import col, select

from jobhunter import CONFIG, fresher
from jobhunter import normalize as norm
from jobhunter.db import AtsBoard, Company, Job, get_session, init_db, utcnow
from jobhunter.scrapers import ashby, ats_extra, careers_ats, greenhouse, lever
from jobhunter.scrapers.base import RawJob, make_client

log = logging.getLogger(__name__)

_F = CONFIG.get("freshness") or {}
MISSES_TO_CLOSE = int(_F.get("misses_to_close", 2))
REDISCOVERIES_BEFORE_CLOSE = int(_F.get("rediscoveries_before_close", 2))
TIER_HOURS = {"hot": float(_F.get("hot_hours", 3)), "warm": float(_F.get("warm_hours", 24)),
              "cold": float(_F.get("cold_hours", 168))}
HOT_ROLE_DAYS = int(_F.get("hot_role_days", 30))
HOT_FUNDING_DAYS = int(_F.get("hot_funding_days", 90))
COLD_AFTER_DAYS = int(_F.get("cold_after_days", 60))
DETAILS_PER_BOARD = int(_F.get("details_per_board", 25))
CONCURRENCY = int(_F.get("concurrency", 12))
DEAD_AFTER = int(_F.get("dead_after_failures", 3))

#: ats -> (list URL, parser(data, slug, name) -> list[RawJob] | None). The list is fetched WITHOUT
#: descriptions where the provider allows it (Greenhouse); P3 adds Rippling, Gem, Pinpoint, Personio …
POLL: dict[str, tuple[str, object]] = {
    "greenhouse": (greenhouse.LIST, greenhouse.parse_board),
    "lever": (lever.API, lever.parse_board),
    "ashby": (ashby.API, ashby.parse_board),
    "workable": ("https://apply.workable.com/api/v1/widget/accounts/{slug}", careers_ats.parse_workable),
    "recruitee": ("https://{slug}.recruitee.com/api/offers/", careers_ats.parse_recruitee),
    "bamboohr": ("https://{slug}.bamboohr.com/careers/list", careers_ats.parse_bamboohr),
    "breezy": ("https://{slug}.breezy.hr/json", careers_ats.parse_breezy),
}
# P3 (2026-12-06): Rippling, Gem, Pinpoint, Personio, Teamtailor (scrapers/ats_extra.py)
for _a, _u in ats_extra.URLS.items():
    POLL[_a] = (_u, ats_extra.PARSERS[_a])
for _a in careers_ats.DISABLED_ATS:
    POLL.pop(_a, None)
for _a in (CONFIG.get("sources") or {}).get("ats_off") or []:      # a config switch, no code deletion
    POLL.pop(_a, None)

#: answers that are XML / RSS text, not JSON
TEXT = set(ats_extra.TEXT)
#: providers whose list carries no description (or no pay): new postings get a detail read (capped per board)
DETAIL = {"greenhouse": greenhouse.DETAIL, **ats_extra.DETAIL}
DETAIL_PARSE = {"greenhouse": greenhouse.parse_job, **ats_extra.DETAIL_PARSERS}

COMPLETE, UNCHANGED, ERROR, GONE, MOVED = "complete", "unchanged", "error", "gone", "moved"


@dataclass
class Snapshot:
    state: str
    jobs: list[RawJob] = field(default_factory=list)
    http_status: int | None = None
    etag: str | None = None
    last_modified: str | None = None
    why: str | None = None
    seconds: float = 0.0


def register(ats: str, url: str, parser) -> None:
    """Add a provider to the poll (P3's adapters call this)."""
    if ats not in careers_ats.DISABLED_ATS:
        POLL[ats] = (url, parser)


def board_url(ats: str, slug: str) -> str:
    return POLL[ats][0].format(slug=slug)


def host_of(ats: str, slug: str) -> str | None:
    return urlparse(board_url(ats, slug)).hostname if ats in POLL else None


def id_set_hash(jobs: list[RawJob]) -> str:
    return hashlib.sha1("\n".join(sorted({j.url for j in jobs})).encode()).hexdigest()[:16]


# ------------------------------------------------------------------ reading one board

def classify(requested: str, r: httpx.Response | None, parsed: list[RawJob] | None, exc: str | None = None) -> str:
    """The snapshot state for one HTTP answer. Pure, so the rules are pinned by tests."""
    if exc or r is None:
        return ERROR
    if r.status_code == 304:
        return UNCHANGED
    if r.status_code in (404, 410):
        return GONE
    if urlparse(str(r.url)).hostname != urlparse(requested).hostname:
        return MOVED                       # BambooHR / JazzHR send a dead board to their homepage
    if r.status_code != 200 or parsed is None:
        return ERROR                       # 429, 5xx, 401/403, not JSON, an unexpected shape
    return COMPLETE


async def read(http: httpx.AsyncClient, board: AtsBoard, name: str, *, conditional: bool = True) -> Snapshot:
    """One GET of a board's list, classified. Never raises. Conditional (ETag / Last-Modified) unless
    the board has roles waiting on a second miss: a 304 never counts one, so those boards are read in
    full — otherwise a role missing from a board that never changes again would stay open forever."""
    url, parse = POLL[board.ats]
    url = url.format(slug=board.slug)
    headers = {"Accept": "application/xml, application/rss+xml, text/xml" if board.ats in TEXT else "application/json"}
    if conditional and board.etag:
        headers["If-None-Match"] = board.etag
    if conditional and board.last_modified:
        headers["If-Modified-Since"] = board.last_modified
    t0 = time.monotonic()
    try:
        r = await http.get(url, headers=headers)
    except Exception as e:  # noqa: BLE001 — a network failure says nothing about the roles
        return Snapshot(ERROR, why=type(e).__name__, seconds=time.monotonic() - t0)
    parsed = None
    if r.status_code == 200:
        try:
            parsed = parse(r.text if board.ats in TEXT else r.json(), board.slug, name)
        except ValueError:
            parsed = None
    state = classify(url, r, parsed)
    return Snapshot(state, jobs=parsed or [], http_status=r.status_code, etag=r.headers.get("etag"),
                    last_modified=r.headers.get("last-modified"),
                    why=None if state in (COMPLETE, UNCHANGED) else f"HTTP {r.status_code}" + (
                        "" if parsed is not None or r.status_code != 200 else " (not the board's shape)"),
                    seconds=time.monotonic() - t0)


async def _details(http: httpx.AsyncClient, board: AtsBoard, jobs: list[RawJob], name: str) -> list[RawJob]:
    """Detail reads for new postings on a list without descriptions (Greenhouse: with pay ranges)."""
    tmpl = DETAIL.get(board.ats)
    if not tmpl:
        return jobs

    async def one(j: RawJob) -> RawJob:
        jid = j.extra.get("ats_id")
        if not jid:
            return j
        try:
            r = await http.get(tmpl.format(slug=board.slug, id=jid))
            if r.status_code == 200:
                full = DETAIL_PARSE[board.ats](r.json(), board.slug, name)
                if full:
                    full.extra.update(j.extra)
                    return full
        except Exception:  # noqa: BLE001 — the list's own fields are enough to store it
            pass
        return j

    head, tail = jobs[:DETAILS_PER_BOARD], jobs[DETAILS_PER_BOARD:]
    return list(await asyncio.gather(*(one(j) for j in head))) + tail


# ------------------------------------------------------------------ applying a snapshot

def _fp(company: str, title: str) -> str:
    return norm.fingerprint(company, title)


def _board_jobs(session, board: AtsBoard, urls: set[str]) -> list[Job]:
    """This board's roles: linked to it, or (first poll) the company's roles from this ATS, or listed on it now."""
    cond = [Job.board_id == board.id]
    if board.company_id:
        cond.append((col(Job.board_id).is_(None)) & (Job.company_id == board.company_id) & (Job.source == board.ats))
    if urls:
        cond.append(col(Job.url).in_(list(urls)))
    return list(session.exec(select(Job).where(or_(*cond))).all())


def apply_snapshot(session, board: AtsBoard, snap: Snapshot, now: datetime) -> dict:
    """Write what one snapshot says about the board and its roles. Returns counts, plus the postings
    not yet in the database (`new`), which the caller stores through pipeline.persist."""
    board.last_polled_at, board.last_http_status, board.poll_seconds = now, snap.http_status, round(snap.seconds, 2)
    out = {"state": snap.state, "seen": 0, "closed": 0, "reopened": 0, "new": []}
    if snap.state in (ERROR,):
        board.last_error_at, board.last_error = now, (snap.why or "")[:200]
        board.consecutive_misses += 1
        if board.last_ok_at is None and board.consecutive_misses >= DEAD_AFTER:
            board.status = "dead"
        return out
    if snap.state in (GONE, MOVED):
        board.last_error_at, board.last_error = now, (snap.why or snap.state)[:200]
        board.consecutive_misses += 1
        if board.last_ok_at is None and _answered_before(session, board):
            board.last_ok_at = board.first_seen_at      # roles were read off it once: it was live
        if board.last_ok_at is None:
            if board.consecutive_misses >= DEAD_AFTER:
                board.status = "dead"
            return out
        if board.status != "moved":
            board.status, board.moved_at = "moved", now
            out["moved"] = True
        return out

    board.status, board.last_ok_at, board.consecutive_misses = "live", now, 0
    if snap.etag or snap.last_modified:
        board.etag_supported = True
        board.etag, board.last_modified = snap.etag, snap.last_modified
    elif snap.state == COMPLETE:
        board.etag_supported = False if board.etag_supported is None else board.etag_supported

    if snap.state == UNCHANGED or (snap.state == COMPLETE and board.id_set_hash
                                   and id_set_hash(snap.jobs) == board.id_set_hash):
        # the same list as last time: what was on it is still on it; what was already missing from it
        # is missing again — counted only on a complete snapshot, never on a 304
        listed = (Job.board_id == board.id) & col(Job.closed_at).is_(None) & (
            col(Job.missing_count).is_(None) | (Job.missing_count == 0))
        res = session.execute(update(Job).where(listed).values(last_seen_at=now, missing_count=0))
        out.update(state=UNCHANGED, seen=res.rowcount or 0)
        if snap.state == COMPLETE:
            for job in session.exec(select(Job).where(Job.board_id == board.id, col(Job.closed_at).is_(None),
                                                      Job.missing_count >= 1)).all():
                job.missing_count += 1
                if job.missing_count >= MISSES_TO_CLOSE:
                    job.closed_at, job.close_reason = now, "missing_from_board"
                    out["closed"] += 1
                session.add(job)
        return out

    company = session.get(Company, board.company_id) if board.company_id else None
    cname = company.name if company else (snap.jobs[0].company_name if snap.jobs else board.slug)
    urls = {j.url for j in snap.jobs}
    fps = {_fp(cname, j.title) for j in snap.jobs}
    board.job_count = len(urls)
    board.eng_job_count = sum(1 for j in snap.jobs if fresher.engineering_title(j.title))
    known: set[str] = set()
    for job in _board_jobs(session, board, urls):
        known.add(job.url)
        job.board_id = board.id
        if job.url in urls or (job.fingerprint and job.fingerprint in fps) or _fp(job.company_name, job.title) in fps:
            job.last_seen_at, job.missing_count = now, 0
            if job.closed_at is not None:
                log.info("poll: reopened %s (%s)", job.title, job.url)
                job.closed_at, job.close_reason = None, None
                out["reopened"] += 1
            out["seen"] += 1
        elif job.closed_at is None:
            job.missing_count = (job.missing_count or 0) + 1
            if job.missing_count >= MISSES_TO_CLOSE:
                job.closed_at, job.close_reason = now, "missing_from_board"
                out["closed"] += 1
        session.add(job)
    board.id_set_hash = id_set_hash(snap.jobs)
    out["new"] = [j for j in snap.jobs if j.url not in known]
    for j in out["new"]:
        j.company_name = cname
        if company is not None:
            j.company_website = j.company_website or company.website
    return out


def _answered_before(session, board: AtsBoard) -> bool:
    """Roles of this company that came from this ATS are stored: the board answered once, before the
    poll existed — a 404 now means it moved, not that it never was."""
    if not board.company_id:
        return False
    return session.exec(select(Job.id).where(Job.company_id == board.company_id, Job.source == board.ats)
                        .limit(1)).first() is not None


def close_board_jobs(session, board: AtsBoard, now: datetime, reason: str = "board_gone") -> int:
    res = session.execute(update(Job).where(Job.board_id == board.id, col(Job.closed_at).is_(None))
                          .values(closed_at=now, close_reason=reason))
    return res.rowcount or 0


# ------------------------------------------------------------------ tiers

def _funding_recent(company: Company | None, now: datetime) -> bool:
    raw = (company.funding_announced or "") if company else ""
    for fmt, n in (("%Y-%m-%d", 10), ("%Y-%m", 7)):
        try:
            return now - datetime.strptime(raw[:n], fmt) <= timedelta(days=HOT_FUNDING_DAYS)
        except ValueError:
            continue
    return False


def tier_for(session, board: AtsBoard, now: datetime) -> str:
    """hot / warm / cold from what the database knows about this board now."""
    company = session.get(Company, board.company_id) if board.company_id else None
    since_hot = now - timedelta(days=HOT_ROLE_DAYS)
    rows = session.exec(select(Job.title, Job.fresher, Job.last_seen_at).where(
        Job.board_id == board.id, col(Job.closed_at).is_(None))).all()
    hot_roles = [t for t, f, seen in rows if f == fresher.FRESHER and fresher.engineering_title(t)
                 and (seen or now) >= since_hot]
    board.fresher_job_count = len(hot_roles)
    if hot_roles or _funding_recent(company, now) or (company and company.hiring_claim_source == "yc"):
        return "hot"
    if (board.eng_job_count or 0) > 0 or any(fresher.engineering_title(t) for t, _, _ in rows):
        return "warm"
    last_eng = session.exec(select(Job.last_seen_at).where(Job.board_id == board.id)
                            .order_by(col(Job.last_seen_at).desc())).first()
    if board.first_seen_at and now - board.first_seen_at < timedelta(days=COLD_AFTER_DAYS):
        return "warm"
    if last_eng and now - last_eng < timedelta(days=COLD_AFTER_DAYS):
        return "warm"
    return "cold"


def schedule_next(board: AtsBoard, now: datetime) -> None:
    hours = TIER_HOURS.get(board.tier, 24)
    if board.status == "dead":
        hours = 24 * 30
    elif board.consecutive_misses and board.status != "moved":
        hours = min(hours, 2 ** min(board.consecutive_misses, 5))     # errors: try again sooner, backing off
    board.next_poll_at = now + timedelta(hours=hours)


# ------------------------------------------------------------------ seeding the board table

def seed(session=None) -> dict:
    """ats_board rows for every pollable board the database already knows: Company.ats + ats_slug, and
    the board behind each stored posting's URL. Idempotent (ats, slug unique)."""
    init_db()
    own = session is None
    session = session or get_session()
    try:
        have = {(b.ats, b.slug.lower()) for b in session.exec(select(AtsBoard)).all()}
        added: dict[str, int] = {}

        def add(ats: str, slug: str, company_id: int | None, via: str) -> None:
            key = (ats, slug.lower())
            if ats not in POLL or not slug or key in have:
                return
            have.add(key)
            session.add(AtsBoard(company_id=company_id, ats=ats, slug=slug, host=host_of(ats, slug),
                                 discovered_via=via, tier="warm"))
            added[via] = added.get(via, 0) + 1

        for cid, ats, slug, status in session.exec(select(Company.id, Company.ats, Company.ats_slug, Company.status)
                                                   .where(col(Company.ats_slug).is_not(None))).all():
            if status is None and ats:
                add(ats, slug, cid, "company.ats")
        for cid, url in session.exec(select(Job.company_id, Job.url).where(col(Job.company_id).is_not(None))).all():
            hit = careers_ats.detect_ats(url)
            if hit:
                add(hit[0], hit[1], cid, "job_url")
        session.commit()
        return {"added": added, "boards": len(have)}
    finally:
        if own:
            session.close()


def add_board(session, ats: str, slug: str, company_id: int | None, via: str, tier: str = "warm") -> AtsBoard | None:
    """One board, if new (P2's discovery seeds and the rediscovery call this)."""
    if ats not in POLL or not slug:
        return None
    existing = session.exec(select(AtsBoard).where(AtsBoard.ats == ats, AtsBoard.slug == slug)).first()
    if existing:
        return existing
    b = AtsBoard(company_id=company_id, ats=ats, slug=slug, host=host_of(ats, slug), discovered_via=via, tier=tier)
    session.add(b)
    return b


# ------------------------------------------------------------------ the poll

#: P2: a board the discovery found but has not verified and named yet — never polled
CANDIDATE = "candidate"


def due(session, tiers: list[str] | None, now: datetime, *, everything: bool = False, limit: int | None = None) -> list[int]:
    stmt = select(AtsBoard.id).where(col(AtsBoard.ats).in_(list(POLL)), AtsBoard.status != CANDIDATE)
    if not everything:
        stmt = stmt.where(or_(col(AtsBoard.next_poll_at).is_(None), AtsBoard.next_poll_at <= now))
        if tiers:
            stmt = stmt.where(col(AtsBoard.tier).in_(tiers))
    stmt = stmt.order_by(col(AtsBoard.next_poll_at).is_not(None), AtsBoard.next_poll_at, AtsBoard.id)
    if limit:
        stmt = stmt.limit(limit)
    return list(session.exec(stmt).all())


def _rediscover(board_ids: list[int], deadline: float) -> dict:
    """The careers pass (no model, keyless search) for companies whose board moved. A new board it
    finds is added; after REDISCOVERIES_BEFORE_CLOSE that find nothing, the moved board's roles close."""
    from jobhunter import careers

    out = {"tried": 0, "found": 0, "closed_jobs": 0}
    for bid in board_ids:
        if time.monotonic() > deadline:
            break
        with get_session() as s:
            b = s.get(AtsBoard, bid)
            if b is None or not b.company_id:
                continue
            cid, old = b.company_id, (b.ats, b.slug)
        try:
            res = careers.run_company(cid, use_search=True, use_model=False)
        except Exception as e:  # noqa: BLE001
            res = {"error": f"{type(e).__name__}"}
        out["tried"] += 1
        now = utcnow()
        with get_session() as s:
            b = s.get(AtsBoard, bid)
            c = s.get(Company, cid)
            b.rediscover_attempts += 1
            new = (c.ats, c.ats_slug) if c and c.ats and c.ats_slug else None
            if new and new != old and new[0] in POLL:
                add_board(s, new[0], new[1], cid, "rediscovery", tier=b.tier)
                out["found"] += 1
                out["closed_jobs"] += close_board_jobs(s, b, now, "board_moved")
                b.status = "dead"
            elif b.rediscover_attempts >= REDISCOVERIES_BEFORE_CLOSE:
                out["closed_jobs"] += close_board_jobs(s, b, now, "board_gone")
            s.add(b)
            s.commit()
    return out


def poll(tiers: list[str] | None = None, *, budget_s: int = 600, everything: bool = False,
         limit: int | None = None, rediscover: bool = True, board_ids: list[int] | None = None,
         ahead_s: int = 0) -> dict:
    """Read due boards (or every board, or exactly `board_ids`) until the budget runs out.

    ahead_s (2026-12-10): also take boards that fall due within this many seconds. A timetable job starts at a fixed
    time, and a board it read N minutes in comes due N minutes after the next start — so without it every board after
    the first minute waited a whole extra interval (the warm tier was read every 48 h, not 24: 3,773 of 5,215
    BambooHR boards overdue). The scheduled runs pass their own budget; the overdue boards still go first."""
    from jobhunter.db import checkpoint

    init_db()
    seeded = seed() if board_ids is None else {"added": {}}
    deadline = time.monotonic() + budget_s
    now = utcnow()
    with get_session() as s:
        ids = list(board_ids) if board_ids is not None else due(s, tiers, now + timedelta(seconds=max(0, ahead_s)),
                                                                 everything=everything, limit=limit)
    out: dict = {"due": len(ids), "polled": 0, "states": {}, "seen": 0, "closed": 0, "reopened": 0,
                 "new_postings": 0, "inserted": 0, "moved": 0, "tiers": {}, "seeded": seeded["added"],
                 "by_ats": {}, "out_of_time": False}
    moved: list[int] = []

    async def run_all() -> None:
        async with make_client() as http:
            for i in range(0, len(ids), CONCURRENCY * 3):
                if time.monotonic() > deadline:
                    out["out_of_time"] = True
                    return
                await _poll_batch(http, ids[i:i + CONCURRENCY * 3], out, moved)

    asyncio.run(run_all())
    if rediscover and moved:
        out["rediscovery"] = _rediscover(moved, deadline)
    out["checkpoint"] = checkpoint()
    out["seconds"] = round(budget_s - max(0.0, deadline - time.monotonic()), 1)
    log.info("poll %s: %s", tiers or "all", {k: v for k, v in out.items() if k != "by_ats"})
    return out


async def _poll_batch(http: httpx.AsyncClient, batch: list[int], out: dict, moved: list[int]) -> None:
    """Read a batch of boards concurrently, apply each snapshot, store new postings, re-tier."""
    from jobhunter import pipeline

    with get_session() as s:
        boards = [b for b in (s.get(AtsBoard, bid) for bid in batch) if b is not None]
        names = {}
        for b in boards:
            c = s.get(Company, b.company_id) if b.company_id else None
            names[b.id] = c.name if c else b.slug
        s.expunge_all()
    with get_session() as s:
        waiting = set(s.exec(select(Job.board_id).where(col(Job.board_id).in_([b.id for b in boards]),
                                                        col(Job.closed_at).is_(None), Job.missing_count >= 1)
                             .distinct()).all())
    sem = asyncio.Semaphore(CONCURRENCY)

    async def one(b: AtsBoard):
        async with sem:
            return b.id, await read(http, b, names[b.id], conditional=b.id not in waiting)

    snaps = dict(await asyncio.gather(*(one(b) for b in boards)))
    new_by_board: dict[int, list[RawJob]] = {}
    t = utcnow()
    with get_session() as s:
        for bid, snap in snaps.items():
            b = s.get(AtsBoard, bid)
            res = apply_snapshot(s, b, snap, t)
            out["polled"] += 1
            out["states"][res["state"]] = out["states"].get(res["state"], 0) + 1
            per = out["by_ats"].setdefault(b.ats, {})
            per[res["state"]] = per.get(res["state"], 0) + 1
            for k in ("seen", "closed", "reopened"):
                out[k] += res[k]
            if res.get("moved"):
                out["moved"] += 1
            if b.status == "moved" and b.rediscover_attempts < REDISCOVERIES_BEFORE_CLOSE:
                moved.append(b.id)
            # the gate persist applies (title + place), BEFORE any detail read: a role persist would
            # turn away (an SF-only posting) must not cost a request on every poll
            relevant = [j for j in res["new"] if pipeline.keep(j)]
            if relevant:
                new_by_board[bid] = relevant
            s.add(b)
        s.commit()
    fresh: list[RawJob] = []
    by_id = {b.id: b for b in boards}
    for bid, jobs in new_by_board.items():
        fresh += await _details(http, by_id[bid], jobs, names[bid])
    if fresh:
        out["new_postings"] += len(fresh)
        stats = pipeline.persist(fresh, pipeline.ScrapeStats(scraped=len(fresh)))
        out["inserted"] += stats.inserted
        _link_new(fresh, snaps, t)
    with get_session() as s:
        t = utcnow()
        for bid in snaps:
            b = s.get(AtsBoard, bid)
            b.tier = tier_for(s, b, t)
            schedule_next(b, t)
            out["tiers"][b.tier] = out["tiers"].get(b.tier, 0) + 1
            s.add(b)
        s.commit()


def _link_new(jobs: list[RawJob], snaps: dict, now: datetime) -> None:
    """Stamp board_id / last_seen_at / posted_at_source on postings persist just stored or refreshed."""
    by_slug: dict[tuple[str, str], int] = {}
    with get_session() as s:
        for bid in snaps:
            b = s.get(AtsBoard, bid)
            by_slug[(b.ats, b.slug)] = b.id
        for j in jobs:
            row = s.exec(select(Job).where(Job.url == j.url)).first()
            if row is None:
                continue
            row.board_id = row.board_id or by_slug.get((j.ats or "", j.ats_slug or ""))
            row.last_seen_at, row.missing_count = now, 0
            row.posted_at_source = row.posted_at_source or j.extra.get("posted_at_source") or (
                "board" if j.posted_at else "first_seen")
            s.add(row)
        s.commit()


# ------------------------------------------------------------------ the scheduled jobs

def _budget(job: str, default: int) -> int:
    from jobhunter import schedule

    return int((schedule.JOBS.get(job) or {}).get("budget_seconds", default))


def poll_hot() -> dict:
    b = _budget("poll.hot", 2400)
    return poll(["hot"], budget_s=b, ahead_s=b)


def poll_warm() -> dict:
    b = _budget("poll.warm", 5400)
    return poll(["warm", "hot"], budget_s=b, ahead_s=b)


def poll_cold() -> dict:
    b = _budget("poll.cold", 7200)
    return poll(["cold"], budget_s=b, ahead_s=b)


def recheck(board_ids: list[int], budget_s: int = 300) -> dict:
    """P5 / P6: re-read exactly these boards now (the companies about to go in a CSV or Today's 10), so a
    role that closed since the last poll is dropped. No rediscovery here — that is the poll's job."""
    out = poll(None, budget_s=budget_s, board_ids=board_ids, rediscover=False)
    return {k: out[k] for k in ("polled", "states", "closed", "reopened", "inserted", "seconds", "out_of_time")}


def backfill(budget_s: int = 3 * 3600) -> dict:
    """P1: one full poll of every board, due or not (sets last_seen_at, closes what is gone)."""
    return poll(None, budget_s=budget_s, everything=True)


__all__ = ["POLL", "Snapshot", "apply_snapshot", "backfill", "classify", "poll", "poll_cold", "poll_hot",
           "poll_warm", "read", "register", "seed", "tier_for"]
