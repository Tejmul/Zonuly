"""People whose own Bluesky bio says they work at the company (P10.4 source 7, 2026-12-07). Logged out only (§13: no
app password): ``GET public.api.bsky.app/xrpc/app.bsky.actor.searchActors?q=<company>``.

A hit counts only when the bio names THIS company in the person's own words ("Engineer at @Razorpay") and not as a
past job ("formerly @razorpay") — the same exact-name test as a GitHub profile search, so a namesake is not taken.
Evidence ``bsky`` (0.6). A custom-domain handle (``www.tasdikrahman.com``) is their personal site, kept as an
identity key for the personal-sites source. Bluesky profiles carry no location: city-locked companies skip it.
At most one request a second.
"""

from __future__ import annotations

from jobhunter.contacts import github_people as gp
from jobhunter.contacts.people_store import Found, Gap, Signal, city_lock, get_json, save
from jobhunter.db import Company, get_session, init_db

API = "https://public.api.bsky.app/xrpc"


def person(actor: dict, *, company_name: str, domain: str | None) -> Found | None:
    """The Found for one search hit, or None when the bio does not place them at this company now (pure)."""
    bio = (actor.get("description") or "").strip()
    name = (actor.get("displayName") or "").strip()
    handle = actor.get("handle") or ""
    if not bio or not name:
        return None
    claim = gp.employer_of({"company": None, "bio": bio}, company_name, domain)
    if not claim or not gp.names_exactly(claim, company_name, domain, None):
        return None
    if gp.names_the_company(name, company_name, domain):
        return None                         # the company's own account
    url = f"https://bsky.app/profile/{handle}"
    site = None if handle.endswith(".bsky.social") else f"https://{handle.removeprefix('www.')}"
    return Found(name=name, source="bsky", channel="bluesky", url=url, bio=bio[:300], bsky_did=actor.get("did"),
                 site_url=site, name_source="bsky-profile", employer_claim=claim,
                 signals=[Signal("bsky", "official_api", url, f"Bluesky bio: {claim}"[:300])])


def find(company_id: int, gap: Gap | None = None) -> dict:
    init_db()
    gap = gap or Gap(1.0)
    with get_session() as s:
        c = s.get(Company, company_id)
        if c is None:
            return {"error": f"no company {company_id}"}
        name, domain, site, cities = c.name, c.domain, c.website, city_lock(c)
    if cities:
        return {"company": name, "kind": "bsky", "skipped": "city-locked: Bluesky profiles carry no location", "calls": 0}
    if not gp.searchable(name, site, domain):
        return {"company": name, "kind": "bsky", "skipped": "no website to tell the company apart", "calls": 0}
    data = get_json(f"{API}/app.bsky.actor.searchActors", gap, "bsky", q=name, limit=50) or {}
    found = [f for a in (data.get("actors") or []) if (f := person(a, company_name=name, domain=domain))]
    res = save(company_id, found) if found else {"added": 0, "refreshed": 0}
    return {"company": name, "kind": "bsky", "hits": len(data.get("actors") or []), "found": len(found), "calls": 1,
            **res}


__all__ = ["find", "person"]
