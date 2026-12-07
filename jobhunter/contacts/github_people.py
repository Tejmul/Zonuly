"""People at a company from GitHub's official API (P10.4 source 2, 2026-12-07, system docs/P10-PEOPLE-BRIEF-2026-12.md).

Three routes, all on the REST API with the token in ``.env`` (5,000 core calls an hour; search 30 a minute):

1. ``GET /orgs/{org}/public_members`` — a public member of the company's own org is there now (evidence
   ``github_org``).
2. ``GET /repos/{org}/{repo}/commits?since=<90 days>`` on the org's most recently pushed, non-fork repos — a recent
   commit (evidence ``github_commit``, fading over a year). A commit alone is not employment (outside contributors):
   it only adds to someone the org membership or their own profile already places at the company.
3. ``GET /search/users?q="<company>" in:bio type:user`` — then each hit's profile: kept only when the profile's own
   ``company`` field names the company and does not say "ex-" (evidence ``github_search``). For an India company the
   profile's location must be the company's city (2026-10-19, people search is city-locked).

A profile's public address is offered as found on GitHub (``email_source`` github, the profile as proof); the address
hooks decide. A commit's author address is never offered: it is an identity key only (P10.6). Pacing: core calls at
most one a second, searches at most ``people.github.search_per_min`` a minute; ``X-RateLimit-Remaining`` is honoured
through ``github_miner.calls_left``.
"""

from __future__ import annotations

import asyncio
import logging
import re
import time
from datetime import timedelta

import httpx

from jobhunter import CONFIG, guardrails
from jobhunter.contacts import github_miner as gm
from jobhunter.contacts.people_store import Found, Signal
from jobhunter.db import utcnow

log = logging.getLogger(__name__)

_C = (CONFIG.get("people") or {}).get("github") or {}
COMMIT_DAYS = int(_C.get("commit_days", 90))
REPOS = int(_C.get("repos", 3))
PROFILES = int(_C.get("profiles_per_company", 25))
SEARCH_HITS = int(_C.get("search_hits", 30))
CORE_GAP_S = float(_C.get("core_gap_s", 1.0))
SEARCH_PER_MIN = int(_C.get("search_per_min", 20))
MIN_REMAINING = int(_C.get("min_remaining", 200))


class Pacer:
    """Minimum gaps between calls: one a second on the core API, ``SEARCH_PER_MIN`` a minute on search."""

    def __init__(self, core_gap: float = CORE_GAP_S, search_gap: float | None = None):
        self.core_gap = core_gap
        self.search_gap = 60.0 / max(1, SEARCH_PER_MIN) if search_gap is None else search_gap
        self._last = {"core": 0.0, "search": 0.0}
        self.calls = {"core": 0, "search": 0}

    async def wait(self, kind: str = "core") -> None:
        gap = self.search_gap if kind == "search" else self.core_gap
        delay = self._last[kind] + gap - time.monotonic()
        if delay > 0:
            await asyncio.sleep(delay)
        self._last[kind] = time.monotonic()
        self.calls[kind] += 1


async def _get(http: httpx.AsyncClient, pace: Pacer, url: str, kind: str = "core", **params) -> object | None:
    await pace.wait(kind)
    return await gm.get_json(http, url, headers=gm.headers(), params=params or None)


_URL = re.compile(r"(?:https?://|www\.)\S+|\b[\w.-]+\.(?:com|io|ai|dev|org|net|co|app|me)/\S*", re.I)


def searchable(company_name: str, website: str | None, domain: str | None) -> bool:
    """The profile search runs only for a company with a website or a domain — one we can tell apart from a word."""
    return bool(website or domain)


_ORG_WORDS = set("""studio studios health team teams official inc llc ltd limited labs lab hq group global india chile usa
uk us hong kong canada europe emea apac dev developers development engineering careers jobs hr bot app the dr mr ms prof
company corp corporation technologies technology tech solutions systems software ai data cloud media consulting
foundation network digital services""".split())


def names_the_company(name: str | None, company_name: str, domain: str | None) -> bool:
    """A display name that is the company's own account ("Teladoc Health Chile", "Dr. Tabby"): with the company's
    words taken out, nothing that reads as a person's name is left. "Kevin Griffin" at Griffin is a person."""
    if not name or not guardrails.names_company(name, company_name, domain):
        return False
    co = {w.lower() for w in re.findall(r"[A-Za-z]+", company_name or "")}
    left = [w for w in re.findall(r"[A-Za-z]+", name) if w.lower() not in co and w.lower() not in _ORG_WORDS]
    return not left


def names_exactly(claim: str, company_name: str, domain: str | None, org: str | None) -> bool:
    """The claim names THIS company, not one that shares a word with it: a part of it ("@CartoDB", "Intern at
    Portnox", "Tabby.ai") is the company's name, its domain or its org — "Griffin Consulting, Inc." is not Griffin."""
    low = claim.lower()
    if domain and domain.lower() in low:
        return True
    want = {gm._norm(company_name), gm._norm(org) if org else ""} - {""}
    for part in re.split(r"@|\bat\b|[|,;/()·•]|\s[-–—]\s", claim, flags=re.I):
        part = re.sub(r"\b(inc|llc|ltd|limited|pvt|private|corp|corporation|gmbh|s\.?a)\b\.?", " ", part, flags=re.I)
        if gm._norm(part) in want:
            return True
        host = re.sub(r"^www\.", "", part.strip().lower())
        if "." in host and gm._norm(host.split(".")[0]) in want:
            return True                 # "Tabby.ai"
    return False


def employer_of(profile: dict, company_name: str, domain: str | None) -> str | None:
    """The profile's own words naming the company — its ``company`` field, else a bio "… @Company" / "… at Company"
    line — or None. A claim that says they used to ("ex-", "previously") is no claim."""
    # a link is not a claim: "Also at https://gitlab.com/garethtdavies" does not name a company called davies
    comp = _URL.sub(" ", profile.get("company") or "").strip()
    if comp and guardrails.employer_matches(comp, company_name, domain):
        return comp
    bio = _URL.sub(" ", profile.get("bio") or "").strip()
    if bio and not comp:
        for part in re.split(r"[|·•\n]|\.\s", bio):
            if re.search(r"(@|\bat\s)", part) and guardrails.employer_matches(part.strip(), company_name, domain):
                return part.strip()[:120]
    return None


def in_city(location: str | None, cities: list[str] | None) -> bool:
    """No city filter, or the profile's own location names one of the cities."""
    if not cities:
        return True
    loc = (location or "").lower()
    return bool(loc) and any(c.lower() in loc for c in cities)


async def recent_committers(http: httpx.AsyncClient, pace: Pacer, org: str, repo: str, since_days: int = COMMIT_DAYS
                            ) -> dict[str, dict]:
    """{login: {name, email (commit log — identity only), at, repo}} from one repo's commits inside ``since_days``."""
    since = (utcnow() - timedelta(days=since_days)).strftime("%Y-%m-%dT%H:%M:%SZ")
    commits = await _get(http, pace, f"{gm.API}/repos/{org}/{repo}/commits", since=since, per_page=100)
    out: dict[str, dict] = {}
    for c in commits or []:
        login = ((c.get("author") or {}).get("login") or "")
        meta = ((c.get("commit") or {}).get("author") or {})
        if not login or gm._BOT.search(login):
            continue
        email = meta.get("email")
        if email and gm._NOREPLY.search(email):
            email = None
        out.setdefault(login, {"name": meta.get("name"), "email": email, "at": gm._when(meta.get("date")),
                               "repo": f"{org}/{repo}"})
    return out


def person(profile: dict, *, company_name: str, domain: str | None, org: str | None, member: bool,
           commit: dict | None, searched: bool) -> Found | None:
    """The Found for one GitHub user, with the signals that tie them to the company; None when nothing does."""
    login = profile.get("login")
    if not login or profile.get("type") == "Organization":
        return None
    url = f"https://github.com/{login}"
    claim = employer_of(profile, company_name, domain)
    if claim and not member and not names_exactly(claim, company_name, domain, org):
        claim = None                      # a search hit must name this company, not a namesake
    sig: list[Signal] = []
    if member and org:
        sig.append(Signal("github_org", "official_api", f"https://github.com/orgs/{org}/people",
                          f"public member of github.com/{org}"))
    if claim:
        sig.append(Signal("github_search", "official_api", url, f"GitHub profile: {claim}"[:300]))
    if commit and commit.get("at"):
        sig.append(Signal("github_commit", "official_api", f"https://github.com/{commit['repo']}",
                          f"committed to {commit['repo']} on {commit['at']:%Y-%m-%d}", commit["at"]))
    if not (member or claim):
        return None                       # a commit alone, or a search hit whose profile does not name them
    if names_the_company(profile.get("name") or login, company_name, domain):
        return None                       # the company's own account
    pub = profile.get("email")
    if pub and gm._NOREPLY.search(pub):
        pub = None
    commit_email = (commit or {}).get("email")
    return Found(
        name=profile.get("name") or (commit or {}).get("name"), source="github", channel="github", url=url,
        role=None, bio=(profile.get("bio") or "")[:300] or None, login=login, github=url,
        x_handle=(profile.get("twitter_username") or "").lstrip("@") or None,
        site_url=(profile.get("blog") or "").strip() or None,
        email=pub, email_source="github" if pub else None, email_proof_url=url if pub else None,
        email_evidence=f"public address on the GitHub profile {url}" if pub else None,
        identity_emails=[commit_email] if commit_email and commit_email.lower() != (pub or "").lower() else [],
        name_source="github-profile", org_member=member, employer_claim=claim,
        last_commit_at=(commit or {}).get("at"), commit_repo=(commit or {}).get("repo"),
        profile_email=bool(pub), signals=sig)


async def harvest(http: httpx.AsyncClient, *, company_name: str, website: str | None, domain: str | None,
                  org: str | None, cities: list[str] | None = None, pace: Pacer | None = None,
                  search: bool = True) -> dict:
    """Everyone GitHub ties to one company. Returns {org, people: [Found], calls: {core, search}, seen}."""
    pace = pace or Pacer()
    if not org:
        await pace.wait("search")
        org = await gm.find_org(http, company_name, website)
    members: list[str] = []
    commits: dict[str, dict] = {}
    if org:
        data = await _get(http, pace, f"{gm.API}/orgs/{org}/public_members", per_page=100)
        members = [m["login"] for m in (data or []) if m.get("login") and not gm._BOT.search(m["login"])]
        repos = await _get(http, pace, f"{gm.API}/orgs/{org}/repos", sort="pushed", per_page=REPOS * 3, type="public")
        names = [r["name"] for r in (repos or []) if r.get("name") and not r.get("archived") and not r.get("fork")]
        for repo in names[:REPOS]:
            for login, row in (await recent_committers(http, pace, org, repo)).items():
                if login not in commits or (row["at"] and commits[login]["at"] and row["at"] > commits[login]["at"]):
                    commits[login] = row
    hits: list[str] = []
    if search and searchable(company_name, website, domain):
        q = f'"{company_name}" in:bio type:user'
        data = await _get(http, pace, f"{gm.API}/search/users", kind="search", q=q, per_page=SEARCH_HITS)
        hits = [i["login"] for i in ((data or {}).get("items") or []) if i.get("login")]
    member_set = set(members)
    # profiles cost a call each: members first, then committers who might be staff, then search hits
    order = list(dict.fromkeys(members + list(commits) + hits))[:PROFILES]
    people: list[Found] = []
    for login in order:
        prof = await _get(http, pace, f"{gm.API}/users/{login}")
        if not prof:
            continue
        is_member = login in member_set
        if not is_member and login in hits and login not in commits and not in_city(prof.get("location"), cities):
            continue                       # an India company's people search is city-locked (2026-10-19)
        f = person(prof, company_name=company_name, domain=domain, org=org, member=is_member,
                   commit=commits.get(login), searched=login in hits)
        if f is not None:
            people.append(f)
    return {"org": org, "people": people, "calls": dict(pace.calls),
            "seen": {"members": len(members), "committers": len(commits), "search_hits": len(hits),
                     "profiles": len(order)}}


def budget_ok() -> bool:
    """Enough of the hour's core budget left for one company (about 30 calls) plus a margin."""
    left = gm.calls_left().get("remaining")
    return left is None or left >= MIN_REMAINING


__all__ = ["Pacer", "budget_ok", "employer_of", "harvest", "in_city", "names_exactly", "names_the_company", "person",
           "recent_committers", "searchable"]
