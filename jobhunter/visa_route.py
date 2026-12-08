"""A visa route: a role outside India he could move for (2026-12-09, his answer on the region-locked roles: "show unless
and untill that country gives sponcership of visa suppose in germany s no visa problem are thete easy to migrate so
show them").

A region-locked role (remote only within one country, or an office abroad) goes on the Apply list when it has a route:

  * the posting itself offers it — "visa sponsorship is available", "we sponsor work visas", "Blue Card",
    "relocation support and visa …" (any country; a US one is labelled, since H-1B is a lottery), or
  * the role is a full-time one (not an internship) in a country where an employer can hire a non-EU engineer without a lottery or a sponsor licence —
    `visa_route.open_countries` in config.yaml, Germany by default (EU Blue Card / skilled-worker visa), or
  * the company is on its country's public list of visa sponsors (2026-12-09, "see company and add thats it";
    jobhunter/visa_registers.py): the UK licensed sponsors, the Dutch IND recognised sponsors, Canada's positive-LMIA
    employers for software / IT jobs, the US H-1B employer data hub. Full-time roles only, like the open countries.

There is no route when the posting rules it out: it asks for existing work authorisation, citizenship or a clearance,
says it does not sponsor, or asks for fluency in a language other than English (a "nice to have" does not count).
Every route carries the line of the posting it stands on. Nothing is assumed: no route → the role stays off, as before.

Layering: normalize level (CONFIG, normalize, remote_policy, visa_registers — nothing above db); used by
db.remote_company_ids, remote, company_score, confidence, csvout.role_ok and today10.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from jobhunter import CONFIG
from jobhunter import normalize as norm
from jobhunter import visa_registers as regs

_C = CONFIG.get("visa_route") or {}
ENABLED = bool(_C.get("enabled", True))
#: the label and the remote_policy-style weight a role with a route carries in company_score / apply_score — between
#: an IST time-zone band (0.5) and worldwide (0.85); a region-locked role without one weighs 0.05
LABEL = "visa_route"
WEIGHT = float(_C.get("weight", 0.6))
OPEN_COUNTRIES = tuple(str(c).lower() for c in (_C.get("open_countries") or ["germany"]))

#: country → the words in a location that name it (the open countries and the ones with a sponsor register). Canada
#: before the US and the UK: "London, ON" and "Vancouver, BC" are Canadian.
COUNTRY = {
    "netherlands": re.compile(r"\b(netherlands|nederland|holland|amsterdam|rotterdam|utrecht|eindhoven|the hague|"
                              r"den haag|delft|leiden|groningen|haarlem|amstelveen|hoofddorp|nijmegen|enschede|tilburg|"
                              r"breda|arnhem|zwolle|almere)\b", re.I),
    "canada": re.compile(r"\b(canada|canadian|toronto|vancouver|montreal|montréal|ottawa|calgary|edmonton|waterloo|"
                         r"kitchener|winnipeg|halifax|quebec|québec|mississauga|markham|burnaby|victoria,\s*bc|"
                         r"ontario|british columbia|alberta|[a-z .]+,\s*(?:on|bc|qc|ab|ns|mb|sk|nb))\b", re.I),
    "germany": re.compile(r"\b(germany|deutschland|berlin|munich|münchen|muenchen|hamburg|frankfurt|cologne|köln|koeln|"
                          r"stuttgart|düsseldorf|duesseldorf|leipzig|dresden|nuremberg|nürnberg|karlsruhe|heidelberg|"
                          r"bonn|hanover|hannover|essen|dortmund|mannheim|potsdam|aachen|darmstadt)\b", re.I),
    "us": re.compile(r"\b(us|usa|u\.s\.a?\.?|united states|america|california|new york|texas|washington|massachusetts|"
                     r"san francisco|bay area|san jose|sunnyvale|palo alto|mountain view|menlo park|seattle|boston|austin|"
                     r"chicago|los angeles|denver|atlanta|miami|[a-z .]+,\s*(?:ca|ny|tx|wa|ma|co|il|ga|fl|nc|va|or|ut|az|"
                     r"pa|nj|mn|oh|mi|md|dc))\b", re.I),
    "uk": re.compile(r"\b(uk|u\.k\.|united kingdom|england|scotland|wales|britain|london|manchester|edinburgh|"
                     r"cambridge|oxford|bristol|leeds|glasgow|birmingham)\b", re.I),
}
NAME = {"germany": "Germany", "us": "the US", "uk": "the UK", "netherlands": "the Netherlands", "canada": "Canada"}
#: what the route is called on the card, per open country
OPEN_WHY = {"germany": "EU Blue Card / skilled-worker visa: no lottery, no sponsor licence needed"}

#: the blocker patterns, also confidence.blockers_for's (moved here 2026-12-09)
_VISA = re.compile(
    r"(must (?:be|have) (?:a )?(?:us|u\.s\.|uk|eu|canadian|australian) (?:citizen|national|citizenship|permanent resident)|"
    r"(?:us|u\.s\.) citizenship (?:is )?required|citizens? only|green card holders?|security clearance|clearance (?:is )?required|"
    r"\bts/sci\b|(?:must|need to|required to) (?:be|currently be) (?:legally )?(?:authori[sz]ed|eligible) to work in (?:the )?"
    r"(?:us|u\.s\.|usa|united states|uk|united kingdom|canada|eu|europe|germany|australia)|"
    r"work authori[sz]ation (?:in|for) (?:the )?(?:us|u\.s\.|united states|uk|canada))", re.I)
_NO_SPONSOR = re.compile(r"((?:not|unable to|cannot|can't|do not|don't|won't|will not) (?:be able to )?(?:offer|provide|support|sponsor)\w*"
                         r"[^.]{0,20}(?:visa|sponsorship)|no (?:visa )?sponsorship)", re.I)
_LANGUAGE = re.compile(r"(fluen(?:t|cy)|native|proficien(?:t|cy)|business[- ]level|c1|c2)[^.]{0,40}\b(german|french|japanese|spanish|"
                       r"dutch|portuguese|mandarin|chinese|korean|italian|hebrew|arabic|polish|swedish|turkish)\b", re.I)

SPONSORS = re.compile(
    r"(visa sponsorship (?:is |will be |can be )?(?:available|offered|provided|possible|supported)|"
    r"(?:we|can|will|do|able to|happy to) (?:also )?(?:offer |provide )?sponsor\w* (?:your |work |a |the )?"
    r"(?:visas?|work permits?|work authori[sz]ations?)|"
    r"(?:offer|provide|support)\w* (?:visa|work permit) sponsorship|\bblue card\b|"
    r"relocation (?:support|assistance|package|help)[^.]{0,60}\bvisa|\bvisa\b[^.]{0,40}relocation (?:support|assistance))",
    re.I)
_OPTIONAL = re.compile(r"\b(plus|nice to have|bonus|advantage|preferred|beneficial|desirable)\b", re.I)


@dataclass(frozen=True)
class Route:
    country: str | None   # "germany", "us", "uk" or None (not named)
    kind: str             # "posting" (the posting offers sponsorship) | "open" (an open_countries country)
    why: str              # the card line
    quote: str            # the evidence: the posting's sentence, or its location


def _sentence(text: str, m: re.Match, width: int = 120) -> str:
    a, b = max(0, m.start() - width // 2), min(len(text), m.end() + width // 2)
    return re.sub(r"\s+", " ", text[a:b]).strip()


def country_of(location: str | None) -> str | None:
    loc = location or ""
    return next((c for c, rx in COUNTRY.items() if rx.search(loc)), None)


def blocked(description: str | None) -> str | None:
    """Why the posting itself rules a move out (None = it does not)."""
    d = (description or "")[:12000]
    if _VISA.search(d):
        return "needs existing work authorisation / citizenship / clearance"
    if _NO_SPONSOR.search(d):
        return "says it does not sponsor visas"
    for m in _LANGUAGE.finditer(d):
        if not _OPTIONAL.search(_sentence(d, m, 160)):
            return f"asks {m.group(2).capitalize()}"
    return None


def route(location: str | None, description: str | None, title: str | None = None,
          company: str | None = None) -> Route | None:
    """The visa route for one role, or None. An internship has one only when its posting offers sponsorship: the
    open-country and register routes (a Blue Card, a skilled-worker visa, an LMIA, an H-1B) are for a full-time job."""
    if not ENABLED or blocked(description):
        return None
    d = (description or "")[:12000]
    country = country_of(location)
    m = SPONSORS.search(d)
    if m:
        where = NAME.get(country or "", "")
        why = "the posting offers visa sponsorship" + (f" ({where}" + ("; H-1B is a lottery)" if country == "us" else ")")
                                                       if where else "")
        return Route(country, "posting", why, _sentence(d, m))
    if norm.is_internship(title or ""):
        return None
    if country in OPEN_COUNTRIES:
        return Route(country, "open", f"{NAME.get(country, country)}: {OPEN_WHY.get(country, 'open to non-EU hires')}",
                     (location or "").strip()[:120])
    hit = regs.lookup(company, country, location)
    if hit:
        why = f"{company} is on the {hit.label}" + ("; H-1B is a lottery" if hit.country == "us" else "")
        where = ", ".join(x for x in (hit.town, hit.note) if x)
        return Route(country, "register", why, f"listed as \"{hit.name}\"" + (f" ({where})" if where else "")
                     + f", read {hit.fetched_at[:10]} from {hit.source}")
    return None


def of_job(job, pol=None) -> Route | None:
    """The route of a region-locked role (any other label: None — it needs none)."""
    from jobhunter import remote_policy as rp

    pol = pol or rp.classify(job.location, getattr(job, "description", None))
    if pol.label != rp.REGION_LOCKED:
        return None
    return route(job.location, getattr(job, "description", None), job.title, getattr(job, "company_name", None))


def policy(job, pol=None):
    """remote_policy's Policy for a role, with a region-locked one that has a route lifted to LABEL / WEIGHT: how
    company_score counts it (2026-12-09, "not just in apply add the companies too")."""
    from jobhunter import remote_policy as rp

    pol = pol or rp.classify(job.location, getattr(job, "description", None))
    r = of_job(job, pol)
    return rp.Policy(LABEL, WEIGHT, f"{r.why} — {r.quote}"[:300]) if r else pol


def company_ids(rows) -> set[int]:
    """Of (company_id, location, title, company_name, description) rows, the companies with a role that has a route —
    db.remote_company_ids adds them to the companies he targets. Country first: no description is read for a role
    in a country with neither a register nor an open door."""
    from jobhunter import remote_policy as rp

    out: set[int] = set()
    for cid, loc, title, company, desc in rows:
        if cid in out or not country_of(loc) or not norm.title_relevant(title or ""):
            continue
        if rp.classify(loc, desc).label == rp.REGION_LOCKED and route(loc, desc, title, company):
            out.add(cid)
    return out


__all__ = ["ENABLED", "LABEL", "OPEN_COUNTRIES", "Route", "SPONSORS", "WEIGHT", "blocked", "company_ids",
           "country_of", "of_job", "policy", "route"]
