"""Authors who publish from the company (P10.4 source 8, 2026-12-07) — for AI and research companies.

``GET api.openalex.org/institutions?search=<company>&filter=type:company`` — the institution is the company's only
when its ``homepage_url`` is on the company's own domain ("Cohere (Canada)" at cohere.com, not "Cohere Consulting").
Then ``GET /authors?filter=last_known_institutions.id:<id>`` — an author counts only when their affiliation with that
institution includes this year or last year (evidence ``openalex``, 0.6). Free, no key needed, at most 5 requests a
second; no contact address is sent. OpenAlex places people by institution, not city: city-locked companies skip it.
"""

from __future__ import annotations

from jobhunter.contacts import github_miner as gm
from jobhunter.contacts.people_store import Found, Gap, Signal, city_lock, get_json, save
from jobhunter.db import Company, get_session, init_db, utcnow

API = "https://api.openalex.org"


def pick_institution(results: list[dict], domain: str | None, website: str | None) -> dict | None:
    """The institution whose homepage is on the company's domain (pure)."""
    host = (domain or gm._host(website)).lower().removeprefix("www.")
    if not host:
        return None
    for r in results:
        h = gm._host(r.get("homepage_url")).lower().removeprefix("www.")
        # the same domain, or one inside the other (careers.certara.com / certara.com); never just the same label
        # under another ending — hatch.co is not hatch.com
        if h and (h == host or h.endswith("." + host) or host.endswith("." + h)):
            return r
    return None


def recent_years(author: dict, inst_id: str) -> list[int]:
    for af in author.get("affiliations") or []:
        if (af.get("institution") or {}).get("id") == inst_id:
            return sorted(af.get("years") or [], reverse=True)
    return []


def people(authors: list[dict], *, inst: dict, company_name: str, year: int | None = None) -> list[Found]:
    year = year or utcnow().year
    out = []
    for a in authors:
        yrs = recent_years(a, inst["id"])
        if not yrs or yrs[0] < year - 1:
            continue                        # published from there, but not lately
        name = (a.get("display_name") or "").strip()
        url = a.get("id") or ""
        if not name or not url:
            continue
        out.append(Found(
            name=name, source="openalex", channel="openalex", url=url, role="Researcher", name_source="openalex",
            public_mention=f"{name}, author affiliated with {company_name} ({inst.get('display_name')}) in {yrs[0]} "
                           f"— OpenAlex {url}",
            signals=[Signal("openalex", "official_api", url,
                            f"affiliated with {inst.get('display_name')} in {yrs[0]}")]))
    return out


def find(company_id: int, gap: Gap | None = None) -> dict:
    init_db()
    gap = gap or Gap(0.2)
    with get_session() as s:
        c = s.get(Company, company_id)
        if c is None:
            return {"error": f"no company {company_id}"}
        name, domain, site, cities = c.name, c.domain, c.website, city_lock(c)
    if cities:
        return {"company": name, "kind": "openalex", "skipped": "city-locked: OpenAlex has no city", "calls": 0}
    if not (domain or site):
        return {"company": name, "kind": "openalex", "skipped": "no domain to match an institution", "calls": 0}
    data = get_json(f"{API}/institutions", gap, "oa", search=name, filter="type:company") or {}
    inst = pick_institution(data.get("results") or [], domain, site)
    if not inst:
        return {"company": name, "kind": "openalex", "found": 0, "calls": 1, "institution": None}
    iid = inst["id"].rsplit("/", 1)[-1]
    au = get_json(f"{API}/authors", gap, "oa", filter=f"last_known_institutions.id:{iid}", **{"per-page": 100}) or {}
    found = people(au.get("results") or [], inst=inst, company_name=name)
    res = save(company_id, found) if found else {"added": 0, "refreshed": 0}
    return {"company": name, "kind": "openalex", "institution": inst.get("display_name"), "found": len(found),
            "calls": 2, **res}


__all__ = ["find", "people", "pick_institution", "recent_years"]
