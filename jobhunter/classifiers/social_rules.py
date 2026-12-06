"""Social posts, the free part (social brief P9.3, 2026-12-06): prefilter, rules-only classification, confidence.

* ``prefilter(text, links, lang)`` — keep a post only with an intent phrase AND (an engineering role term OR a
  job / ATS link). Drops job seekers (#opentowork, "looking for a job"), recruiters and agencies, unpaid and
  equity-only offers, crypto shilling, "hiring" in other senses (hiring freeze, hiring managers…), and
  non-English posts unless they carry an ATS link. Must remove more than 90 % of a firehose.
* ``classify(text, links, bio)`` — the rules-only reading: signal type, roles, remote scope, contact mode.
  It is what every kept post gets at once, and what stays when the LLM budget is spent (llm_model "rules").
* ``confidence(...)`` — the brief's table: ATS link +0.40, domain +0.20, explicit role +0.15, remote +0.10,
  founder / CTO / eng-lead author +0.10, funding +0.05, recruiter / agency / unpaid / equity-only −0.30.
  Below 0.40 a signal is stored as rejected, with the reason.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

INTENT = re.compile(
    r"\b(?:we(?:'|’)?re hiring|we are hiring|i(?:'|’)?m hiring|im hiring|now hiring|(?:is|are) hiring|hiring (?:an?|for|our|"
    r"(?:a |our )?(?:first|founding|senior|junior|new))\b|join (?:us|our team|the team)|founding engineer|"
    r"first engineer|forward[- ]deployed|looking for (?:an? |our )?(?:\w+[- ]){0,4}(?:engineer|developer|dev)s?\b|"
    r"dms? (?:me|are open|open)|send me your (?:github|resume|cv)|open roles?|we(?:'|’)?re growing the team|"
    r"growing (?:our|the) team|raised|seed round|pre-?seed|series [a-d]\b|launch hn)|#hiring\b|#nowhiring\b|"
    r"#getfedihired\b|#fedihired\b|#fedihire\b",
    re.I)
ROLE = re.compile(
    r"\b(?:engineers?|developers?|devs?|back[- ]?end|full[- ]?stack|front[- ]?end|ai engineers?|ml engineers?|"
    r"llms?|agents?|agentic|platform|infra(?:structure)?|sre|devops|founding|swe|sde|software|programmers?|"
    r"mobile|ios|android|data engineers?|machine learning)\b",
    re.I)
EXPLICIT_ROLE = re.compile(
    r"\b(?:back[- ]?end|full[- ]?stack|front[- ]?end|ai engineer|ml engineer|machine learning engineer|"
    r"forward[- ]deployed|fde|founding engineer|first engineer|llm|agents?|platform engineer|infra(?:structure)? "
    r"engineer|sre|devops|software engineer|swe|sde|mobile engineer|ios|android|data engineer|"
    r"product engineer|applied ai)\b",
    re.I)
JOBS_LINK = re.compile(r"/(?:careers?|jobs?|join(?:-us)?|hiring|work-with-us|open-roles|positions)(?:[/?#.]|$)", re.I)

SEEKER = re.compile(
    r"#opentowork|#opentoworking|#jobseekers?|#hireme|\bopen to work\b|\bhire me\b|\blooking for (?:a |my next |new )?"
    r"(?:job|role|position|opportunit\w+|work)\b|\bi(?:'|’)?m (?:looking|searching|seeking) for (?:a |my next |new )?"
    r"(?:job|role|position|opportunit\w+)|\bseeking (?:a )?(?:new )?(?:role|job|position)\b|\b(?:got|was|been) laid off\b|"
    r"\bavailable for (?:hire|work|freelance)\b|\bmy (?:resume|cv|portfolio) (?:is|here)\b",
    re.I)
AGENCY = re.compile(
    r"\b(?:on behalf of (?:a|my|our) clients?|my clients?|our clients?|recruit(?:ment|ing) agency|staffing|headhunt\w*|"
    r"talent agency|agency recruiter|i(?:'|’)?m a recruiter|third[- ]party recruiter|placement agency|"
    r"c2c|corp to corp|w2 only)\b",
    re.I)
UNPAID = re.compile(r"\b(?:unpaid|equity[- ]only|for equity|no salary|without pay|volunteer(?:ing)? (?:role|position)|"
                    r"sweat equity|rev(?:enue)?[- ]share only)\b", re.I)
CRYPTO_SHILL = re.compile(r"\b(?:airdrop|memecoin|meme coin|presale|pre-sale|to the moon|nft mint|pump(?:ing)?|"
                          r"100x|1000x|degen|shill|rug ?pull|whitelist spot)\b|\$[A-Z]{3,6}\b", re.I)
OTHER_SENSE = re.compile(
    r"\bhiring (?:freeze|process(?:es)?|is broken|is hard|pipeline is|market|managers? (?:are|is|should|need|keep|"
    r"don|do|want|never|always))\b|\b(?:nobody|no one|no-one|everyone)(?:'s| is) hiring\b|\bstop(?:ped)? hiring\b|"
    r"\bhiring (?:advice|tips|thread)\b|\bwhy (?:\w+ ){0,3}hiring\b|\blayoffs?\b",
    re.I)
FUNDING = re.compile(r"\b(?:raised|raising|seed round|pre-?seed|series [a-d]|funding round|closed (?:our|a) (?:\$|round)|"
                     r"(?:\$|usd ?|€|£|₹)\s?\d+(?:\.\d+)?\s?(?:m|mm|million|k|b|bn|cr|crore)\b)", re.I)
LAUNCH = re.compile(r"\b(?:launch hn|show hn|we(?:'|’)?re launching|we launched|just launched|launching today)\b", re.I)
REMOTE = re.compile(r"\b(?:remote|worldwide|anywhere|wfh|work from home|distributed|async)\b", re.I)
REMOTE_GLOBAL = re.compile(r"\b(?:remote[ ,(/-]*(?:worldwide|anywhere|global(?:ly)?)|worldwide|anywhere in the world|"
                           r"fully distributed|any time ?zone)\b", re.I)
REMOTE_INDIA = re.compile(r"\b(?:india|bengaluru|bangalore|hyderabad|ist\b|apac|asia)\b", re.I)
REGION_LOCKED = re.compile(r"\b(?:remote[ ,(/-]*(?:us|usa|u\.s\.|uk|eu|europe|canada|na|north america|latam|emea)"
                           r"(?:[ -]only)?|(?:us|usa|uk|eu|canada)[- ]only|must (?:be|live) in the (?:us|uk|eu)|"
                           r"us work authori[sz]ation|us citizens?|green card)\b", re.I)
ONSITE = re.compile(r"\b(?:on[- ]?site|in[- ]office|in person|in-person|hybrid|relocat\w+)\b", re.I)
FOUNDER_BIO = re.compile(r"\b(?:co-?founder|founder|ceo|cto|vp (?:of )?eng\w*|head of eng\w*|eng(?:ineering)? lead|"
                         r"engineering manager|chief technology)\b", re.I)
EMAIL_ASK = re.compile(r"\b(?:email me|e-mail me|send (?:me )?(?:an )?email|reach (?:me|out) at|apply at|mail me)\b|"
                       r"[\w.+-]+@[\w-]+\.[\w.]+", re.I)
DM_ASK = re.compile(r"\b(?:dms? (?:me|are open|open)|message me|send me a dm|ping me|hit me up|reply here)\b", re.I)
FORM_LINK = re.compile(r"(?:forms\.gle|docs\.google\.com/forms|typeform\.com|tally\.so|notion\.(?:so|site)|airtable\.com)",
                       re.I)


_EN_WORDS = {"the", "and", "to", "of", "a", "an", "we", "our", "is", "are", "for", "with", "you", "in", "on",
             "hiring", "join", "us", "looking", "team", "who", "this", "be", "at", "your"}
_OTHER_WORDS = {"der", "die", "das", "und", "wir", "ein", "eine", "einen", "für", "mit", "ist", "ich", "sie", "unser",
                "nous", "les", "des", "une", "avec", "pour", "est", "notre", "dans", "el", "los", "las", "una",
                "con", "para", "que", "por", "estamos", "um", "uma", "não", "het", "een", "wij", "zijn", "voor",
                "jetzt", "suchen", "recrutons", "buscamos", "cerchiamo", "siamo", "di", "il", "che"}


def english(text: str, lang: str | None = None) -> bool:
    """English enough to read: the source's own language tag when it has one; else mostly ASCII letters and
    more English function words than German / French / Spanish / Portuguese / Dutch / Italian ones."""
    if lang:
        return lang.lower().split("-")[0] in ("en", "")
    letters = [ch for ch in text if ch.isalpha()]
    if not letters:
        return True
    if sum(ch.isascii() for ch in letters) / len(letters) < 0.85:
        return False
    words = re.findall(r"[a-zà-ÿ]+", text.lower())
    en, other = sum(w in _EN_WORDS for w in words), sum(w in _OTHER_WORDS for w in words)
    return not (other >= 2 and other > en)


@dataclass
class Kept:
    keep: bool
    reason: str
    ats_link: bool = False


def prefilter(text: str, links: list[str] | None = None, lang: str | None = None, *, intent: bool = False) -> Kept:
    """Step 1: is this post worth storing at all? Cheap — no network, no model. `intent` is set by a source
    whose context already says "hiring" (a top-level comment in HN's "Who is hiring?" thread): the intent
    phrase is then not required; every drop rule still applies."""
    from jobhunter.research.company_resolver import ats_of

    t = text or ""
    links = links or []
    ats = any(ats_of(u) for u in links) or bool(re.search(r"(?:ashbyhq|greenhouse\.io|lever\.co|workable\.com|"
                                                         r"ycombinator\.com/companies/[^/\s]+/jobs)", t, re.I))
    if not english(t, lang):
        if not ats:
            return Kept(False, "not English and no ATS link")
        if SEEKER.search(t) or AGENCY.search(t) or UNPAID.search(t) or CRYPTO_SHILL.search(t):
            return Kept(False, "not English, and a seeker / agency / unpaid / crypto post")
        return Kept(True, "kept: not English, but an ATS link", ats_link=True)
    if SEEKER.search(t):
        return Kept(False, "a job seeker")
    if AGENCY.search(t):
        return Kept(False, "a recruiter or agency")
    if UNPAID.search(t):
        return Kept(False, "unpaid or equity-only")
    if CRYPTO_SHILL.search(t):
        return Kept(False, "crypto shilling")
    if OTHER_SENSE.search(t) and not ats:
        return Kept(False, "'hiring' in another sense")
    if not intent and not INTENT.search(t):
        return Kept(False, "no hiring / funding / launch intent")
    jobs_link = ats or any(JOBS_LINK.search(u) for u in links)
    if not (ROLE.search(t) or jobs_link):
        return Kept(False, "no engineering role and no jobs link")
    return Kept(True, "kept", ats_link=ats)


@dataclass
class Reading:
    signal_type: str = "other"            # hiring | funding | launch | other
    roles: list[str] = field(default_factory=list)
    remote_scope: str = "unknown"         # global | india_ok | region_locked | unknown | onsite
    contact_mode: str | None = None       # ats | dm | email | form
    funding: bool = False
    seniority: str | None = None


_IS_HIRING = re.compile(r"^\s*(?:\W{0,3})([A-Z][\w&.'’ -]{1,40}?)\s+(?:is|are)\s+hiring\b")
_HN_HEADER = re.compile(r"^\s*([A-Z0-9][\w&.'’ -]{1,40}?)\s*(?:\(|\||—|–| - )")


def company_from_text(text: str, *, hn: bool = False) -> str | None:
    """"Acme is hiring …" → Acme; an HN "Who is hiring?" header "Acme | Role | Remote" → Acme."""
    m = _IS_HIRING.search(text or "")
    if not m and hn:
        m = _HN_HEADER.search(text or "")
    name = m.group(1).strip(" -–—|") if m else None
    if not name or name.lower() in ("we", "i", "she", "he", "they", "who", "everyone", "nobody", "my team", "our team"):
        return None
    return name


def classify(text: str, links: list[str] | None = None, *, intent: bool = False) -> Reading:
    """The rules-only reading of a kept post (`intent`: the context already says hiring)."""
    from jobhunter.research.company_resolver import ats_of

    t = text or ""
    links = links or []
    r = Reading()
    hiring = intent or bool(re.search(r"hir(?:e|ing)|join (?:us|our|the team)|open roles?|founding engineer|first engineer|"
                            r"looking for|dms? (?:me|open)|send me your|growing (?:our|the) team|#(?:get)?fedihire", t, re.I))
    r.funding = bool(FUNDING.search(t))
    if hiring:
        r.signal_type = "hiring"
    elif LAUNCH.search(t):
        r.signal_type = "launch"
    elif r.funding:
        r.signal_type = "funding"
    r.roles = sorted({m.group(0).lower() for m in EXPLICIT_ROLE.finditer(t)})[:8]
    if REGION_LOCKED.search(t):
        r.remote_scope = "region_locked"
    elif REMOTE_GLOBAL.search(t):
        r.remote_scope = "global"
    elif REMOTE.search(t) and REMOTE_INDIA.search(t):
        r.remote_scope = "india_ok"
    elif ONSITE.search(t) and not REMOTE.search(t):
        r.remote_scope = "onsite"
    if any(ats_of(u) for u in links):
        r.contact_mode = "ats"
    elif any(FORM_LINK.search(u) for u in links):
        r.contact_mode = "form"
    elif EMAIL_ASK.search(t):
        r.contact_mode = "email"
    elif DM_ASK.search(t):
        r.contact_mode = "dm"
    if re.search(r"\b(?:senior|sr\.?|staff|principal|lead)\b", t, re.I):
        r.seniority = "senior"
    elif re.search(r"\b(?:junior|jr\.?|new grad|graduate|entry[- ]level|intern(?:ship)?|fresher)\b", t, re.I):
        r.seniority = "junior"
    return r


MIN_CONFIDENCE = 0.40


def confidence(text: str, *, ats_link: bool, domain: bool, bio: str | None = None,
               reading: Reading | None = None) -> tuple[float, list[str]]:
    """(score 0–1, the evidence) by the brief's table."""
    t = text or ""
    reading = reading or classify(t)
    score, why = 0.0, []
    if ats_link:
        score += 0.40; why.append("ATS link +0.40")
    if domain:
        score += 0.20; why.append("company domain +0.20")
    if reading.roles:
        score += 0.15; why.append("explicit role +0.15")
    if REMOTE.search(t):
        score += 0.10; why.append("remote stated +0.10")
    if bio and FOUNDER_BIO.search(bio):
        score += 0.10; why.append("founder / CTO / eng lead +0.10")
    if reading.funding:
        score += 0.05; why.append("funding +0.05")
    if AGENCY.search(t) or UNPAID.search(t) or (bio and AGENCY.search(bio)) or (bio and re.search(r"\brecruit", bio, re.I)):
        score -= 0.30; why.append("recruiter / agency / unpaid −0.30")
    return round(max(0.0, min(1.0, score)), 2), why


__all__ = ["prefilter", "classify", "confidence", "company_from_text", "Kept", "Reading", "MIN_CONFIDENCE",
           "english"]
