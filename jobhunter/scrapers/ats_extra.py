"""The ATS boards added in master brief P3 (2026-12-06): Rippling, Gem, Pinpoint, Personio, Teamtailor —
public, keyless, one GET per board — and Workday for a curated list of tenants.

Each parser takes the answer (JSON, or text for the XML / RSS ones), the board's slug and the company
name, and returns RawJobs — or None when the answer is not this board's shape (the poll then counts it
an error and never closes a role on it). They are registered with the freshness poll (poller.POLL) and
used by the board probe (discover) the same way the older providers are.

    rippling    GET api.rippling.com/platform/api/ats/v2/board/<slug>/jobs?page=0&pageSize=1000
                one row per location: de-duplicated by job uuid; a partial page is not a complete board;
                pay on the detail endpoint (payRangeDetails)
    gem         GET api.gem.com/job_board/v0/<slug>/job_posts/          documented; dates and text included
    pinpoint    GET <slug>.pinpointhq.com/postings.json                  no posted date: first_seen stands
    personio    GET <slug>.jobs.personio.de/xml?language=en              XML; seniority, years, salary
    teamtailor  GET <slug>.teamtailor.com/jobs.rss                       RSS; remoteStatus, locations
    workday     POST <tenant>.wd<N>.myworkdayjobs.com/wday/cxs/<tenant>/<site>/jobs   curated tenants only
                (config sources.workday_tenants), 20 a page, capped at 2,000, one request at a time per host

Layering: scrapers (base, normalize below); the poller and the probe above.
"""

from __future__ import annotations

import logging
import re
import xml.etree.ElementTree as ET
from html import unescape

from jobhunter import CONFIG
from jobhunter.scrapers.base import RawJob, html_to_text, looks_remote, parse_ts

log = logging.getLogger(__name__)

URLS = {
    "rippling": "https://api.rippling.com/platform/api/ats/v2/board/{slug}/jobs?page=0&pageSize=1000",
    "gem": "https://api.gem.com/job_board/v0/{slug}/job_posts/",
    "pinpoint": "https://{slug}.pinpointhq.com/postings.json",
    "personio": "https://{slug}.jobs.personio.de/xml?language=en",
    "teamtailor": "https://{slug}.teamtailor.com/jobs.rss",
}
#: answers that are text, not JSON
TEXT = {"personio", "teamtailor"}
#: detail endpoints (new postings only, capped per board by the poller)
DETAIL = {"rippling": "https://api.rippling.com/platform/api/ats/v2/board/{slug}/jobs/{id}"}


def _place(*parts) -> str | None:
    seen = []
    for p in parts:
        p = (p or "").strip() if isinstance(p, str) else ""
        if p and p not in seen:
            seen.append(p)
    return ", ".join(seen) or None


# ------------------------------------------------------------------ Rippling

def _rippling_loc(locs) -> tuple[str | None, bool]:
    names, remote = [], False
    for x in locs or []:
        if not isinstance(x, dict):
            continue
        names.append(x.get("name") or _place(x.get("city"), x.get("state"), x.get("country")) or "")
        remote = remote or (x.get("workplaceType") or "").upper() == "REMOTE"
    return "; ".join(n for n in names if n) or None, remote


def parse_rippling(data, slug: str, name: str) -> list[RawJob] | None:
    if not isinstance(data, dict) or not isinstance(data.get("items"), list):
        return None
    items = data["items"]
    if (data.get("totalPages") or 1) > 1 or (data.get("totalItems") or 0) > len(items):
        log.info("rippling %s: %s of %s items on the first page — not a complete board", slug, len(items),
                 data.get("totalItems"))
        return None
    out: dict[str, RawJob] = {}
    for j in items:
        jid, title, url = j.get("id"), j.get("name"), j.get("url")
        if not (jid and title and url):
            continue
        loc, remote = _rippling_loc(j.get("locations"))
        if jid in out:                                  # one row per location: fold them into one role
            prev = out[jid]
            if loc and loc not in (prev.location or ""):
                prev.location = f"{prev.location}; {loc}" if prev.location else loc
            prev.remote = prev.remote or remote
            continue
        out[jid] = RawJob(company_name=name, title=title, url=url, source="rippling", location=loc,
                          remote=remote or looks_remote(loc, title), ats="rippling", ats_slug=slug,
                          extra={"ats_id": jid})
    return list(out.values())


def _rippling_pay(p) -> str | None:
    for r in p if isinstance(p, list) else [p] if isinstance(p, dict) else []:
        lo, hi, cur = r.get("rangeStart"), r.get("rangeEnd"), r.get("currency") or ""
        if lo or hi:
            freq = (r.get("frequency") or "").lower()
            return f"{cur} {int(lo or hi)}-{int(hi or lo)}" + (" per hour" if "hour" in freq else "")
    return None


def parse_rippling_detail(j, slug: str, name: str) -> RawJob | None:
    if not isinstance(j, dict) or not j.get("name") or not j.get("url"):
        return None
    desc = j.get("description")
    if isinstance(desc, dict):
        desc = " ".join(str(v) for v in desc.values() if v)
    loc, remote = _rippling_loc(j.get("workLocations"))
    return RawJob(company_name=j.get("companyName") or name, title=j["name"], url=j["url"], source="rippling",
                  location=loc, remote=remote or looks_remote(loc, j["name"]), description=html_to_text(desc) or None,
                  posted_at=parse_ts(j.get("createdOn")), salary_raw=_rippling_pay(j.get("payRangeDetails")),
                  ats="rippling", ats_slug=slug, extra={"ats_id": j.get("uuid")})


# ------------------------------------------------------------------ Gem

def parse_gem(data, slug: str, name: str) -> list[RawJob] | None:
    if not isinstance(data, list):
        return None
    out = []
    for j in data:
        if not isinstance(j, dict) or not j.get("title") or not j.get("absolute_url"):
            continue
        loc = (j.get("location") or {}).get("name") if isinstance(j.get("location"), dict) else j.get("location")
        remote = (j.get("location_type") or "").lower() == "remote"
        text = j.get("content_plain") or html_to_text(j.get("content"))
        out.append(RawJob(company_name=name, title=j["title"], url=j["absolute_url"], source="gem", location=loc,
                          remote=remote or looks_remote(loc, j["title"]), description=text or None,
                          posted_at=parse_ts(j.get("first_published_at") or j.get("created_at")),
                          ats="gem", ats_slug=slug, extra={"ats_id": j.get("id")}))
    return out


# ------------------------------------------------------------------ Pinpoint

def parse_pinpoint(data, slug: str, name: str) -> list[RawJob] | None:
    rows = data.get("data") if isinstance(data, dict) else data
    if not isinstance(rows, list):
        return None
    out = []
    for j in rows:
        if not isinstance(j, dict):
            continue
        title = j.get("title")
        url = j.get("url") or (f"https://{slug}.pinpointhq.com/postings/{j['id']}" if j.get("id") else None)
        if not (title and url):
            continue
        loc = j.get("location")
        if isinstance(loc, dict):
            loc = loc.get("name") or _place(loc.get("city"), loc.get("province"), loc.get("country"))
        wp = (j.get("workplace_type") or j.get("workplace_type_text") or "").lower()
        comp = j.get("compensation") or ""
        if not comp and (j.get("compensation_minimum") or j.get("compensation_maximum")):
            comp = f"{j.get('compensation_currency') or ''} {j.get('compensation_minimum') or ''}-" \
                   f"{j.get('compensation_maximum') or ''}".strip()
        out.append(RawJob(company_name=name, title=title, url=url, source="pinpoint", location=loc,
                          remote="remote" in wp or looks_remote(loc, title),
                          description=html_to_text(j.get("description") or j.get("content")) or None,
                          salary_raw=comp or None, ats="pinpoint", ats_slug=slug, extra={"ats_id": j.get("id")}))
    return out


# ------------------------------------------------------------------ Personio (XML)

def _txt(el, tag: str) -> str | None:
    x = el.find(tag)
    return (x.text or "").strip() if x is not None and x.text else None


def parse_personio(text, slug: str, name: str) -> list[RawJob] | None:
    if not isinstance(text, str) or "<workzag-jobs" not in text:
        return None
    try:
        root = ET.fromstring(text.encode())
    except ET.ParseError:
        return None
    out = []
    for p in root.findall("position"):
        jid, title = _txt(p, "id"), _txt(p, "name")
        if not (jid and title):
            continue
        offices = [_txt(p, "office")] + [(o.text or "").strip() for o in p.findall("additionalOffices/office")]
        loc = _place(*offices)
        desc = _txt(p, "jobDescriptionCombined")
        if not desc:
            desc = " ".join((_txt(d, "value") or "") for d in p.findall("jobDescriptions/jobDescription"))
        years = _txt(p, "yearsOfExperience")
        sal = p.find("salaryInformation")
        salary = None
        if sal is not None and (_txt(sal, "min") or _txt(sal, "max")):
            lo, hi = _txt(sal, "min"), _txt(sal, "max")
            salary = f"{_txt(sal, 'currencyCode') or ''} {int(float(lo or hi))}-{int(float(hi or lo))}".strip()
            if (_txt(sal, "type") or "").lower() == "monthly":
                salary += " per month"
        text_out = html_to_text(desc) or ""
        if years:
            text_out = f"{text_out}\nExperience: {years} years".strip()
        out.append(RawJob(company_name=name, title=unescape(title), url=_txt(p, "applyUrl")
                          or f"https://{slug}.jobs.personio.de/job/{jid}", source="personio", location=loc,
                          remote=looks_remote(loc, title), description=text_out or None,
                          posted_at=parse_ts(_txt(p, "createdAt")), salary_raw=salary, ats="personio", ats_slug=slug,
                          extra={"ats_id": jid, "seniority": _txt(p, "seniority")}))
    return out


# ------------------------------------------------------------------ Teamtailor (RSS)

_TT = "{https://teamtailor.com/locations}"


def parse_teamtailor(text, slug: str, name: str) -> list[RawJob] | None:
    if not isinstance(text, str) or "<rss" not in text[:400]:
        return None
    try:
        root = ET.fromstring(text.encode())
    except ET.ParseError:
        return None
    out = []
    for it in root.iter("item"):
        title, link = _txt(it, "title"), _txt(it, "link")
        if not (title and link):
            continue
        locs = [_place(_txt(loc, f"{_TT}city") or _txt(loc, f"{_TT}name"), _txt(loc, f"{_TT}country"))
                for loc in it.findall(f"{_TT}locations/{_TT}location")]
        loc = "; ".join(x for x in locs if x) or None
        remote_status = (_txt(it, "remoteStatus") or "").lower()
        if remote_status in ("fully", "remote", "fully_remote"):
            loc = f"Remote{' — ' + loc if loc else ''}"
        out.append(RawJob(company_name=name, title=title, url=link, source="teamtailor", location=loc,
                          remote=remote_status in ("fully", "remote", "fully_remote") or looks_remote(loc, title),
                          description=html_to_text(unescape(_txt(it, "description") or "")) or None,
                          posted_at=parse_ts(_txt(it, "pubDate")), ats="teamtailor", ats_slug=slug,
                          extra={"ats_id": _txt(it, "guid")}))
    return out


PARSERS = {"rippling": parse_rippling, "gem": parse_gem, "pinpoint": parse_pinpoint, "personio": parse_personio,
           "teamtailor": parse_teamtailor}
DETAIL_PARSERS = {"rippling": parse_rippling_detail}


# ------------------------------------------------------------------ Workday (curated tenants)

_WD = re.compile(r"https?://(?P<tenant>[\w-]+)\.(?P<wd>wd\d+)\.myworkdayjobs\.com/(?:[a-z]{2}-[A-Z]{2}/)?(?P<site>[\w-]+)")
WORKDAY_TENANTS: list[str] = list(((CONFIG.get("sources") or {}).get("workday_tenants")) or [])
WORKDAY_MAX = 2000


def workday_parts(careers_url: str) -> tuple[str, str, str] | None:
    """('tenant', 'wd5', 'site') from a careers URL like https://acme.wd5.myworkdayjobs.com/en-US/External."""
    m = _WD.match(careers_url or "")
    return (m["tenant"], m["wd"], m["site"]) if m else None


async def fetch_workday(http, careers_url: str, name: str, search: str = "software") -> list[RawJob] | None:
    """Every posting a curated Workday tenant lists for `search`, 20 a page up to WORKDAY_MAX. None when a
    page fails: a partial pass must not close roles."""
    parts = workday_parts(careers_url)
    if not parts:
        return None
    tenant, wd, site = parts
    base = f"https://{tenant}.{wd}.myworkdayjobs.com"
    api = f"{base}/wday/cxs/{tenant}/{site}/jobs"
    out, offset, total = [], 0, None
    while offset < WORKDAY_MAX:
        try:
            r = await http.post(api, json={"appliedFacets": {}, "limit": 20, "offset": offset, "searchText": search},
                                headers={"Accept": "application/json", "Content-Type": "application/json"})
        except Exception as e:  # noqa: BLE001
            log.info("workday %s: %s", tenant, e)
            return None
        if r.status_code != 200:
            return None
        data = r.json()
        total = data.get("total") if total is None else total
        posts = data.get("jobPostings") or []
        for j in posts:
            path = j.get("externalPath")
            if not (j.get("title") and path):
                continue
            loc = j.get("locationsText")
            out.append(RawJob(company_name=name, title=j["title"], url=f"{base}/{site}{path}", source="workday",
                              location=loc, remote=looks_remote(loc, j["title"]), ats="workday",
                              ats_slug=f"{tenant}/{wd}/{site}", extra={"posted_on": j.get("postedOn")}))
        offset += 20
        if not posts or (total is not None and offset >= total):
            break
    return out


__all__ = ["DETAIL", "DETAIL_PARSERS", "PARSERS", "TEXT", "URLS", "WORKDAY_TENANTS", "fetch_workday", "parse_gem",
           "parse_personio", "parse_pinpoint", "parse_rippling", "parse_rippling_detail", "parse_teamtailor",
           "workday_parts"]
