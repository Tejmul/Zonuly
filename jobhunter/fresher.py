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

from jobhunter import normalize as norm
from jobhunter.needs import parse_experience

FRESHER, NOT_FRESHER, UNKNOWN = "fresher", "not_fresher", "unknown"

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
    review issue 7): fresher by its own posting (Job.fresher) AND an engineering title. latch.bio
    was #1 and "T1 ready to ask" on one "AI Biologist" role, scored 40/100 as not engineering."""
    return getattr(job, "fresher", None) == FRESHER and engineering_title(getattr(job, "title", None))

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


__all__ = ["FRESHER", "NOT_FRESHER", "UNKNOWN", "Verdict", "classify", "required_phd"]
