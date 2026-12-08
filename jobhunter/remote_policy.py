"""Can this company hire someone living in India for this role? (2026-12-06, master brief P7)

One label per posting, with the line that says so:

    india_explicit  1.0   the posting places it in India (an Indian city, "Remote - India", "India")
    worldwide       0.85  worldwide / anywhere / APAC / hire via Deel, Remote.com, Oyster … (0.7 when the
                          posting also demands strict US or EU working hours)
    timezone_band   0.5   a time-zone window that includes IST (UTC+5:30) but no country
    unknown         0.3   nothing either way — a bare "Remote" lands here: a board's remote flag is never
                          enough
    region_locked   0.05  "US only", "must reside in …", W-2, "authorized to work in the US", clearance …

An explicit lock phrase beats a generic "Remote"; an India place beats a lock that names another
country only when the place is the posting's own location. Schema.org JobPosting JSON-LD
(applicantLocationRequirements, jobLocationType) is read first when the caller has it.

Pure functions; no network, no database. Layering: normalize only.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from jobhunter import normalize as norm

INDIA_EXPLICIT, WORLDWIDE, TIMEZONE_BAND, UNKNOWN, REGION_LOCKED = (
    "india_explicit", "worldwide", "timezone_band", "unknown", "region_locked")
WEIGHT = {INDIA_EXPLICIT: 1.0, WORLDWIDE: 0.85, TIMEZONE_BAND: 0.5, UNKNOWN: 0.3, REGION_LOCKED: 0.05}
ELIGIBLE = (INDIA_EXPLICIT, WORLDWIDE)

_INDIA = re.compile(r"\b(india|indian|bengaluru|bangalore|hyderabad|secunderabad|pune|mumbai|chennai|delhi|"
                    r"new delhi|ncr|gurgaon|gurugram|noida|kolkata|ahmedabad|kochi|jaipur|chandigarh|"
                    r"indore|coimbatore|thiruvananthapuram|trivandrum|mysore|mysuru)\b", re.I)
_WORLD = re.compile(r"\b(worldwide|world[- ]wide|anywhere(?: in the world)?|global(?:ly)?|apac|asia[- ]?pacific|"
                    r"asia|international(?:ly)?|work from anywhere|any (?:country|location)|"
                    r"(?:hire|hiring|contract(?:or)?s?)\s+(?:via|through)\s+(?:deel|remote\.com|oyster|rippling|"
                    r"multiplier|papaya|velocity global)|(?:deel|oyster|remote\.com)\s+(?:contract|eor))\b", re.I)
_LOCK = re.compile(
    r"\b(?:(?:us|u\.s\.|usa|united states|canada|uk|u\.k\.|eu|europe|emea|latam|north america|americas)"
    r"(?:\s*\(?\s*|[- ])only\b|only (?:open to|available (?:to|in)|hiring in|for) (?:candidates (?:in|from|based in) )?"
    r"(?:the )?(?:us|u\.s\.|usa|united states|canada|uk|eu|europe|north america|latam)\b|"
    r"must (?:reside|be located|be based|live|be living|currently reside) in (?:the )?(?!india\b)[a-z]|"
    r"(?:legally )?authori[sz]ed to work in (?:the )?(?:us|u\.s\.|united states|canada|uk|eu)|"
    r"\bw-?2\b|\b1099\b|us citizens?(?:hip)?\b|green card|security clearance|ts/sci|"
    r"(?:within|in) (?:the )?(?:us|u\.s\.|united states|canada|uk|eu|europe) (?:time ?zones?|only)|"
    r"remote\s*[-–(,:]\s*(?:us|usa|u\.s\.|united states|canada|uk|europe|eu|latam|emea|north america)\b(?!\s*/)"
    r"|(?:us|usa|united states|canada|uk|europe|eu|germany|france|spain|netherlands|poland|brazil|mexico)"
    r"\s*[-–(,]\s*remote\b)", re.I)
_STRICT_HOURS = re.compile(r"\b(?:(?:est|edt|pst|pdt|cst|cdt|et|pt|ct|cet|cest|gmt|bst|us|eu|european|pacific|"
                           r"eastern|central)\s+(?:business |working |office )?(?:hours|time ?zone)\s+"
                           r"(?:required|mandatory|overlap(?:ping)? (?:required|is required|of \d)))", re.I)
_IST_BAND = re.compile(r"\b(?:utc|gmt)\s*\+\s*5(?::30)?\b|\bist\b|indian standard time|"
                       r"(?:utc|gmt)\s*[-+]\s*\d{1,2}\s*(?:to|-|–)\s*(?:utc|gmt)?\s*\+\s*(?:[5-9]|1[0-2])\b", re.I)


@dataclass(frozen=True)
class Policy:
    label: str
    weight: float
    why: str

    @property
    def eligible(self) -> bool:
        return self.label in ELIGIBLE


#: a "worldwide / anywhere" in the text counts only when it is about the work or the hiring: "work from anywhere",
#: "we hire globally" — not "discounts you can access anywhere" (2026-12-08, Oodle Finance, a UK role)
_ABOUT_WORK = re.compile(r"\b(work(?:ing|s)?|remote(?:ly)?|hir(?:e|es|ing)|team|based|located|locations?|"
                         r"candidates?|applicants?|live|reside|from)\b", re.I)


def _world_in(text: str) -> re.Match | None:
    for m in _WORLD.finditer(text):
        if _ABOUT_WORK.search(text[max(0, m.start() - 60):m.end() + 60]):
            return m
    return None


def _quote(text: str, m: re.Match, width: int = 90) -> str:
    a, b = max(0, m.start() - width // 2), min(len(text), m.end() + width // 2)
    return re.sub(r"\s+", " ", text[a:b]).strip()


def from_jsonld(posting: dict | None) -> Policy | None:
    """schema.org JobPosting: applicantLocationRequirements names who may apply."""
    if not isinstance(posting, dict):
        return None
    req = posting.get("applicantLocationRequirements")
    reqs = req if isinstance(req, list) else [req] if req else []
    names = []
    for r in reqs:
        if isinstance(r, dict):
            names.append(str(r.get("name") or (r.get("address") or {}).get("addressCountry") or ""))
        elif r:
            names.append(str(r))
    text = ", ".join(n for n in names if n)
    if not text:
        return None
    if _INDIA.search(text):
        return Policy(INDIA_EXPLICIT, WEIGHT[INDIA_EXPLICIT], f"JSON-LD applicantLocationRequirements: {text}")
    if _WORLD.search(text):
        return Policy(WORLDWIDE, WEIGHT[WORLDWIDE], f"JSON-LD applicantLocationRequirements: {text}")
    return Policy(REGION_LOCKED, WEIGHT[REGION_LOCKED], f"JSON-LD applicantLocationRequirements: {text}")


def classify(location: str | None, description: str | None = None, *, jsonld: dict | None = None) -> Policy:
    """The label for one posting, from its JSON-LD, then its own location, then its text."""
    p = from_jsonld(jsonld)
    if p:
        return p
    loc = location or ""
    desc = (description or "")[:12000]
    # the posting's own place first: an Indian city or "Remote - India" is the plainest yes
    m = _INDIA.search(loc)
    if m:
        return Policy(INDIA_EXPLICIT, WEIGHT[INDIA_EXPLICIT], f"location: {loc.strip()[:120]}")
    lock_loc = _LOCK.search(loc)
    if lock_loc:
        return Policy(REGION_LOCKED, WEIGHT[REGION_LOCKED], f"location: {loc.strip()[:120]}")
    if loc.strip() and not re.search(r"\b(remote|anywhere|worldwide|global|apac|asia|distributed|"
                                     r"work from home|wfh|telecommute|flexible)\b", loc, re.I):
        return Policy(REGION_LOCKED, WEIGHT[REGION_LOCKED], f"on-site outside India: {loc.strip()[:120]}")
    lock = _LOCK.search(desc)
    if lock:
        return Policy(REGION_LOCKED, WEIGHT[REGION_LOCKED], _quote(desc, lock))
    if norm.remote_from_india(loc, desc) or _WORLD.search(loc):
        strict = _STRICT_HOURS.search(desc)
        w = 0.7 if strict else WEIGHT[WORLDWIDE]
        why = f"location: {loc.strip()[:120]}" if loc.strip() else "the posting says it hires from anywhere"
        return Policy(WORLDWIDE, w, why + (f"; but: {_quote(desc, strict)}" if strict else ""))
    if re.search(r"\bremote\b", loc, re.I) and norm._RF_CLOSED.search(loc):
        # "London or remote within the UK", "Remote (US)": the posting's own place names where the remote is —
        # a "global" elsewhere in the text (a global company, global customers) does not open it (2026-12-08)
        return Policy(REGION_LOCKED, WEIGHT[REGION_LOCKED], f"remote only within: {loc.strip()[:120]}")
    world = _world_in(desc)
    if world and re.search(r"\bremote\b", loc + " " + desc[:3000], re.I):
        strict = _STRICT_HOURS.search(desc)
        return Policy(WORLDWIDE, 0.7 if strict else WEIGHT[WORLDWIDE], _quote(desc, world))
    m = _INDIA.search(desc[:4000])
    if m and re.search(r"\b(remote|work from|based in|located in|candidates in|hiring in)\b", desc[:4000], re.I):
        return Policy(INDIA_EXPLICIT, WEIGHT[INDIA_EXPLICIT], _quote(desc, m))
    band = _IST_BAND.search(loc + " " + desc)
    if band:
        return Policy(TIMEZONE_BAND, WEIGHT[TIMEZONE_BAND], _quote(loc + " " + desc, band))
    return Policy(UNKNOWN, WEIGHT[UNKNOWN], "nothing in the posting says who it can hire" if (loc or desc)
                  else "no location or text")


def is_remote(location: str | None, description: str | None, pol: Policy | None = None) -> bool:
    """A role he can do from home in India (2026-12-08, Today's 10): worldwide / anywhere, or remote from India
    ("Remote - India"). An office job in Bengaluru is india_explicit but not remote."""
    pol = pol or classify(location, description)
    if pol.label == WORLDWIDE:
        return True
    return pol.label == INDIA_EXPLICIT and norm.remote_from_india(location, description)


def company_policy(policies: list[Policy]) -> Policy:
    """A company's policy: the best across its open fresher roles."""
    if not policies:
        return Policy(UNKNOWN, WEIGHT[UNKNOWN], "no open fresher role read")
    return max(policies, key=lambda p: p.weight)


__all__ = ["ELIGIBLE", "INDIA_EXPLICIT", "Policy", "REGION_LOCKED", "TIMEZONE_BAND", "UNKNOWN", "WEIGHT",
           "WORLDWIDE", "classify", "company_policy", "from_jsonld"]
