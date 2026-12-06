"""Is a role open to a fresher? One answer for every page: fresher | not_fresher | unknown.

2026-12-05, Tejmul's review, issue 1: Sarvam's "Infrastructure Engineer" was scored "+ Fresher-eligible:
asks 2–5 years", and latch.bio's PhD-level "AI Biologist" roles were listed as fresher roles. Until
then "fresher" meant only "the title does not say senior" (Job.is_senior), so every role that
stated no level — and every PhD or 2–5-year role with a plain title — counted as fresher.

The rule, from the brief:
  * fresher ONLY when the posting asks 0–1 years, or says new grad / fresher / entry level /
    graduate / intern / junior / "0-2 years" (SDE 1 and Engineer I too: memory fresher-roles-only);
  * "2+ years", "2–5 years", "3+ years" … is NOT fresher;
  * a required PhD or a Scientist title is NOT fresher, unless the posting says new grad;
  * nothing stated → "unknown", never "fresher".

Order matters and is fixed: a senior title, then Scientist/PhD, then the title's own words, then
the description's explicit fresher phrases, then the years figure. The description's bare word
"junior" is not evidence ("mentor junior engineers" is a senior role's duty).

Pure: no database, no network. `pipeline.persist` stores the verdict on Job.fresher /
Job.fresher_why; `scripts/classify_fresher.py` re-runs it over stored roles.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from jobhunter import CONFIG
from jobhunter import normalize as norm
from jobhunter.needs import parse_experience

FRESHER, NOT_FRESHER, UNKNOWN = "fresher", "not_fresher", "unknown"
#: P10.3 (2026-12-07): the eligibility level Today's 10 and the CSV read — fresher | early_career | not_eligible.
EARLY_CAREER, NOT_ELIGIBLE = "early_career", "not_eligible"
ELIGIBLE_LEVELS = (FRESHER, EARLY_CAREER)

# An engineering title, and gig work (moved here from confidence.py, which reads them too).
ENG_TITLE = re.compile(r"\b(engineer(?:ing|s)?|developer|dev|sde|swe|programmer|architect|scientist|ml|machine learning|"
                       r"devops|sre|full[- ]?stack|back[- ]?end|front[- ]?end|data|technical|tech|intern(?:ship)?|software|"
                       r"research|platform|infrastructure|security|founding)\b", re.I)
GIG = re.compile(r"\b(freelance|freelancer|task auditor|annotator|annotation|ai tutor|ai trainer|contract(?:or)? (?:role|position)|"
                 r"part[- ]time|gig)\b", re.I)


def engineering_title(title: str | None) -> bool:
    """An engineering title, not gig work and not a placeholder ("Multiple Engineering Positions",
    P4 2026-12-06). The same test the role score caps at 40 (confidence.py)."""
    t = title or ""
    return bool(ENG_TITLE.search(t)) and not GIG.search(t) and not norm.is_placeholder(t)


def eligible(job) -> bool:
    """The role a company must have before it is "ready to ask" or graded tier 1/2 (2026-12-05,
    review issue 7): an engineering title the posting opens to a fresher — and since P10.3 (2026-12-07)
    to an early-career engineer too (Job.eligibility_level, see `level`). latch.bio was #1 and "T1 ready
    to ask" on one "AI Biologist" role, scored 40/100 as not engineering."""
    lvl = getattr(job, "eligibility_level", None)
    if lvl is None:      # a row the hook has not levelled yet: work it out from what is stored
        lvl = level(getattr(job, "title", None), None, getattr(job, "fresher", None),
                    getattr(job, "fresher_why", None))
    return lvl in ELIGIBLE_LEVELS

#: In the TITLE these words say entry level.
_TITLE_ENTRY = re.compile(
    r"\b(intern|internship|interns|new[- ]grad(?:uate)?s?|freshers?|entry[- ]level|graduate|grad|junior|jr\.?|"
    r"trainee|apprentice|campus|early[- ]career|"
    r"sde[- ]?(?:1|i)|swe[- ]?(?:1|i)|(?:engineer|developer|scientist|analyst)[- ](?:1|i)|level[- ]1|l1)\b"
    r"(?![- ]?(?:ii|iii|iv|2|3|4))", re.I)
#: Title words strong enough to outrank a senior word in the same title.
_TITLE_STRONG = re.compile(r"\b(freshers?|new[- ]grad(?:uate)?s?|entry[- ]level|intern|internship|trainee)\b", re.I)
#: "Graduate" in a title can be the opposite of entry level.
_TITLE_ENTRY_NOT = re.compile(r"\b(post[- ]?graduate|graduate (?:research|teaching) assistant)\b", re.I)
#: In the DESCRIPTION only explicit phrases count — never a bare "junior".
_DESC_ENTRY = re.compile(
    r"(\bfreshers?\b|\bnew[- ]grad(?:uate)?s?\b|\brecent (?:college |university )?grad(?:uate)?s?\b|"
    r"\bentry[- ]level\b|\bearly[- ]career\b|\bcampus (?:hir|recruit|drive|placement)|"
    r"\b(?:20(?:25|26|27))\s*(?:grad(?:uate)?s?|batch|pass[- ]?outs?)\b|\b(?:class|batch) of 20(?:25|26|27)\b|"
    r"\bgraduat(?:ing|e|es) in 20(?:25|26|27)\b|\bno (?:prior )?(?:work )?experience (?:is )?(?:required|needed|necessary)\b|"
    r"\b0\s*(?:-|–|—|to)\s*[12]\s*(?:\+\s*)?(?:years?|yrs?)\b)", re.I)
#: "This is not an entry-level role", "not suitable for freshers".
_DESC_ENTRY_NEG = re.compile(r"\b(not|no|isn'?t|aren'?t)\b[^.\n]{0,25}$", re.I)
#: Titles a PhD usually holds.
_SCIENTIST = re.compile(r"scientist|\bresearch fellow\b|\bpostdoc", re.I)
_PHD = re.compile(r"\bph\.?\s?d\b|\bdoctorate\b|\bdoctoral degree\b", re.I)
#: A PhD mentioned with a lower degree beside it, or as a bonus, is not required.
_PHD_OPTIONAL = re.compile(
    r"\b(bachelor|b\.?\s?s\b|b\.?\s?sc|b\.?\s?tech|b\.?\s?e\b|master|m\.?\s?s\b|m\.?\s?sc|m\.?\s?tech|mba|undergrad|"
    r"preferred|a plus|plus\b|bonus|nice[- ]to[- ]have|ideally|desirable|advantage|or equivalent|"
    r"pursuing|candidates?\b[^.]{0,20}\bor\b)", re.I)
#: A new-grad statement that lets a scientist / PhD role through.
_NEW_GRAD = re.compile(r"\bnew[- ]grad(?:uate)?s?\b|\brecent (?:phd )?grad(?:uate)?s?\b|\bfreshers?\b|"
                       r"\b(?:20(?:25|26|27))\s*grad(?:uate)?s?\b", re.I)


@dataclass(frozen=True)
class Verdict:
    status: str            # fresher | not_fresher | unknown
    why: str               # one line a person can read
    quote: str | None = None


def _sentence(text: str, start: int, end: int, limit: int = 220) -> str:
    left = max(text.rfind(".", 0, start), text.rfind("\n", 0, start))
    rights = [i for i in (text.find(".", end), text.find("\n", end)) if i != -1]
    s = text[left + 1:(min(rights) if rights else len(text))]
    return re.sub(r"\s+", " ", s).strip(" \t*-•#:")[:limit]


def required_phd(description: str | None) -> str | None:
    """The sentence that requires a PhD, or None. "BS/MS/PhD", "PhD preferred" are not a requirement."""
    d = (description or "")[:12000]
    for m in _PHD.finditer(d):
        sent = _sentence(d, m.start(), m.end())
        if not _PHD_OPTIONAL.search(sent):
            return sent
    return None


def _desc_entry(description: str) -> str | None:
    d = description[:12000]
    for m in _DESC_ENTRY.finditer(d):
        if _DESC_ENTRY_NEG.search(d[max(0, m.start() - 40):m.start()]):
            continue
        return _sentence(d, m.start(), m.end())
    return None


#: 2026-12-06 (P4): "Software Engineer II", "SDE-2" — the second level is not a fresher role unless the
#: posting itself asks 0–2 years or welcomes new grads.
_LEVEL_TWO = re.compile(r"\b(?:sde|swe|sdet|engineer|developer|scientist|analyst|programmer|level|l)[- ]?(?:ii|2)\b(?![.\d])"
                        r"|\bii\b", re.I)


#: "Engineer I/II", "Software Engineer I and II": the first level is open too
_LEVEL_ONE_OR_TWO = re.compile(r"(?:\b|(?<=sde)|(?<=swe))(?:i|1)\s*(?:/|and|&|or|-|–)\s*(?:sde|swe)?\s*(?:ii|2)\b", re.I)


def classify(title: str | None, description: str | None = None) -> Verdict:
    """fresher | not_fresher | unknown for one posting, with the reason and the line that says so."""
    t = (title or "").strip()
    d = description or ""
    # an explicit fresher / new grad / intern word in the title outranks a loose senior word
    # ("Architect - B.arch, Fresher" is a fresher role; "architect" alone reads senior)
    if t and norm.is_senior(t) and not _TITLE_STRONG.search(t):
        return Verdict(NOT_FRESHER, "senior title", t)

    title_entry = bool(_TITLE_ENTRY.search(t)) and not _TITLE_ENTRY_NOT.search(t)
    new_grad = _NEW_GRAD.search(t) or _NEW_GRAD.search(d[:12000])
    if _SCIENTIST.search(t) and not new_grad:
        return Verdict(NOT_FRESHER, "scientist title (PhD-level) and no new-grad statement", t)
    phd = required_phd(d)
    if phd and not new_grad:
        return Verdict(NOT_FRESHER, "requires a PhD and no new-grad statement", phd)

    if t and _LEVEL_TWO.search(t) and not _TITLE_STRONG.search(t) and not _LEVEL_ONE_OR_TWO.search(t):
        quote = _desc_entry(d)
        if quote:
            return Verdict(FRESHER, "level II title, but the posting welcomes freshers / new grads", quote)
        exp = parse_experience(d)
        if exp.min_years is not None and exp.min_years <= 1 and (exp.max_years is None or exp.max_years <= 2):
            return Verdict(FRESHER, "level II title, but it asks 0–2 years", exp.quote)
        return Verdict(NOT_FRESHER, "level II title", t)

    if title_entry:
        return Verdict(FRESHER, "entry-level title", t)
    quote = _desc_entry(d)
    if quote:
        return Verdict(FRESHER, "the posting welcomes freshers / new grads", quote)

    exp = parse_experience(d)
    if exp.min_years is not None:
        y = exp.min_years
        span = f"{y:g}{'+' if exp.max_years is None else '–' + format(exp.max_years, 'g')} years"
        if y <= 1:
            return Verdict(FRESHER, f"asks {span}", exp.quote)
        return Verdict(NOT_FRESHER, f"asks {span}", exp.quote)
    return Verdict(UNKNOWN, "no experience level stated" if d.strip() else "no description to read", None)


# ------------------------------------------------------------------ P10.3: the eligibility level

def eligible_clause(Job):
    """The SQL filter for an eligible role: the stored level, or — for a row not levelled yet — the old
    fresher verdict (the hook levels every row it touches; scripts/classify_fresher.py --apply the rest)."""
    from sqlalchemy import and_, or_
    from sqlmodel import col

    return or_(col(Job.eligibility_level).in_(ELIGIBLE_LEVELS),
               and_(col(Job.eligibility_level).is_(None), col(Job.fresher) == FRESHER))


#: Titles that are not software, whatever their level (software tech only, 2026-11-02).
_HARDWARE_TITLE = re.compile(
    r"\b(hardware|mechanical|electrical|electronics?|civil|chemical|asic|fpga|rtl|vlsi|analog|rf|pcb|silicon|"
    r"firmware|embedded|manufacturing|robotics?|avionics|propulsion|optical|photonics?|mechatronics?)\b", re.I)
#: Seniority words the brief keeps excluding (norm.is_senior also runs).
_SENIOR_WORD = re.compile(r"\b(senior|sr\.?|sse|staff|principal|lead|leader|manager|architect|head|director|vp|"
                          r"vice president|chief|distinguished|fellow)\b", re.I)
#: Any level above the first: "Engineer II", "SDE-3", "L4", "SWE III".
_LEVEL_UP = re.compile(r"\b(?:sde|swe|sdet|engineer|developer|programmer|level|l)[- ]?(?:ii|iii|iv|[2-9])\b(?![.\d])"
                       r"|\b(?:ii|iii|iv)\b", re.I)
#: Early-career title words beyond the fresher ones.
_EARLY_TITLE = re.compile(
    r"\bassociate\b[^,|/(]{0,30}\b(software|engineer|developer|sde|swe|programmer)\b|"
    r"\b(software|backend|back[- ]end|frontend|front[- ]end|full[- ]?stack|data|ml|ai)\s+(?:engineer|developer)[,\s-]+associate\b|"
    r"\bjunior\b|\bjr\.?\s|\bnew[- ]grad|\bgraduate (?:software )?(?:engineer|developer)|\bearly[- ]career\b|"
    r"\bentry[- ]level\b|\bapprentice\b|\b(?:sde|swe)[- ]?(?:1|i)\b(?![- ]?(?:ii|2))|"
    r"\b(?:software )?engineer[- ](?:1|i)\b(?![- ]?(?:ii|2))", re.I)
#: An engineering role named plainly: "Software Engineer", "Backend Developer", "AI Engineer".
_PLAIN_ENG = re.compile(r"\b(engineer|developer|sde|swe|programmer)\b", re.I)
#: The posting opens the role to the first two years.
_DESC_EARLY = re.compile(
    r"\b0\s*(?:-|–|—|to)\s*[12]\s*(?:\+\s*)?(?:years?|yrs?)\b|\b1\s*(?:-|–|—|to)\s*2\s*(?:years?|yrs?)\b|"
    r"\b(?:up to|upto|less than|under|at most|maximum of)\s*(?:1|2|one|two)\s*(?:years?|yrs?)\b|"
    r"\brecent (?:college |university )?grad(?:uate)?s?\b|\bnew[- ]grad(?:uate)?s?\b|\bearly[- ]career\b", re.I)
PLAIN_NEEDS_TEXT = bool(((CONFIG.get("eligibility") or {}).get("plain_title_needs_description", True)))
_INTERN = re.compile(r"\bintern(?:ship)?s?\b", re.I)
_WHY_YEARS = re.compile(r"asks (\d+(?:\.\d+)?)")


def _min_years(description: str | None, why: str | None) -> float | None:
    """The lowest years bar the posting sets — from its text, or, when the text was read once and dropped
    (P0.2), from the stored verdict ("asks 3+ years")."""
    if description:
        y = parse_experience(description).min_years
        if y is not None:
            return y
    m = _WHY_YEARS.search(why or "")
    return float(m.group(1)) if m else None


def level(title: str | None, description: str | None = None, status: str | None = None,
          why: str | None = None) -> str:
    """fresher | early_career | not_eligible for one role (P10.3, 2026-12-07).

    `status` / `why` are the fresher verdict (classify), worked out here when not given. Early career is an
    engineering title with no seniority word and no level above I, at a posting that does not ask 3+ years:
    an early title (Associate Software Engineer, Junior, SDE-1, New Grad …), a posting that says 0–2 years /
    up to 2 years / recent graduate, or a plain title ("Backend Engineer"). Senior / lead / manager /
    architect titles, 3+ years, PhD and scientist roles, hardware and non-software stay out."""
    t = (title or "").strip()
    if status is None:
        v = classify(t, description)
        status, why = v.status, v.why
    # "intern" alone is not an engineering word here: "Marketing Intern" is not a software role
    if not t or not engineering_title(_INTERN.sub(" ", t)) or _HARDWARE_TITLE.search(t):
        return NOT_ELIGIBLE
    if status == FRESHER:
        return FRESHER
    w = (why or "").lower()
    if w.startswith(("scientist", "requires a phd")):
        return NOT_ELIGIBLE
    if (norm.is_senior(t) or _SENIOR_WORD.search(t)) and not _TITLE_STRONG.search(t):
        return NOT_ELIGIBLE
    years = _min_years(description, why)
    if years is not None and years >= 3:
        return NOT_ELIGIBLE
    d = (description or "")[:12000]
    desc_early = bool(_DESC_EARLY.search(d)) or "0–2" in w or "0-2" in w or "1–2" in w
    if _LEVEL_UP.search(t) and not _LEVEL_ONE_OR_TWO.search(t):
        return EARLY_CAREER if desc_early else NOT_ELIGIBLE
    if _EARLY_TITLE.search(t) or desc_early:
        return EARLY_CAREER
    # a plain title needs a posting that was read and did not ask 3+ years: with no text at all nobody has
    # seen the bar ("said, never assumed") — eligibility.plain_title_needs_description, on by default
    read = bool(d.strip()) or (bool(w) and not w.startswith("no description"))
    if _PLAIN_ENG.search(t) and (read or not PLAIN_NEEDS_TEXT):
        return EARLY_CAREER
    return NOT_ELIGIBLE


__all__ = ["FRESHER", "NOT_FRESHER", "UNKNOWN", "EARLY_CAREER", "NOT_ELIGIBLE", "ELIGIBLE_LEVELS", "Verdict",
           "classify", "level", "eligible", "required_phd"]
