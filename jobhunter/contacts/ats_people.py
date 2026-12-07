"""People named on the company's own live postings (P10.4 source 1, 2026-12-07, system docs/P10-PEOPLE-BRIEF-2026-12.md).

No network: it reads the descriptions the board polls already stored. A posting that says "Recruiter: Dina Hussain"
or "Hiring Manager: Parinitha Kotrakere Ramesh" names the most relevant person for that role; one that says "send
your resume to someone@company.com" publishes an address. Evidence ``ats`` counts while the posting is open
(evidence.recompute checks the URL against open jobs). Shared inboxes (jobs@, hr@, careers@) are a company contact,
never a referrer, and are not added. A posting on an aggregator (Wellfound, WWR, HN) is a public mention, not the
company's own page.
"""

from __future__ import annotations

import re

from sqlmodel import col, select

from jobhunter.contacts.people_store import Found, Signal, save
from jobhunter.db import Company, Job, get_session, init_db

#: postings served by the company's own ATS board — the company's own words
FIRST_PARTY = {"greenhouse", "ashby", "lever", "workable", "smartrecruiters", "recruitee", "gem", "careers",
               "personio", "breezy", "teamtailor", "workday", "jobvite", "rippling", "bamboohr"}

_NAME = r"([A-Z][a-zA-Z'’\-]+(?:[ \t]+[A-Z][a-zA-Z'’\-]+){1,3})"
_LABELLED = re.compile(
    r"\b(Recruiter|Recruiting (?:Partner|Lead|Contact)|Talent (?:Partner|Acquisition Partner)|Hiring Manager|"
    r"Hiring Contact|Point of Contact)[ \t]*[:\-–—][ \t]*" + _NAME)
_SENTENCE = re.compile(r"\b(?:[Yy]our|[Tt]he) ([Rr]ecruiter|[Hh]iring [Mm]anager)(?: for this (?:role|position))? (?:is|will be) "
                       + _NAME)
_ADDR = re.compile(r"\b(?:send|email|e-mail|mail)\s+(?:your\s+|us\s+your\s+)?(?:resume|cv|application|portfolio)s?"
                   r"\s+(?:directly\s+)?to\s+([\w.+\-]+@[\w\-]+(?:\.[\w\-]+)+)", re.I)
_ROLE = {"recruiter": "Recruiter", "hiring manager": "Hiring Manager"}


def people_in(description: str | None) -> list[dict]:
    """[{name, role} | {email}] named in one posting's text (pure)."""
    text = (description or "").replace("\xa0", " ")
    out: list[dict] = []
    for m in _LABELLED.finditer(text):
        out.append({"name": m.group(2).strip(), "role": m.group(1).title()})
    for m in _SENTENCE.finditer(text):
        out.append({"name": m.group(2).strip(), "role": _ROLE[m.group(1).lower()]})
    for m in _ADDR.finditer(text):
        out.append({"email": m.group(1).rstrip(".").lower()})
    seen, uniq = set(), []
    for p in out:
        k = (p.get("name") or p.get("email") or "").lower()
        if k and k not in seen:
            seen.add(k)
            uniq.append(p)
    return uniq


def found_for(job_url: str, source: str | None, company_name: str, hit: dict) -> Found:
    """The Found for one name or address on one posting."""
    own = (source or "").lower() in FIRST_PARTY
    sig = [Signal("ats", "first_party_page" if own else "public_record", job_url,
                  (f"{hit.get('role')}: {hit.get('name')}" if hit.get("name") else f"resumes to {hit.get('email')}"))]
    mention = (f"{hit['name']}, {hit['role']} at {company_name}, named on {company_name}'s posting {job_url}"
               if hit.get("name") else None)
    return Found(name=hit.get("name"), source="ats", channel="ats", url=job_url, role=hit.get("role"),
                 email=hit.get("email"), email_source="page" if hit.get("email") else None,
                 email_proof_url=job_url if hit.get("email") else None,
                 email_evidence=f"published on the job posting {job_url}" if hit.get("email") else None,
                 name_source="page" if hit.get("name") else None,
                 team_page=job_url if (own and hit.get("name")) else None,
                 public_mention=None if own else mention, published_at=job_url if hit.get("email") else None,
                 signals=sig)


def find(company_id: int) -> dict:
    """Everyone this company's open postings name. Returns the store's counts plus found / postings read."""
    init_db()
    with get_session() as s:
        c = s.get(Company, company_id)
        if c is None:
            return {"error": f"no company {company_id}"}
        name = c.name
        jobs = s.exec(select(Job.url, Job.source, Job.description).where(
            Job.company_id == company_id, col(Job.closed_at).is_(None), col(Job.description).is_not(None),
            Job.source != "hn")).all()       # an HN post is hn_people's (evidence hn, not ats)
    people: list[Found] = []
    for url, source, desc in jobs:
        for hit in people_in(desc):
            people.append(found_for(url, source, name, hit))
    res = save(company_id, people) if people else {"added": 0, "refreshed": 0, "addresses": 0}
    return {"company": name, "kind": "ats", "postings": len(jobs), "found": len(people), "calls": 0, **res}


__all__ = ["FIRST_PARTY", "find", "found_for", "people_in"]
