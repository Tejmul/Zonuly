"""People named in the company's own "Who is hiring" post on Hacker News (P10.4 source 10, 2026-12-07).

The post text is already stored (job.source = hn). Whoever wrote it asked to be contacted, so a name the post gives
("Recruiter: …", "email Jane at jane@…", a "— Jane Doe, CTO" sign-off) and an address it publishes are kept, with
the HN item as the proof (evidence ``hn``, 0.6). The poster's HN login and "about" text rarely carry a real name
(checked on 12 posts, 2026-12-07) and are not used to make one up. No network.
"""

from __future__ import annotations

import re

from sqlmodel import col, select

from jobhunter.contacts import ats_people
from jobhunter.contacts.people_store import Found, Signal, save
from jobhunter.db import Company, Job, get_session, init_db

_NAME = r"([A-Z][a-zA-Z'’\-]+(?:[ \t]+[A-Z][a-zA-Z'’\-]+){1,2})"
_EMAIL_NAME = re.compile(r"\b(?i:email|e-mail|contact|ping|reach out to|write to|message)\s+" + _NAME
                         + r"\s*(?:\(|at|:|via|on)\s*([\w.+\-]+@[\w\-]+(?:\.[\w\-]+)+)")
_SIGNOFF = re.compile(r"(?:^|\n)\s*[—–-]{1,2}\s*" + _NAME + r"\s*,\s*(?i:((?:co-?)?founder|ceo|cto|head of [\w ]+|"
                      r"engineering manager|vp [\w ]+|recruiter))\b")


def people_in(text: str | None) -> list[dict]:
    """Names (with a role or an address) and addresses one post gives (pure)."""
    t = (text or "").replace("\xa0", " ")
    out = list(ats_people.people_in(t))
    for m in _EMAIL_NAME.finditer(t):
        out.append({"name": m.group(1).strip(), "role": None, "email": m.group(2).rstrip(".").lower()})
    for m in _SIGNOFF.finditer(t):
        role = m.group(2).strip()
        out.append({"name": m.group(1).strip(), "role": role.upper() if len(role) <= 3 else role.title()})
    seen, uniq = {}, []
    for p in out:
        k = (p.get("name") or p.get("email") or "").lower()
        if k in seen:
            seen[k].update({x: v for x, v in p.items() if v and not seen[k].get(x)})
        elif k:
            seen[k] = dict(p)
            uniq.append(seen[k])
    # an address alone is kept only when no named entry already carries it
    named = {p.get("email") for p in uniq if p.get("name")}
    return [p for p in uniq if p.get("name") or p.get("email") not in named]


def found_for(item_url: str, company_name: str, hit: dict) -> Found:
    who = hit.get("name")
    return Found(
        name=who, source="hn", channel="hn", url=item_url, role=hit.get("role"),
        email=hit.get("email"), email_source="page" if hit.get("email") else None,
        email_proof_url=item_url if hit.get("email") else None,
        email_evidence=f"published in {company_name}'s HN hiring post {item_url}" if hit.get("email") else None,
        name_source="page" if who else None, published_at=item_url if hit.get("email") else None,
        public_mention=f"{who}, {hit.get('role') or 'contact'} at {company_name}, named in {company_name}'s "
                       f"Hacker News hiring post {item_url}" if who else None,
        signals=[Signal("hn", "public_record", item_url, f"named in the HN hiring post: {who or hit.get('email')}")])


def find(company_id: int) -> dict:
    init_db()
    with get_session() as s:
        c = s.get(Company, company_id)
        if c is None:
            return {"error": f"no company {company_id}"}
        name = c.name
        posts = s.exec(select(Job.url, Job.description).where(
            Job.company_id == company_id, Job.source == "hn", col(Job.closed_at).is_(None),
            col(Job.description).is_not(None))).all()
    found = [found_for(url, name, h) for url, d in posts for h in people_in(d)]
    res = save(company_id, found) if found else {"added": 0, "refreshed": 0}
    return {"company": name, "kind": "hn", "posts": len(posts), "found": len(found), "calls": 0, **res}


__all__ = ["find", "found_for", "people_in"]
