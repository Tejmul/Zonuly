"""A visa route: a role outside India he could move for (2026-12-09, his answer on the region-locked roles: "show unless
and untill that country gives sponcership of visa suppose in germany s no visa problem are thete easy to migrate so
show them").

A region-locked role (remote only within one country, or an office abroad) goes on the Apply list when it has a route:

  * the posting itself offers it — "visa sponsorship is available", "we sponsor work visas", "Blue Card",
    "relocation support and visa …" (any country; a US one is labelled, since H-1B is a lottery), or
  * the role is a full-time one (not an internship) in a country where an employer can hire a non-EU engineer without a lottery or a sponsor licence —
    `visa_route.open_countries` in config.yaml, Germany by default (EU Blue Card / skilled-worker visa).

There is no route when the posting rules it out: it asks for existing work authorisation, citizenship or a clearance,
says it does not sponsor, or asks for fluency in a language other than English (a "nice to have" does not count).
Every route carries the line of the posting it stands on. Nothing is assumed: no route → the role stays off, as before.

Layering: validation level (normalize, confidence's blocker patterns); used by csvout.role_ok and today10.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from jobhunter import CONFIG
from jobhunter import normalize as norm
from jobhunter.confidence import _LANGUAGE, _NO_SPONSOR, _VISA

_C = CONFIG.get("visa_route") or {}
ENABLED = bool(_C.get("enabled", True))
OPEN_COUNTRIES = tuple(str(c).lower() for c in (_C.get("open_countries") or ["germany"]))

#: country → the words in a location that name it (only the countries a label or the open list needs)
COUNTRY = {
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
NAME = {"germany": "Germany", "us": "the US", "uk": "the UK"}
#: what the route is called on the card, per open country
OPEN_WHY = {"germany": "EU Blue Card / skilled-worker visa: no lottery, no sponsor licence needed"}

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


def route(location: str | None, description: str | None, title: str | None = None) -> Route | None:
    """The visa route for one role, or None. An internship has one only when its posting offers sponsorship: the
    open-country route (a Blue Card, a skilled-worker visa) is for a full-time job."""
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
    if country in OPEN_COUNTRIES and not norm.is_internship(title or ""):
        return Route(country, "open", f"{NAME.get(country, country)}: {OPEN_WHY.get(country, 'open to non-EU hires')}",
                     (location or "").strip()[:120])
    return None


__all__ = ["ENABLED", "OPEN_COUNTRIES", "Route", "SPONSORS", "blocked", "country_of", "route"]
