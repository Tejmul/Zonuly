"""Public job pages for search engines and AI search (2026-12-11, his ask: "if someone is looking for a job, searching
for the best job portal … ZoNuLy should appear at the top of job search and AI search too"; his choice "Public job
pages"). Everything else on the site stays behind sign-in.

What is public: an open role that the pipeline would offer — not senior, not judged "not for a fresher", not judged
not eligible at any level — with its title, company, location, how it is remote, its pay where the posting states it,
the posting text and the link to apply. Never a person, a referrer, an address, a score's private reasons or a note.

Browse pages group the roles the way people search for them (remote from India, visa sponsorship, a country, an
internship, a kind of role). Every role page carries Google's JobPosting structured data (`json_ld`), built from the
posting only: nothing is invented, so a field the posting does not state is left out. The one exception is
validThrough, which is the listing's own horizon (VALID_DAYS after the board last listed the role), not a claim about
the employer's deadline.

Layering: api level (db, normalize-level helpers remote_policy and visa_route); the api serves it.
"""

from __future__ import annotations

import re
import threading
import time
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Callable

from sqlalchemy import func
from sqlmodel import col, select

from jobhunter.db import Company, Job, get_session

#: a computed view of every public role, kept this long (the public instance's rows change every few minutes at most)
TTL_S = 300
_memo: dict = {"at": 0.0, "rows": None}

_ISO = {"germany": "DE", "uk": "GB", "us": "US", "netherlands": "NL", "canada": "CA", "india": "IN"}
_COUNTRY_NAME = {"germany": "Germany", "uk": "the UK", "us": "the US", "netherlands": "the Netherlands",
                 "canada": "Canada"}


#: a role whose posting text is shorter than this has no public page: a title alone is a thin page to a search engine,
#: and Google for Jobs needs the posting
MIN_TEXT = 200


def public_filter(stmt):
    """The roles that may have a public page."""
    return (stmt.where(col(Job.closed_at).is_(None))
            .where(func.length(Job.description) >= MIN_TEXT)
            .where((col(Job.is_senior).is_(None)) | (col(Job.is_senior) == False))  # noqa: E712
            .where((col(Job.fresher).is_(None)) | (col(Job.fresher) != "not_fresher"))
            .where((col(Job.eligibility_level).is_(None)) | (col(Job.eligibility_level) != "not_eligible")))


def slugify(text: str) -> str:
    return re.sub(r"-{2,}", "-", re.sub(r"[^a-z0-9]+", "-", (text or "").lower())).strip("-")


def slug(job_id: int, title: str | None, company: str | None) -> str:
    """`27454-backend-engineer-at-kraken`: the id leads, so a changed title never breaks a link."""
    words = slugify(f"{title or 'role'} at {company or ''}")[:80].rstrip("-")
    return f"{job_id}-{words}" if words else str(job_id)


# ------------------------------------------------------------------ what each role is, for browsing


@dataclass
class Row:
    id: int
    title: str
    company: str
    company_id: int | None
    location: str | None
    remote_india: bool
    office_india: bool
    country: str | None
    visa: str | None          # the posting's or the country's route, one line
    internship: bool
    level: str | None         # fresher | early_career | None
    pay: str | None
    posted: datetime | None
    seen: datetime | None
    last_seen: datetime | None = None     # the last time its board still listed it

    @property
    def when(self) -> datetime | None:
        return self.posted or self.seen


_ROLE = {
    "ai": re.compile(r"\b(ai|a\.i\.|ml|machine learning|llm|genai|gen ai|deep learning|nlp|computer vision|"
                     r"data scien\w*|applied scien\w*|mlops)\b", re.I),
    "backend": re.compile(r"\b(back[- ]?end|backend|api engineer|server[- ]side)\b", re.I),
    "frontend": re.compile(r"\b(front[- ]?end|frontend|ui engineer|react|web developer)\b", re.I),
    "fullstack": re.compile(r"\bfull[- ]?stack\b", re.I),
    "devops": re.compile(r"\b(devops|dev ops|sre|site reliability|cloud|infrastructure|platform engineer)\b", re.I),
    "data": re.compile(r"\b(data engineer\w*|analytics engineer|data platform|etl)\b", re.I),
    "mobile": re.compile(r"\b(android|ios|mobile|flutter|react native)\b", re.I),
    "software": re.compile(r"\b(software|sde|swe|developer|programmer|engineer)\b", re.I),
}


@dataclass(frozen=True)
class Category:
    slug: str
    title: str          # the page's heading and <title>
    blurb: str          # its meta description
    test: Callable[[Row], bool]


CATEGORIES: tuple[Category, ...] = (
    Category("remote-jobs-india", "Remote software jobs you can do from India",
             "Remote engineering roles open to applicants in India: worldwide-remote and remote-from-India postings, "
             "each read from the company's own job board.", lambda r: r.remote_india),
    Category("visa-sponsorship-jobs", "Software jobs with visa sponsorship",
             "Engineering roles abroad with a real visa route: the posting offers sponsorship, or the role is in "
             "Germany (EU Blue Card) or at a company on its country's public sponsor list.", lambda r: bool(r.visa)),
    Category("fresher-jobs", "Fresher software jobs",
             "Entry-level engineering roles for new graduates: SDE-1, graduate and junior roles, read from company "
             "job boards and checked for experience requirements.", lambda r: r.level == "fresher"),
    Category("entry-level-jobs", "Early-career software jobs (0–2 years)",
             "Engineering roles for the first two years of a career, read from company job boards.",
             lambda r: r.level in ("fresher", "early_career")),
    Category("internships", "Software engineering internships",
             "Paid engineering internships, many with a full-time offer at the end, read from company job boards.",
             lambda r: r.internship),
    Category("jobs-in-india", "Software jobs in India (office and hybrid)",
             "Engineering roles in Indian offices — Bengaluru, Hyderabad and more — read from company job boards.",
             lambda r: r.office_india),
    Category("jobs-in-germany", "Software jobs in Germany",
             "Engineering roles in Germany, where a non-EU engineer can move on an EU Blue Card.",
             lambda r: r.country == "germany"),
    Category("jobs-in-uk", "Software jobs in the UK", "Engineering roles in the United Kingdom.",
             lambda r: r.country == "uk"),
    Category("jobs-in-netherlands", "Software jobs in the Netherlands", "Engineering roles in the Netherlands.",
             lambda r: r.country == "netherlands"),
    Category("jobs-in-canada", "Software jobs in Canada", "Engineering roles in Canada.",
             lambda r: r.country == "canada"),
    Category("jobs-in-usa", "Software jobs in the US", "Engineering roles in the United States.",
             lambda r: r.country == "us"),
    Category("ai-ml-engineer-jobs", "AI and machine learning engineer jobs",
             "AI, ML, LLM and data-science engineering roles at funded companies, read from their job boards.",
             lambda r: bool(_ROLE["ai"].search(r.title))),
    Category("backend-developer-jobs", "Backend developer jobs", "Backend and API engineering roles.",
             lambda r: bool(_ROLE["backend"].search(r.title))),
    Category("frontend-developer-jobs", "Frontend developer jobs", "Frontend, React and web engineering roles.",
             lambda r: bool(_ROLE["frontend"].search(r.title))),
    Category("full-stack-developer-jobs", "Full-stack developer jobs", "Full-stack engineering roles.",
             lambda r: bool(_ROLE["fullstack"].search(r.title))),
    Category("devops-cloud-jobs", "DevOps, SRE and cloud jobs", "DevOps, site reliability, cloud and platform roles.",
             lambda r: bool(_ROLE["devops"].search(r.title))),
    Category("data-engineer-jobs", "Data engineer jobs", "Data and analytics engineering roles.",
             lambda r: bool(_ROLE["data"].search(r.title))),
    Category("mobile-developer-jobs", "Mobile developer jobs", "Android, iOS and cross-platform mobile roles.",
             lambda r: bool(_ROLE["mobile"].search(r.title))),
)
BY_SLUG = {c.slug: c for c in CATEGORIES}


def pay_text(job: Job) -> str | None:
    """The pay the posting states, as a reader says it; None when it states none."""
    if job.pay_min_usd or job.pay_max_usd:
        lo, hi = job.pay_min_usd, job.pay_max_usd
        k = (lambda v: f"${round(v / 1000)}k")
        return f"{k(lo)}–{k(hi)} a year" if lo and hi and hi != lo else f"{k(lo or hi)} a year"
    if job.salary_min_lpa or job.salary_max_lpa:
        lo, hi = job.salary_min_lpa, job.salary_max_lpa
        f = (lambda v: f"{v:g}")
        return f"₹{f(lo)}–{f(hi)} LPA" if lo and hi and hi != lo else f"₹{f(lo or hi)} LPA"
    if job.stipend_inr_month:
        return f"₹{job.stipend_inr_month:,.0f} a month (stipend)"
    return None


def _row(job: Job) -> Row:
    from jobhunter import remote_policy, visa_route

    pol = remote_policy.classify(job.location, job.description)
    remote_india = remote_policy.is_remote(job.location, job.description, pol)
    route = visa_route.of_job(job, pol)
    return Row(id=job.id, title=job.title or "", company=job.company_name or "", company_id=job.company_id,
               location=job.location, remote_india=remote_india,
               office_india=pol.label == remote_policy.INDIA_EXPLICIT and not remote_india,
               country=visa_route.country_of(job.location), visa=route.why if route else None,
               internship=bool(job.is_internship), level=job.eligibility_level or (
                   "fresher" if job.fresher == "fresher" else None),
               pay=pay_text(job), posted=job.posted_at, seen=job.first_seen_at, last_seen=job.last_seen_at)


def rows() -> list[Row]:
    """Every public role, newest first. Computed once (~5 s: every posting is read for how it is remote and its visa
    route); after TTL_S the old list is served while a new one is computed beside it."""
    if _memo["rows"] is not None:
        if time.monotonic() - _memo["at"] >= TTL_S and not _memo.get("busy"):
            _memo["busy"] = True
            threading.Thread(target=_refresh, daemon=True).start()
        return _memo["rows"]
    return _compute()


def _refresh() -> None:
    try:
        _compute()
    finally:
        _memo["busy"] = False


def _compute() -> list[Row]:
    with get_session() as s:
        jobs = s.exec(public_filter(select(Job))).all()
        out = []
        for j in jobs:
            try:
                out.append(_row(j))
            except Exception:  # noqa: BLE001 — one odd posting must not take the public pages down
                continue
    out.sort(key=lambda r: (r.when or datetime.min, r.id), reverse=True)
    _memo.update(at=time.monotonic(), rows=out)
    return out


def card(r: Row) -> dict:
    tags = [t for t, on in (("Remote from India", r.remote_india), ("Visa route", bool(r.visa)),
                            ("Internship", r.internship), ("Fresher", r.level == "fresher"),
                            ("Early career", r.level == "early_career"),
                            (f"In {_COUNTRY_NAME.get(r.country or '', '')}", r.country in _COUNTRY_NAME))
            if on]
    return {"id": r.id, "slug": slug(r.id, r.title, r.company), "title": r.title, "company": r.company,
            "location": r.location, "pay": r.pay, "tags": tags,
            "posted": r.when.date().isoformat() if r.when else None}


def categories() -> list[dict]:
    all_rows = rows()
    return [{"slug": c.slug, "title": c.title, "blurb": c.blurb, "count": sum(1 for r in all_rows if c.test(r))}
            for c in CATEGORIES]


def listing(cat: str | None = None, *, q: str | None = None, limit: int = 50, offset: int = 0) -> dict | None:
    """One browse page (cat) or every public role; None for an unknown category."""
    c = BY_SLUG.get(cat) if cat else None
    if cat and c is None:
        return None
    picked = [r for r in rows() if (c is None or c.test(r))]
    if q:
        words = [w for w in q.lower().split() if w]
        picked = [r for r in picked if all(w in f"{r.title} {r.company} {r.location or ''}".lower() for w in words)]
    return {"category": {"slug": c.slug, "title": c.title, "blurb": c.blurb} if c else None,
            "total": len(picked), "items": [card(r) for r in picked[offset:offset + limit]]}


def _iso_date(d: datetime | None) -> str | None:
    return d.replace(tzinfo=timezone.utc).date().isoformat() if d else None


def json_ld(job: Job, company: Company | None, r: Row) -> dict | None:
    """schema.org JobPosting, from the posting alone (Google for Jobs). The page adds its own url. None when the
    posting names neither a place nor a remote-from-India rule."""
    from html import escape

    text = (job.description or job.title or "").strip()
    desc = "".join(f"<p>{escape(p.strip())}</p>" for p in re.split(r"\n\s*\n", text) if p.strip())
    ld: dict = {
        "@context": "https://schema.org/", "@type": "JobPosting",
        "title": job.title, "description": desc or escape(job.title or ""),
        "datePosted": _iso_date(r.when),
        "validThrough": _valid_through(r),
        "employmentType": "INTERN" if job.is_internship else "FULL_TIME",
        "hiringOrganization": {"@type": "Organization", "name": job.company_name,
                               **({"sameAs": company.website} if company and company.website else {})},
        "directApply": False,
        "identifier": {"@type": "PropertyValue", "name": job.company_name, "value": str(job.id)},
    }
    if r.remote_india:
        ld["jobLocationType"] = "TELECOMMUTE"
        ld["applicantLocationRequirements"] = {"@type": "Country", "name": "India"}
    iso = _ISO.get(r.country or "") or ("IN" if r.office_india else None)
    if job.location and (iso or not r.remote_india):
        ld["jobLocation"] = {"@type": "Place", "address": {
            "@type": "PostalAddress", "addressLocality": job.location[:120], **({"addressCountry": iso} if iso else {})}}
    if "jobLocation" not in ld and "jobLocationType" not in ld:
        return None             # Google rejects a posting with neither: the page goes without it
    if job.pay_min_usd or job.pay_max_usd:
        ld["baseSalary"] = _salary("USD", job.pay_min_usd, job.pay_max_usd, "YEAR")
    elif job.salary_min_lpa or job.salary_max_lpa:
        lo, hi = (v * 100_000 if v else None for v in (job.salary_min_lpa, job.salary_max_lpa))
        ld["baseSalary"] = _salary("INR", lo, hi, "YEAR")
    elif job.stipend_inr_month:
        ld["baseSalary"] = _salary("INR", job.stipend_inr_month, None, "MONTH")
    return {k: v for k, v in ld.items() if v is not None}


#: 2026-12-11 (validThrough): postings rarely state a closing date. The listing's own horizon is used instead: this
#: many days after its board last listed it. Every poll that still finds it moves the date on; once the board drops
#: it the role closes, its page answers 404 and it leaves the sitemap — so a role is never shown past its close.
VALID_DAYS = 30


def _valid_through(r: Row) -> str | None:
    base = r.last_seen or r.seen or r.posted
    if base is None:
        return None
    return (base.replace(tzinfo=timezone.utc) + timedelta(days=VALID_DAYS)).isoformat(timespec="seconds")


def _salary(currency: str, lo, hi, unit: str) -> dict:
    value = {"@type": "QuantitativeValue", "unitText": unit}
    if lo and hi and hi != lo:
        value |= {"minValue": round(lo), "maxValue": round(hi)}
    else:
        value["value"] = round(lo or hi)
    return {"@type": "MonetaryAmount", "currency": currency, "value": value}


def detail(job_id: int) -> dict | None:
    """One public role: the card, the posting, the company line, related roles and its JobPosting data.
    None when the role is not public (closed, senior, not eligible) or does not exist."""
    with get_session() as s:
        job = s.exec(public_filter(select(Job)).where(Job.id == job_id)).first()
        if job is None:
            return None
        company = s.get(Company, job.company_id) if job.company_id else None
        r = _row(job)
        out = card(r) | {
            "description": job.description, "apply_url": job.url, "visa": r.visa,
            "company_info": {"name": job.company_name,
                             "website": company.website if company else None,
                             "about": company.description if company else None},
            "json_ld": json_ld(job, company, r),
        }
    same = [x for x in rows() if x.id != r.id and (x.company_id == r.company_id and r.company_id)][:5]
    if len(same) < 5:
        c = next((c for c in CATEGORIES if c.test(r)), None)
        same += [x for x in rows() if c and x.id != r.id and x not in same and c.test(x)][:5 - len(same)]
    out["related"] = [card(x) for x in same]
    out["categories"] = [{"slug": c.slug, "title": c.title} for c in CATEGORIES if c.test(r)]
    return out


def sitemap() -> dict:
    """Every public role (slug + last change) and every browse page that has roles, with the date of its newest
    role as its last change; `latest` is the newest role overall (the /jobs page's last change)."""
    all_rows = rows()
    cats = []
    for c in CATEGORIES:
        newest = next((r for r in all_rows if c.test(r)), None)      # rows are newest first
        if newest is not None:
            cats.append({"slug": c.slug, "lastmod": _iso_date(newest.when)})
    return {"jobs": [{"slug": slug(r.id, r.title, r.company), "lastmod": _iso_date(r.when)} for r in all_rows],
            "categories": cats, "latest": _iso_date(all_rows[0].when) if all_rows else None}


__all__ = ["CATEGORIES", "listing", "detail", "categories", "sitemap", "json_ld", "slug", "public_filter"]
