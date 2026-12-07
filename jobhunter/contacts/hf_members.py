"""Public members of the company's Hugging Face organization (P10.4 source 6, 2026-12-07).

``GET huggingface.co/api/quicksearch?q=<company>&type=org`` finds the org; it is the company's only when its name or
display name IS the company's name (decoration aside: "Sarvam AI" → sarvamai), never "contains", AND the org is
confirmed — Hugging Face verified it, or its description names the company's domain (``/overview``). Then
``GET /api/organizations/<org>/members`` — membership is approved by the org's admins, so a public member is tied to
the company (evidence ``hf``, 0.6: alone it is not enough for the CSV). No login, at most 2 requests a second.
HF profiles carry no location, so an India company's city-locked people search skips this source.
"""

from __future__ import annotations

from jobhunter import CONFIG
from jobhunter.contacts import github_miner as gm
from jobhunter.contacts.people_store import Found, Gap, Signal, city_lock, get_json, save
from jobhunter.db import Company, get_session, init_db

API = "https://huggingface.co/api"
MAX_MEMBERS = int(((CONFIG.get("people") or {}).get("hf") or {}).get("max_members", 60))


def pick_org(orgs: list[dict], company_name: str) -> str | None:
    """The org whose name or display name is the company's (pure)."""
    want = gm._norm(company_name)
    for o in orgs:
        if gm._norm(o.get("fullname")) == want or gm._norm(o.get("name")) == want:
            return o.get("name")
    return None


def confirmed(overview: dict | None, domain: str | None, website: str | None) -> bool:
    """The org is the company's: Hugging Face verified it (through an address at the company's domain), or its own
    description names the company's domain (pure). A same-named org is not enough — "Griffin" on HF is not
    griffin.com."""
    if not overview:
        return False
    if overview.get("isVerified"):
        return True
    host = (domain or gm._host(website)).lower().removeprefix("www.")
    return bool(host) and host in (overview.get("details") or "").lower()


def people(members: list[dict], *, org: str, company_name: str) -> list[Found]:
    out = []
    for m in members[:MAX_MEMBERS]:
        user, name = m.get("user"), (m.get("fullname") or "").strip()
        if not user or m.get("type") not in (None, "user") or not name or name.lower() == user.lower():
            continue                      # a login with no real name is not a person we can address
        url = f"https://huggingface.co/{user}"
        out.append(Found(
            name=name, source="hf", channel="huggingface", url=url, hf_user=user, name_source="hf-profile",
            public_mention=f"{name}, a public member of {company_name}'s Hugging Face organization "
                           f"huggingface.co/{org}",
            signals=[Signal("hf", "official_api", f"https://huggingface.co/{org}", f"public member of {org}")]))
    return out


def find(company_id: int, gap: Gap | None = None) -> dict:
    init_db()
    gap = gap or Gap(0.5)
    with get_session() as s:
        c = s.get(Company, company_id)
        if c is None:
            return {"error": f"no company {company_id}"}
        name, domain, website, cities = c.name, c.domain, c.website, city_lock(c)
        ident = bool(website or domain)
    if cities:
        return {"company": name, "kind": "hf", "skipped": "city-locked: HF profiles carry no location", "calls": 0}
    if not ident:
        return {"company": name, "kind": "hf", "skipped": "no website to tell the company apart", "calls": 0}
    data = get_json(f"{API}/quicksearch", gap, "hf", q=name, type="org") or {}
    org = pick_org(data.get("orgs") or [], name)
    if not org:
        return {"company": name, "kind": "hf", "found": 0, "calls": 1, "org": None}
    if not confirmed(get_json(f"{API}/organizations/{org}/overview", gap, "hf"), domain, website):
        return {"company": name, "kind": "hf", "found": 0, "calls": 2, "org": None,
                "unconfirmed_org": org}
    members = get_json(f"{API}/organizations/{org}/members", gap, "hf") or []
    found = people(members if isinstance(members, list) else [], org=org, company_name=name)
    res = save(company_id, found) if found else {"added": 0, "refreshed": 0}
    return {"company": name, "kind": "hf", "org": org, "members": len(members), "found": len(found), "calls": 3,
            **res}


__all__ = ["confirmed", "find", "people", "pick_org"]
