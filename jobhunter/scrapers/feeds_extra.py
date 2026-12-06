"""Remote job feeds added by the master brief P3 (2026-12-06): Jobicy, Arbeitnow, Remotive.

Each one is a free public API with its own terms, so each one is credited (RawJob.extra["credit"]) and read
no faster than it asks:

* Jobicy — ``GET jobicy.com/api/v2/remote-jobs?geo=apac`` and ``geo=anywhere`` (the brief's ``/api/jobs`` is
  the old path; v2 is the documented one). Jobicy asks clients not to poll more than a few times a day, so a
  read is cached for ``cache_hours``; the shared client already honours Retry-After. On 2026-12-06 the whole
  site reset every connection from this machine (curl and httpx alike), so the adapter is built and
  switched on and fails cleanly into scrape_run until it answers.
* Arbeitnow — ``GET arbeitnow.com/api/job-board-api?page=N`` (300 a page, newest first). There is no UK
  variant: ``/api/job-board-api/uk`` redirects to the home page and ``?country=uk`` is ignored. Most of it is
  German on-site work; only rows the posting itself says can be done remotely from India are kept.
* Remotive — ``GET remotive.com/api/remote-jobs?category=software-dev``. Its data is delayed 24 h and it
  rate-limits, so it is read at most once a day (``daily_hours``).

Every feed keeps the same row filter as Himalayas: a tech title, not senior, and (Jobicy, Arbeitnow,
Remotive alike) a posting doable remotely from India — read from the posting's words, never assumed.
"""

from __future__ import annotations

import logging
from datetime import datetime, timedelta

import httpx

from jobhunter import CONFIG
from jobhunter import normalize as norm
from jobhunter.scrapers.base import RawJob, get_json, html_to_text, parse_ts
from jobhunter.scrapers.himalayas import NOT_TECH, SENIOR_TITLE, TECH

log = logging.getLogger(__name__)

_OPTS = (CONFIG.get("sources") or {}).get("feeds_opts") or {}

JOBICY = "https://jobicy.com/api/v2/remote-jobs"
JOBICY_GEOS = list(_OPTS.get("jobicy_geos") or ["apac", "anywhere"])
ARBEITNOW = "https://www.arbeitnow.com/api/job-board-api"
ARBEITNOW_PAGES = int(_OPTS.get("arbeitnow_pages", 4))
REMOTIVE = "https://remotive.com/api/remote-jobs"


def tech_title(title: str) -> bool:
    """A non-senior tech title (the Himalayas rule, shared)."""
    return bool(TECH.search(title) and not NOT_TECH.search(title) and not SENIOR_TITLE.search(title))


def _due(key: str, hours: float, now: datetime | None = None) -> bool:
    """True when the feed `key` was last read more than `hours` ago (or never). Stamps nothing."""
    from jobhunter.db import get_session, get_setting

    try:
        with get_session() as s:
            last = get_setting(s, f"feeds:{key}:last_read")
    except Exception:  # noqa: BLE001 — no DB (a test): always due
        return True
    if not last:
        return True
    try:
        return (now or datetime.now()) - datetime.fromisoformat(last) >= timedelta(hours=hours)
    except ValueError:
        return True


def _stamp(key: str, now: datetime | None = None) -> None:
    from jobhunter.db import get_session, set_setting

    try:
        with get_session() as s:
            set_setting(s, f"feeds:{key}:last_read", (now or datetime.now()).isoformat(timespec="seconds"))
            s.commit()
    except Exception as e:  # noqa: BLE001
        log.warning("feeds: could not stamp %s: %s", key, e)


# ------------------------------------------------------------------ Jobicy

def jobicy_row(j: dict) -> RawJob | None:
    """One Jobicy v2 job → RawJob, or None when it is not a non-senior tech role open to India."""
    title, company, url = (j.get("jobTitle") or "").strip(), (j.get("companyName") or "").strip(), j.get("url")
    if not (title and company and url) or not tech_title(title):
        return None
    if str(j.get("jobLevel") or "").lower() in ("senior", "lead", "manager", "director", "executive"):
        return None
    geo = str(j.get("jobGeo") or "")
    desc = html_to_text(j.get("jobDescription") or j.get("jobExcerpt"))
    where = f"Remote — {geo}" if geo else "Remote"
    if not norm.remote_from_india(geo, desc):
        return None
    lo, hi, cur = j.get("annualSalaryMin"), j.get("annualSalaryMax"), j.get("salaryCurrency") or "USD"
    salary = f"{cur} {lo or ''}-{hi or ''}" if (lo or hi) else None
    types = j.get("jobType") or []
    return RawJob(company_name=company, title=title, url=url, source="jobicy", location=where, remote=True,
                  description=desc, posted_at=parse_ts(j.get("pubDate")), salary_raw=salary,
                  extra={"credit": "Jobicy (jobicy.com)", "level": j.get("jobLevel"),
                         "employment": types if isinstance(types, list) else [types]})


async def fetch_jobicy(http: httpx.AsyncClient, companies: list[dict] | None = None) -> list[RawJob]:
    """Jobicy, geo=apac and geo=anywhere, at most once per cache window. Network call."""
    hours = float(_OPTS.get("jobicy_cache_hours", 6))
    if not _due("jobicy", hours):
        log.info("jobicy: read within %.0f h, cached", hours)
        return []
    out: dict[str, RawJob] = {}
    answered = False
    for geo in JOBICY_GEOS:
        data = await get_json(http, JOBICY, params={"count": 100, "geo": geo, "industry": "dev"})
        if data is None:
            continue
        answered = True
        for j in data.get("jobs") or []:
            r = jobicy_row(j)
            if r:
                out.setdefault(r.url, r)
    if not answered:
        raise RuntimeError("jobicy: no answer (connection refused or reset)")
    _stamp("jobicy")
    log.info("jobicy: %d kept", len(out))
    return list(out.values())


# ------------------------------------------------------------------ Arbeitnow

def arbeitnow_row(j: dict) -> RawJob | None:
    """One Arbeitnow row → RawJob when it is remote, doable from India, and a non-senior tech title."""
    title, company, url = (j.get("title") or "").strip(), (j.get("company_name") or "").strip(), j.get("url")
    if not (title and company and url) or not j.get("remote") or not tech_title(title):
        return None
    types = [str(t).lower() for t in (j.get("job_types") or [])]
    if any(t in ("senior", "lead", "manager") for t in types):
        return None
    desc = html_to_text(j.get("description"))
    loc = str(j.get("location") or "")
    if not norm.remote_from_india(loc, desc):
        return None                       # "Remote" / "Homeoffice" alone is Germany-remote, not India
    return RawJob(company_name=company, title=title, url=url, source="arbeitnow", location=f"Remote — {loc}",
                  remote=True, description=desc, posted_at=parse_ts(j.get("created_at")),
                  extra={"credit": "Arbeitnow (arbeitnow.com)", "tags": j.get("tags"), "employment": types})


async def fetch_arbeitnow(http: httpx.AsyncClient, companies: list[dict] | None = None) -> list[RawJob]:
    """Arbeitnow, newest first, a few pages. Network call."""
    out: dict[str, RawJob] = {}
    read = 0
    for page in range(1, ARBEITNOW_PAGES + 1):
        data = await get_json(http, ARBEITNOW, params={"page": page})
        rows = (data or {}).get("data") or []
        if data is None and page == 1:
            raise RuntimeError("arbeitnow: no answer")
        read += len(rows)
        for j in rows:
            r = arbeitnow_row(j)
            if r:
                out.setdefault(r.url, r)
        if not ((data or {}).get("links") or {}).get("next"):
            break
    log.info("arbeitnow: %d read, %d kept (remote from India, tech, not senior)", read, len(out))
    return list(out.values())


# ------------------------------------------------------------------ Remotive

def remotive_row(j: dict) -> RawJob | None:
    title, company, url = (j.get("title") or "").strip(), (j.get("company_name") or "").strip(), j.get("url")
    if not (title and company and url) or not tech_title(title):
        return None
    if str(j.get("job_type") or "").lower() in ("freelance", "contract"):
        return None                       # full-time roles only
    where = str(j.get("candidate_required_location") or "")
    desc = html_to_text(j.get("description"))
    if not norm.remote_from_india(where or "", desc):
        return None
    return RawJob(company_name=company, title=title, url=url, source="remotive",
                  location=f"Remote — {where}" if where else "Remote", remote=True, description=desc,
                  posted_at=parse_ts(j.get("publication_date")), salary_raw=j.get("salary") or None,
                  extra={"credit": "Remotive (remotive.com)", "employment": j.get("job_type")})


async def fetch_remotive(http: httpx.AsyncClient, companies: list[dict] | None = None) -> list[RawJob]:
    """Remotive software-dev, at most once a day (its data is a day late and it rate-limits). Network call."""
    hours = float(_OPTS.get("remotive_daily_hours", 22))
    if not _due("remotive", hours):
        log.info("remotive: read within %.0f h, skipped", hours)
        return []
    data = await get_json(http, REMOTIVE, params={"category": "software-dev"})
    if data is None:
        raise RuntimeError("remotive: no answer")
    _stamp("remotive")
    out = {r.url: r for r in (remotive_row(j) for j in data.get("jobs") or []) if r}
    log.info("remotive: %d read, %d kept", len(data.get("jobs") or []), len(out))
    return list(out.values())


# ------------------------------------------------------------------ Workable search (jobs.workable.com)

WORKABLE_SEARCH = "https://jobs.workable.com/api/v1/jobs"
WORKABLE_QUERIES = list(_OPTS.get("workable_queries") or [
    "software engineer remote", "junior software engineer", "backend engineer remote", "AI engineer remote",
    "graduate software engineer", "frontend developer remote",
    # 2026-12-06: the first live read kept 0 — every remote hit was US/EU-tied; ask for India by name
    "software engineer India", "developer India remote", "AI engineer India"])
WORKABLE_PAGES = int(_OPTS.get("workable_pages", 3))
WORKABLE_MAX_AGE_DAYS = int(_OPTS.get("workable_max_age_days", 30))


def workable_row(j: dict, now: datetime | None = None) -> RawJob | None:
    """One Workable-search job → RawJob when it is remote, doable from India, recent and a non-senior tech
    title. The search ignores its own filters (workplace, day_range return nothing), so all of it is here."""
    title, url = (j.get("title") or "").strip(), j.get("url")
    co = j.get("company") or {}
    company = (co.get("title") or "").strip()
    if not (title and company and url) or not tech_title(title) or j.get("workplace") != "remote":
        return None
    posted = parse_ts(j.get("created"))
    ref = (now or datetime.utcnow()).replace(tzinfo=None)          # parse_ts is naive UTC
    if posted is None or (ref - posted.replace(tzinfo=None)).days > WORKABLE_MAX_AGE_DAYS:
        return None                       # the search still serves 2024 postings
    where = "; ".join(str(x) for x in (j.get("locations") or []))
    desc = html_to_text(j.get("description"))
    # workplace says remote, so each listed place reads "Remote - <place>" for the India test
    tagged = "; ".join(f"Remote - {x}" for x in (j.get("locations") or [])) or "Remote"
    if not norm.remote_from_india(tagged, desc):
        return None
    return RawJob(company_name=company, title=title, url=url, source="workable_search",
                  location=f"Remote — {where}" if where else "Remote", remote=True, description=desc,
                  posted_at=posted, extra={"credit": "Workable (jobs.workable.com)", "website": co.get("website"),
                                           "employment": j.get("employmentType")})


async def fetch_workable(http: httpx.AsyncClient, companies: list[dict] | None = None) -> list[RawJob]:
    """Workable's public job search, a few queries, token paging. Network call (jobs.workable.com is paced
    at one request in flight by the shared client)."""
    out: dict[str, RawJob] = {}
    read, answered = 0, False
    for q in WORKABLE_QUERIES:
        token = None
        for _ in range(WORKABLE_PAGES):
            data = await get_json(http, WORKABLE_SEARCH, params={"query": q, **({"pageToken": token} if token else {})})
            if data is None:
                break
            answered = True
            for j in data.get("jobs") or []:
                read += 1
                r = workable_row(j)
                if r:
                    out.setdefault(r.url, r)
            token = data.get("nextPageToken")
            if not token:
                break
    if not answered:
        raise RuntimeError("workable search: no answer")
    log.info("workable search: %d read, %d kept", read, len(out))
    return list(out.values())
