"""The people engine (P10.4, 2026-12-07, system docs/P10-PEOPLE-BRIEF-2026-12.md): who to look for, where, and when to
stop. No search engine is asked anything (P10.2).

Order of companies:
  1. a company with a live eligible role (fresher / early career), newest posting first, then ``company_score``;
  2. then every other tracked company with a live ATS board, by ``company_score``.
A company whose ``people_coverage`` has reached ``people.coverage_stop`` (0.8) is left alone until its evidence
expires and the 05:00 recompute lowers it again; a source is not re-run on a company inside its interval
(``people.engine.intervals_days``; the ``people_search`` table says when it last ran).

Sources, in rank order: ``ats`` (names on the company's own postings, no network), ``github`` (org members, recent
committers, profile search), ``team`` (the company's team / about pages), ``yc`` (its YC page). Each run is one
``people_search`` row; after each company its evidence is synced and its confidence and coverage recomputed, so the
next source sees whether it is already covered.

Scheduled (``config.yaml schedule``): people.ats hourly at :48, people.github every 2 h at :42, people.team_pages every
3 h at :27 (the brief's :40 / :25 start with social.hn and funding.rss; ``schedule check`` wants them staggered).
By hand: ``python scripts/run.py people run <source>``, ``people company <id>``, ``people queue <source>``.
"""

from __future__ import annotations

import asyncio
import logging
import time
from datetime import timedelta

from sqlalchemy import func
from sqlmodel import col, select

from jobhunter import CONFIG, fresher
from jobhunter.contacts import evidence
from jobhunter.db import AtsBoard, Company, Job, PeopleSearch, get_session, init_db, utcnow

log = logging.getLogger(__name__)

_E = (CONFIG.get("people") or {}).get("engine") or {}
SOURCES = ("ats", "github", "team", "yc")
INTERVAL_DAYS = {"ats": 1, "github": 14, "team": 30, "yc": 30} | {
    k: float(v) for k, v in (_E.get("intervals_days") or {}).items()}
BUDGET_S = {"ats": 300, "github": 3600, "team": 4500, "yc": 900} | {
    k: int(v) for k, v in (_E.get("budget_seconds") or {}).items()}


def _searched_since(s, source: str) -> set[int]:
    since = utcnow() - timedelta(days=INTERVAL_DAYS.get(source, 7))
    return set(s.exec(select(PeopleSearch.company_id).where(PeopleSearch.source == source,
                                                            PeopleSearch.searched_at >= since)).all())


def queue(source: str, limit: int = 200) -> list[int]:
    """Company ids for this source, in the engine's order, skipping covered and recently searched ones."""
    from jobhunter.metrics import TRACKED

    init_db()
    stop = evidence.COVERAGE_STOP
    with get_session() as s:
        done = _searched_since(s, source)
        newest = func.max(func.coalesce(Job.posted_at, Job.first_seen_at, Job.scraped_at))
        q1 = (select(Company.id, newest.label("newest"), Company.company_score, Company.github_org, Company.website,
                     Company.domain)
              .join(Job, Job.company_id == Company.id)
              .where(col(Job.closed_at).is_(None), fresher.eligible_clause(Job), TRACKED,
                     func.coalesce(Company.people_coverage, 0) < stop)
              .group_by(Company.id))
        # newest posting first by DAY, then company_score inside a day — a board read at 20:54 is not a better
        # company than one read at 20:37
        first = sorted(s.exec(q1).all(), key=lambda r: (str(r[1] or "")[:10], r[2] or 0), reverse=True)
        q2 = (select(Company.id, Company.company_score, Company.github_org, Company.website, Company.domain)
              .where(TRACKED, func.coalesce(Company.people_coverage, 0) < stop,
                     col(Company.id).in_(select(AtsBoard.company_id).where(AtsBoard.status == "live")))
              .order_by(col(Company.company_score).desc().nulls_last()))
        second = s.exec(q2).all()
    out: list[int] = []
    seen: set[int] = set()
    for cid, gh, site, dom in [(r[0], r[3], r[4], r[5]) for r in first] + [(r[0], r[2], r[3], r[4]) for r in second]:
        if cid in seen or cid in done:
            continue
        seen.add(cid)
        if source == "team" and not (site or dom):
            continue
        out.append(cid)
        if len(out) >= limit:
            break
    return out


def _log(cid: int, source: str, res: dict, seconds: float) -> float | None:
    """Record the search, then bring the company's evidence, confidence and coverage up to date."""
    try:
        evidence.sync([cid])
        evidence.recompute([cid])
    except Exception as e:  # noqa: BLE001 — a recompute failure must not lose the search record
        log.warning("people engine: recompute for %s failed: %s", cid, e)
    with get_session() as s:
        cov = (s.get(Company, cid).people_coverage if s.get(Company, cid) else None)
        s.add(PeopleSearch(company_id=cid, source=source, found=int(res.get("found") or 0),
                           added=int(res.get("added") or 0), refreshed=int(res.get("refreshed") or 0)
                           + int(res.get("confirmed") or 0), addresses=int(res.get("addresses") or 0),
                           calls=int(res.get("calls") or res.get("requests") or 0), seconds=round(seconds, 2),
                           coverage_after=cov, error=(str(res.get("error"))[:300] if res.get("error") else None)))
        s.commit()
    return cov


# ------------------------------------------------------------------ the sources

def _ats(cid: int) -> dict:
    from jobhunter.contacts import ats_people
    return ats_people.find(cid)


def _team(cid: int) -> dict:
    from jobhunter.contacts import team_people
    return team_people.find_team(cid)


def _yc(cid: int) -> dict:
    from jobhunter.contacts import team_people
    return team_people.find_yc(cid)


async def _github_one(http, pace, cid: int) -> dict:
    from jobhunter.actors.people import city_locations
    from jobhunter.contacts import github_people
    from jobhunter.contacts.people_store import save
    from jobhunter.db import is_remote_company

    with get_session() as s:
        c = s.get(Company, cid)
        if c is None:
            return {"error": f"no company {cid}"}
        name, site, dom, org, city = c.name, c.website, c.domain, c.github_org, c.city
        # people search is city-locked for an India company (2026-10-19); a remote-hiring one is not
        cities = None if is_remote_company(c) else city_locations(city)
    before = dict(pace.calls)
    h = await github_people.harvest(http, company_name=name, website=site, domain=dom, org=org, cities=cities,
                                    pace=pace)
    res = save(cid, h["people"]) if h["people"] else {"added": 0, "refreshed": 0, "addresses": 0}
    if h["org"] and not org:
        with get_session() as s:
            c = s.get(Company, cid)
            if c is not None and not c.github_org:
                c.github_org = h["org"]
                s.add(c)
                s.commit()
    calls = sum(pace.calls.values()) - sum(before.values())
    return {"company": name, "kind": "github", "org": h["org"], "found": len(h["people"]), "calls": calls,
            **h["seen"], **res}


def run(source: str, *, budget_s: int | None = None, limit: int = 500) -> dict:
    """One scheduled pass of one source down the queue, inside its time budget."""
    if source not in SOURCES:
        return {"error": f"unknown source {source!r} — one of {SOURCES}"}
    budget = budget_s if budget_s is not None else BUDGET_S.get(source, 900)
    t0 = time.monotonic()
    ids = queue(source, limit=limit)
    tot = {"companies": 0, "found": 0, "added": 0, "refreshed": 0, "addresses": 0, "calls": 0, "covered": 0,
           "queued": len(ids), "errors": 0}

    def tally(res: dict, cov: float | None) -> None:
        tot["companies"] += 1
        for k in ("found", "added", "refreshed", "addresses", "calls"):
            tot[k] += int(res.get(k) or 0)
        tot["errors"] += 1 if res.get("error") else 0
        tot["covered"] += 1 if (cov or 0) >= evidence.COVERAGE_STOP else 0

    if source == "github":
        from jobhunter.contacts import github_people
        from jobhunter.scrapers.base import make_client

        async def go():
            pace = github_people.Pacer()
            async with make_client() as http:
                for cid in ids:
                    if time.monotonic() - t0 > budget:
                        break
                    if not github_people.budget_ok():
                        tot["stopped"] = "GitHub hourly budget low"
                        break
                    t = time.monotonic()
                    try:
                        res = await _github_one(http, pace, cid)
                    except Exception as e:  # noqa: BLE001 — one company must not end the pass
                        res = {"error": f"{type(e).__name__}: {e}"[:300]}
                    tally(res, _log(cid, "github", res, time.monotonic() - t))
        asyncio.run(go())
    else:
        fn = {"ats": _ats, "team": _team, "yc": _yc}[source]
        for cid in ids:
            if time.monotonic() - t0 > budget:
                break
            t = time.monotonic()
            try:
                res = fn(cid)
            except Exception as e:  # noqa: BLE001
                res = {"error": f"{type(e).__name__}: {e}"[:300]}
            tally(res, _log(cid, source, res, time.monotonic() - t))
    tot["seconds"] = round(time.monotonic() - t0, 1)
    log.info("people engine %s: %s", source, tot)
    return tot


def run_company(cid: int, sources: tuple[str, ...] = SOURCES) -> dict:
    """Every source on one company, in rank order, stopping once its coverage reaches the stop."""
    out: dict = {"company_id": cid, "runs": []}
    for src in sources:
        with get_session() as s:
            c = s.get(Company, cid)
            if c is None:
                return {"error": f"no company {cid}"}
            if (c.people_coverage or 0) >= evidence.COVERAGE_STOP:
                out["stopped"] = f"coverage {c.people_coverage:.2f}"
                break
        t = time.monotonic()
        if src == "github":
            from jobhunter.contacts import github_people
            from jobhunter.scrapers.base import make_client

            async def one():
                async with make_client() as http:
                    return await _github_one(http, github_people.Pacer(), cid)
            res = asyncio.run(one())
        else:
            res = {"ats": _ats, "team": _team, "yc": _yc}[src](cid)
        cov = _log(cid, src, res, time.monotonic() - t)
        out["runs"].append({"source": src, "coverage": cov, **{k: v for k, v in res.items() if k != "company"}})
    return out


# what schedule.RUNNERS points at
def run_ats() -> dict:
    return run("ats")


def run_github() -> dict:
    return run("github")


def run_team() -> dict:
    return run("team")


def run_yc() -> dict:
    return run("yc")


def run_team_pages() -> dict:
    """people.team_pages: the team / about pages first, then YC pages in what is left of the budget."""
    import time as _t

    t0 = _t.monotonic()
    team = run("team")
    left = max(0, BUDGET_S["team"] - int(_t.monotonic() - t0))
    yc = run("yc", budget_s=min(left, BUDGET_S["yc"])) if left > 60 else {"skipped": "no budget left"}
    out = {k: team.get(k, 0) + (yc.get(k, 0) if isinstance(yc.get(k, 0), int) else 0)
           for k in ("companies", "found", "added", "refreshed", "addresses", "calls", "covered", "errors")}
    return out | {"team": team, "yc": yc}


__all__ = ["SOURCES", "queue", "run", "run_ats", "run_company", "run_github", "run_team", "run_team_pages", "run_yc"]
