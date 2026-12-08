"""The CSV Tejmul mails from his own n8n flow (2026-12-06, master brief P5). ZoNuLy never sends.

Exactly these 7 columns, in this order:

    Name,Company,Role,Email,Email Status,Subject,Message

    data/csv_generated/ZoNuLy-<kind>-<YYYYMMDD>-<rowcount>.csv      kind = cold | applied

Who goes in, in order (each rule is config `csv:` / `targeting:`):

1. The role: open (closed_at empty, re-checked on its board at export time), posted (else first seen)
   within freshness.max_role_age_days, a clean title (no title_issue), fresher-eligible engineering,
   India-eligible (remote_policy india_explicit | worldwide; unknown only with allow_unknown_eligibility),
   and pay ≥ the floor — or no stated pay and company_score ≥ targeting.unknown_pay_min_score.
   Per contact: the best apply_score role, preferring one in the contact's role class.
2. The person: a person (not quarantined, not do-not-contact), an address that is
   verified  contact.email, email_status "real" (proved), or
   found     contact.email_unverified from a real source (page | github | provider), not constructed
             (db.looks_guessed / email_proof.name_shaped), not an inbox / no-person / risky / bounced, not
             a GitHub noreply, not a GitHub address with no commit in 18 months, and the affiliation check
             says they still work there (found_problem) — only when csv.include_found is on (checkpoint B,
             his OK on 2026-12-06). A company-domain address beats a personal one for the same person.
   Never a person in any earlier batch, never an address already written to (the Email table and every
   sheet in data/merge_sent/), never a company that was in a cold batch in the last 7 days.
3. Order: applied rows first, then roles posted in the last 7 days, then company_score. Within a company:
   verified before found, then referral_rank. per_company_cap a company, rows_per_csv a file.
4. Subject: one of his three patterns, rotated so one company's contacts get different ones; ≤ 70
   characters. Message: his template word for word, links in <angle brackets>.
5. The rows are validated (columns, no empty Email / Role / Message, no duplicate Email, the caps) and the
   addresses checked with email-validator (syntax + MX). A failing file is not written.

Layering: pipeline level — db, outreach.handoff, poller, company_score, fresher, remote_policy, pay below;
the CLI above.
"""

from __future__ import annotations

import csv
import hashlib
import io
import logging
import re
import time
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from pathlib import Path

from pydantic import BaseModel, field_validator
from sqlmodel import col, select

from jobhunter import CONFIG, ROOT, fresher
from jobhunter import normalize as norm
from jobhunter import pay as paymod
from jobhunter import remote_policy as rp
from jobhunter.db import (AtsBoard, Company, Contact, CsvBatch, CsvBatchContact, Email, Job, get_session, init_db,
                          looks_guessed, utcnow)

log = logging.getLogger(__name__)

COLUMNS = ["Name", "Company", "Role", "Email", "Email Status", "Subject", "Message"]
OUT_DIR = ROOT / "data" / "csv_generated"
SENT_DIR = ROOT / "data" / "merge_sent"

_C = CONFIG.get("csv") or {}
_T = CONFIG.get("targeting") or {}
_F = CONFIG.get("freshness") or {}
PER_COMPANY = int(_C.get("per_company_cap", 3))
ROWS_PER_CSV = int(_C.get("rows_per_csv", 500))
INCLUDE_FOUND = bool(_C.get("include_found", False))
COOLDOWN_DAYS = int(_C.get("cold_company_cooldown_days", 7))
NEW_ROLE_DAYS = int(_C.get("new_role_days", 7))
MAX_AGE_DAYS = int(_F.get("max_role_age_days", 60))
VALIDATE_MX = bool(_C.get("validate_mx", True))
RECHECK = bool(_C.get("recheck_boards", True))
#: P10.5 (2026-12-07): a person goes in the CSV only at this employment_confidence (contacts/evidence.py);
#: 0 = off. The brief's bar is people.ready_at (0.8).
MIN_CONFIDENCE = float(_C.get("min_employment_confidence", 0) or 0)
SUBJECT_MAX = int(_C.get("subject_max_chars", 70))
SUBJECT_WEIGHTS = dict(_C.get("subjects") or {"role_at": 55, "question_role": 25, "first_name": 20})
TEMPLATES = dict(_C.get("templates") or {})
LINKS = dict((CONFIG.get("outreach") or {}).get("links") or {})
ALLOW_UNKNOWN_ELIGIBILITY = bool(_T.get("allow_unknown_eligibility", False))
#: 2026-10-26 his bar ("stipend < ₹40k = reject"); 2026-12-08: Today's 10 offered ₹5k/month Bengaluru internships
#: because the list never read the stipend
STIPEND_MIN = int(_T.get("stipend_min_inr_month", 40000))
# csv.unknown_pay_min_score overrides targeting's for the CSV only (2026-12-06, option 2: 35, with big names,
# gig marketplaces and IT-services / staffing firms left out — company_excluded)
UNKNOWN_PAY_MIN_SCORE = float(_C.get("unknown_pay_min_score", _T.get("unknown_pay_min_score", 45)))
EXCLUDE_BIG = bool(_C.get("exclude_big", True))
BIG_MIN_EMPLOYEES = int(_C.get("big_min_employees", 1000))
EXCLUDE_NAMES = {str(k).strip().lower(): str(v) for k, v in (_C.get("exclude_names") or {}).items()}
_BIG_BANDS = re.compile(r"^(1,001|5,001|10,001)")

#: found = an address someone published (a page, a commit, a provider's own listing) that nobody built
FOUND_SOURCES = ("page", "github", "provider")
_FOUND_STATUS_OK = ("", "fake:not-proved", "fake:unknown")
# 2026-12-06, Tejmul's filters for found rows (checkpoint B OK): no GitHub noreply, no GitHub address whose
# latest commit is older than 18 months, no shared inbox, and the affiliation check must say they still work
# there. A company-domain address beats a personal one for the same person.
FOUND_MAX_COMMIT_DAYS = int(round(float(_C.get("found_github_max_commit_months", 18)) * 30.44))
FOUND_AFFILIATION = tuple(_C.get("found_affiliation") or ("verified-current", "likely-current"))
_ROLE_INBOX = re.compile(r"^(?:info|hello|hi|hey|hr|careers?|jobs?|support|contact|admin|team|office|sales|"
                         r"press|media|recruit\w*|talent|people|help|mail|enquir\w*|inquir\w*|marketing|security|"
                         r"privacy|legal|billing|founders?|noreply|no-reply|do-not-reply)(?:[._+-][^@]*)?@", re.I)
_ROLE_CLASS_WORDS = {"ml": r"\b(ml|machine learning|ai|llm|data scien|applied scien)", "data": r"\bdata\b",
                     "frontend": r"front[- ]?end|react|ui\b", "backend": r"back[- ]?end|platform|infra|api",
                     "mobile": r"ios|android|mobile|flutter|react native", "devops": r"devops|sre|reliab|cloud",
                     "fullstack": r"full[- ]?stack"}


# ------------------------------------------------------------------ the row and its checks

class Row(BaseModel):
    """One CSV row. Pydantic checks the shape; validate() checks the file."""
    Name: str
    Company: str
    Role: str
    Email: str
    Email_Status: str
    Subject: str
    Message: str

    @field_validator("Name", "Company", "Role", "Email", "Subject", "Message")
    @classmethod
    def _not_empty(cls, v: str) -> str:
        if not (v or "").strip():
            raise ValueError("empty")
        return v

    @field_validator("Email_Status")
    @classmethod
    def _status(cls, v: str) -> str:
        if v not in ("verified", "found"):
            raise ValueError(f"Email Status must be verified or found, not {v!r}")
        return v

    @field_validator("Subject")
    @classmethod
    def _subject(cls, v: str) -> str:
        if len(v) > SUBJECT_MAX or re.search(r"days? ago|\.\.\.|…", v, re.I):
            raise ValueError(f"bad subject: {v!r}")
        return v

    def cells(self) -> list[str]:
        return [self.Name, self.Company, self.Role, self.Email, self.Email_Status, self.Subject, self.Message]


def validate(rows: list[Row]) -> list[str]:
    """The file-level problems (empty list = writable)."""
    problems = []
    emails = [r.Email.lower() for r in rows]
    dup = {e for e in emails if emails.count(e) > 1}
    if dup:
        problems.append(f"duplicate Email: {sorted(dup)[:5]}")
    per: dict[str, int] = {}
    for r in rows:
        per[r.Company] = per.get(r.Company, 0) + 1
    over = {c: n for c, n in per.items() if n > PER_COMPANY}
    if over:
        problems.append(f"per_company_cap {PER_COMPANY} exceeded: {over}")
    if len(rows) > ROWS_PER_CSV:
        problems.append(f"rows_per_csv {ROWS_PER_CSV} exceeded: {len(rows)}")
    return problems


def to_csv_text(rows: list[Row]) -> str:
    buf = io.StringIO()
    w = csv.writer(buf, quoting=csv.QUOTE_MINIMAL, lineterminator="\n")
    w.writerow(COLUMNS)
    for r in rows:
        w.writerow(r.cells())
    return buf.getvalue()


# ------------------------------------------------------------------ subject and message

def first_name(name: str | None) -> str:
    first = (name or "").strip().split()[0] if (name or "").strip() else "there"
    return first[:1].upper() + first[1:] if first.islower() or first.isupper() else first


def _subject_forms(role: str, company: str, first: str) -> dict[str, str]:
    return {"role_at": f"{role} at {company}", "question_role": f"Question about the {role} role",
            "first_name": f"{first}, quick question"}


def _weighted_order(company: str) -> list[str]:
    """The three forms in an order fixed per company: the first picked by the weights (seeded by the
    company name, so a re-run gives the same), the rest following — one company's contacts rotate."""
    keys = [k for k in ("role_at", "question_role", "first_name") if SUBJECT_WEIGHTS.get(k, 0) > 0]
    total = sum(SUBJECT_WEIGHTS[k] for k in keys) or 1
    x = int(hashlib.sha1(company.lower().encode()).hexdigest()[:8], 16) % total
    acc = 0
    start = 0
    for i, k in enumerate(keys):
        acc += SUBJECT_WEIGHTS[k]
        if x < acc:
            start = i
            break
    return keys[start:] + keys[:start]


def subject(role: str, company: str, first: str, nth: int) -> str:
    """The nth contact at a company gets the nth form of the company's rotation; a form over the length
    limit falls to the next shorter one."""
    forms = _subject_forms(role, company, first)
    order = _weighted_order(company)
    for k in order[nth % len(order):] + order[:nth % len(order)]:
        if len(forms[k]) <= SUBJECT_MAX:
            return forms[k]
    return forms["first_name"][:SUBJECT_MAX]


def message(kind: str, *, first: str, company: str, role: str, job_url: str | None = None) -> str:
    """His template, word for word, with the links in <angle brackets>."""
    text = TEMPLATES["cold"]
    if kind == "applied":
        cold_ask = text[text.index("I recently came across"):text.index("No problem at all if you can't.")
                        + len("No problem at all if you can't.")]
        text = text.replace(cold_ask, TEMPLATES["applied_ask"])
    return text.format(FirstName=first, Company=company, Role=role, job_url=job_url or "",
                       resume_link=LINKS.get("resume", ""), linkedin_link=LINKS.get("linkedin", ""))


# ------------------------------------------------------------------ who may be offered

def sent_addresses(session) -> set[str]:
    """Every address already written to: the pipeline's Email rows and every sheet he sent (merge_sent)."""
    out = {a.strip().lower() for a in session.exec(select(Email.to_email).where(
        col(Email.status).in_(["sent", "replied", "failed", "sending"]))).all() if a}
    for p in sorted(SENT_DIR.glob("*.csv")):
        try:
            text = p.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        out |= {m.lower() for m in re.findall(r"[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}", text)}
    return out


def offered_contact_ids(session) -> set[int]:
    """Anyone in any earlier batch (sent or not) or marked mailed by him: never offered again."""
    from jobhunter.outreach import handoff

    return handoff.spent_contact_ids(session)            # a void batch's people are free again


def cooled_companies(session, kind: str, now: datetime) -> set[int]:
    """Companies in a cold batch in the last cold_company_cooldown_days."""
    if kind != "cold":
        return set()
    since = now - timedelta(days=COOLDOWN_DAYS)
    ns = list(session.exec(select(CsvBatch.n).where(CsvBatch.kind == "cold", CsvBatch.created_at >= since)).all())
    if not ns:
        return set()
    return {c for c in session.exec(select(CsvBatchContact.company_id).where(
        col(CsvBatchContact.batch_n).in_(ns))).all() if c}


def address_of(c: Contact, include_found: bool | None = None) -> tuple[str, str] | None:
    """(address, verified | found) — or None when this person has nothing the CSV may carry."""
    include_found = INCLUDE_FOUND if include_found is None else include_found
    if c.quarantined or c.do_not_contact:
        return None
    if c.email and (c.email_status or "") == "real":
        return c.email.strip().lower(), "verified"
    if not include_found or not c.email_unverified:
        return None
    if (c.email_source or "") not in FOUND_SOURCES or not (c.email_proof_url or "").strip():
        return None
    if (c.email_status or "") not in _FOUND_STATUS_OK:
        return None
    from jobhunter import email_proof

    if looks_guessed(c) or email_proof.name_shaped(c.email_unverified, c.name):
        return None                                   # never guessed, never pattern-made: unchanged
    if found_problem(c):
        return None
    return c.email_unverified.strip().lower(), "found"


def found_problem(c: Contact, now: datetime | None = None) -> str | None:
    """Why a found address may not go in (None = it may): Tejmul's filters of 2026-12-06."""
    addr = (c.email_unverified or "").strip().lower()
    if addr.endswith("users.noreply.github.com"):
        return "github noreply"
    if (c.email_kind or "") == "generic" or _ROLE_INBOX.match(addr):
        return "shared inbox"
    if (c.email_source or "") == "github":
        last = c.last_commit_at
        if last is None or ((now or utcnow()) - last.replace(tzinfo=None)).days > FOUND_MAX_COMMIT_DAYS:
            return "github, last commit over 18 months ago"
    if (c.affiliation or "") not in FOUND_AFFILIATION:
        return "affiliation check does not say they still work there"
    if (c.email_kind or "") == "other":
        return "address on another organisation's domain"
    return None


#: words a page puts where a name goes ("Gould St", "Andheri East", "Grievance Officer", "Why Choose",
#: "Reach Us", "Bansal Title" — the first found batch, 2026-12-06)
_JUNK_NAME_WORDS = {"st", "street", "road", "rd", "lane", "marg", "nagar", "avenue", "ave", "east", "west", "north",
                    "south", "floor", "building", "sector", "phase", "tower", "officer", "grievance", "grievances",
                    "title", "choose", "reach", "us", "upgrade", "upgrades", "team", "desk", "office", "hq",
                    "global", "india", "singapore", "headquarters", "address", "email", "mail", "write", "why"}


def name_problem(c: Contact, company: Company | None) -> str | None:
    """Why the name on this row is not this address's person (None = it is). For found rows only:
    a page puts headings, street names and inbox labels where names go, so the name must be a person's,
    must not carry the company's name, and must agree with the address it is mailed at."""
    from jobhunter import guardrails

    name = (c.name or "").strip()
    addr = (c.email_unverified or "").strip().lower()
    chk = guardrails.lead_name(name, notes=c.research_notes, name_source=c.name_source,
                               has_profile=bool(c.github or c.linkedin or c.handle))
    if not chk:
        return f"name: {chk.reason}" if getattr(chk, "reason", None) else "name: not a person"
    words = [w for w in re.split(r"[^a-z]+", name.lower()) if w]
    if set(words) & _JUNK_NAME_WORDS:
        return "name: a page label, not a person"
    co_words = {w for w in re.split(r"[^a-z]+", (company.name if company else "").lower()) if len(w) >= 3}
    if co_words & set(words):
        return "name: carries the company's name"
    local = re.sub(r"[^a-z]", "", addr.split("@", 1)[0])
    if not any(len(w) >= 3 and (w in local or (len(local) >= 3 and w.startswith(local[:max(3, len(w) - 2)])))
               for w in words):
        return "name: does not match the address"
    return None


def company_domain(addr: str, company: Company | None, contact: Contact | None = None) -> bool:
    """Is the address on the company's own domain?"""
    if contact is not None and (contact.email_kind or "") == "company":
        return True
    dom = addr.rsplit("@", 1)[-1].lower()
    site = (company.domain or "") if company else ""
    if not site and company and company.website:
        from jobhunter import admission
        site = admission.registrable(admission.host_of(company.website)) or ""
    site = site.lower()
    return bool(site) and (dom == site or dom.endswith("." + site))


def one_per_person(chosen: list[tuple[Contact, tuple[str, str]]], company: Company | None
                   ) -> tuple[list[tuple[Contact, tuple[str, str]]], int]:
    """One row a person (same name at the company): verified first, then a company-domain address over a
    personal one, then referral_rank. Returns the rows in that order and how many were dropped."""
    best: dict[str, tuple] = {}
    for p, addr in chosen:
        key = re.sub(r"[^a-z]", "", (p.name or "").lower()) or f"id{p.id}"
        rank = (addr[1] != "verified", not company_domain(addr[0], company, p), -(p.referral_rank or 0))
        if key not in best or rank < best[key][0]:
            best[key] = (rank, p, addr)
    rows = sorted(best.values(), key=lambda x: x[0])
    return [(p, addr) for _r, p, addr in rows], len(chosen) - len(rows)


def company_excluded(c: Company) -> str | None:
    """Why this company may not go in a CSV even with an eligible role (None = it may): a big or famous
    name, a gig marketplace, an IT-services / staffing firm, or a name on csv.exclude_names."""
    from jobhunter import admission
    from jobhunter import remote

    name, desc = c.name or "", (c.description or "")
    listed = EXCLUDE_NAMES.get(name.strip().lower())
    if listed:
        return listed
    if remote.GIG.search(name) or remote.GIG.search(desc[:300]):
        return "gig marketplace / staffing"
    if (admission._STAFFING_NAME.search(name) or admission._IT_SERVICES_NAME.search(name)
            or admission._IT_SERVICES_TEXT.search(desc[:8000])):
        return "IT services / staffing"
    if not EXCLUDE_BIG:
        return None
    if admission.famous(name):
        return "big name (famous list)"
    if (c.team_size or 0) >= BIG_MIN_EMPLOYEES or _BIG_BANDS.match(c.size_band or ""):
        return "big company (1,000+ employees)"
    return None


def role_ok(job: Job, company: Company, now: datetime, *, max_age_days: int | None = None,
            unknown_pay_min: float | None = None, visa_route: bool | None = None) -> str | None:
    """Why this role may NOT go in a CSV (None = it may). Today's 10 (P6) reuses it with its own age
    window and `unknown_pay_min=0` (no stated pay is fine there). A region-locked role with a visa route
    (jobhunter/visa_route.py, 2026-12-09) is not refused for its region — on Apply and, since "not just in apply
    add the companies too", in the CSV as well; visa_route=False turns that off for one call."""
    max_age = MAX_AGE_DAYS if max_age_days is None else max_age_days
    min_score = UNKNOWN_PAY_MIN_SCORE if unknown_pay_min is None else unknown_pay_min
    if job.closed_at is not None:
        return "closed"
    if job.title_issue:
        return f"title: {job.title_issue}"
    if re.search(r"\bunpaid\b|\bequity[- ]only\b|\bno stipend\b", job.title or "", re.I):
        return "unpaid"
    when = job.posted_at or job.first_seen_at
    if when and now - when > timedelta(days=max_age):
        return f"posted over {max_age} days ago"
    if not fresher.eligible(job) or not norm.title_relevant(job.title):
        return "not a fresher / early-career software role"
    pol = rp.classify(job.location, job.description)
    if not pol.eligible and not (ALLOW_UNKNOWN_ELIGIBILITY and pol.label == rp.UNKNOWN):
        from jobhunter import visa_route as vr
        if visa_route is None:
            visa_route = vr.ENABLED
        if not (visa_route and pol.label == rp.REGION_LOCKED and vr.route(job.location, job.description, job.title,
                                                                              company.name)):
            return f"cannot hire from India ({pol.label})"
    monthly = job.stipend_inr_month or norm.monthly_inr_pay(job.salary_raw, job.description)
    if monthly and monthly < STIPEND_MIN:
        return f"stipend ₹{monthly:,}/month under ₹{STIPEND_MIN:,}"
    v = paymod.verdict(paymod.job_pay(job, company))
    if v == "below":
        return "pay below the floor"
    if v == "unknown" and (company.company_score or 0) < min_score:
        return f"no stated pay and company_score {company.company_score or 0:g} < {min_score:g}"
    return None


def _role_for(contact: Contact, roles: list[Job]) -> Job:
    """The best apply_score role, preferring one in the contact's role class."""
    rc = (contact.role_class or "").lower()
    rx = next((v for k, v in _ROLE_CLASS_WORDS.items() if k in rc), None)
    if rx:
        match = [j for j in roles if re.search(rx, j.title, re.I)]
        if match:
            return max(match, key=_role_rank)
    return max(roles, key=_role_rank)


def confidence_problem(p: Contact, bar: float | None = None) -> str | None:
    """P10.5: why a person is not outreach-ready yet — employment_confidence under csv.min_employment_confidence."""
    bar = MIN_CONFIDENCE if bar is None else bar
    if bar and (p.employment_confidence or 0) < bar:
        return f"employment confidence under {bar:g}"
    return None


def _role_rank(j: Job) -> tuple:
    """apply_score first; at an equal score a fresher role beats an early-career one (P10.3)."""
    return (j.apply_score or 0, getattr(j, "eligibility_level", None) == fresher.FRESHER)


# ------------------------------------------------------------------ building a batch

@dataclass
class Plan:
    kind: str
    rows: list[Row] = field(default_factory=list)
    picks: list[dict] = field(default_factory=list)       # contact_id, company_id, job_id, email, status
    skipped: dict[str, int] = field(default_factory=dict)
    per_company: dict[str, int] = field(default_factory=dict)
    recheck: dict = field(default_factory=dict)
    problems: list[str] = field(default_factory=list)


def _skip(plan: Plan, why: str) -> None:
    plan.skipped[why] = plan.skipped.get(why, 0) + 1


def _eligible_roles(session, now: datetime, plan: Plan, company_ids: set[int] | None = None) -> dict[int, list[Job]]:
    stmt = select(Job).where(col(Job.closed_at).is_(None), col(Job.company_id).is_not(None),
                             fresher.eligible_clause(Job))
    if company_ids is not None:
        stmt = stmt.where(col(Job.company_id).in_(list(company_ids)))
    out: dict[int, list[Job]] = {}
    companies: dict[int, Company] = {}
    for j in session.exec(stmt).all():
        c = companies.get(j.company_id) or session.get(Company, j.company_id)
        companies[j.company_id] = c
        if c is None or c.status is not None or c.do_not_contact:
            _skip(plan, "company inactive or do-not-contact")
            continue
        why_co = company_excluded(c)
        if why_co:
            _skip(plan, f"company: {why_co}")
            continue
        why = role_ok(j, c, now)
        if why:
            _skip(plan, "role: " + re.sub(r" and company_score [\d.]+ < ", " and company_score < ", why.split(" (")[0]))
            continue
        out.setdefault(j.company_id, []).append(j)
    return out


def _applied_company_jobs(session) -> dict[int, int]:
    """company_id -> job_id for roles he marked Applied (P6), not yet asked about."""
    try:
        from jobhunter.db import Application
    except ImportError:
        return {}
    rows = session.exec(select(Application).where(Application.status == "applied")).all()
    return {a.company_id: a.job_id for a in rows if a.company_id}


def build(kind: str = "cold", *, limit: int | None = None, include_found: bool | None = None,
          recheck: bool | None = None, now: datetime | None = None) -> Plan:
    """Choose the rows. Writes nothing to the database except what the board re-check reads."""
    init_db()
    now = now or utcnow()
    plan = Plan(kind=kind)
    recheck = RECHECK if recheck is None else recheck
    with get_session() as s:
        applied = _applied_company_jobs(s)
        if kind == "applied" and not applied:
            plan.problems.append("no role is marked Applied yet (the /apply page, P6)")
            return plan
        roles = _eligible_roles(s, now, plan, set(applied) if kind == "applied" else None)
    if recheck and roles:
        from jobhunter import poller

        with get_session() as s:
            board_ids = list(s.exec(select(AtsBoard.id).where(col(AtsBoard.company_id).in_(list(roles)))).all())
        t0 = time.monotonic()
        plan.recheck = poller.recheck(board_ids) if board_ids else {"boards": 0}
        plan.recheck["seconds"] = round(time.monotonic() - t0, 1)
        with get_session() as s:
            roles = _eligible_roles(s, now, Plan(kind=kind), set(roles))     # what is still open
    with get_session() as s:
        offered = offered_contact_ids(s)
        sent = sent_addresses(s)
        cooled = cooled_companies(s, kind, now)
        companies = {cid: s.get(Company, cid) for cid in roles}
        cands = []
        for cid, rlist in roles.items():
            if cid in cooled:
                _skip(plan, "company in a cold batch in the last 7 days")
                continue
            c = companies[cid]
            people = s.exec(select(Contact).where(Contact.company_id == cid)).all()
            chosen = []
            for p in people:
                if not (p.name or "").strip():
                    _skip(plan, "person has no name")
                    continue
                if p.id in offered:
                    _skip(plan, "person already in a batch or mailed")
                    continue
                low = confidence_problem(p)
                if low:
                    _skip(plan, low)
                    continue
                addr = address_of(p, include_found)
                if addr and addr[1] == "found":
                    nwhy = name_problem(p, c)
                    if nwhy:
                        _skip(plan, f"found address: {nwhy}")
                        continue
                if not addr:
                    why = found_problem(p) if (include_found if include_found is not None else INCLUDE_FOUND) \
                        and p.email_unverified and not p.email else None
                    _skip(plan, f"found address: {why}" if why else "no usable address")
                    continue
                if addr[0] in sent:
                    _skip(plan, "address already written to")
                    continue
                chosen.append((p, addr))
            chosen, dropped = one_per_person(chosen, c)
            for _ in range(dropped):
                _skip(plan, "same person, a company-domain address preferred")
            if not chosen:
                continue
            if kind == "applied":
                job_list = [j for j in rlist if j.id == applied.get(cid)] or rlist
            else:
                job_list = rlist
            newest = max(((j.posted_at or j.first_seen_at) or datetime.min) for j in job_list)
            cands.append((cid in applied, newest >= now - timedelta(days=NEW_ROLE_DAYS), c.company_score or 0,
                          c, job_list, chosen[:PER_COMPANY]))
        cands.sort(key=lambda x: (not x[0], not x[1], -x[2]))
        seen_addr: set[str] = set()
        for _applied, _new, _score, c, job_list, chosen in cands:
            n = 0
            for p, (addr, status) in chosen:
                if len(plan.rows) >= (limit or ROWS_PER_CSV):
                    break
                if addr in seen_addr:
                    continue
                if VALIDATE_MX and not deliverable(addr):
                    _skip(plan, "email-validator: syntax or MX failed")
                    continue
                job = _role_for(p, job_list)
                first = first_name(p.name)
                try:
                    row = Row(Name=p.name or "", Company=c.name, Role=job.title, Email=addr, Email_Status=status,
                              Subject=subject(job.title, c.name, first, n),
                              Message=message(kind, first=first, company=c.name, role=job.title, job_url=job.url))
                except ValueError as e:                # pydantic's ValidationError is a ValueError
                    field_ = (getattr(e, "errors", lambda: [{}])() or [{}])[0].get("loc", ("row",))[0]
                    _skip(plan, f"row failed its check: {field_}")
                    continue
                plan.rows.append(row)
                plan.picks.append({"contact_id": p.id, "company_id": c.id, "job_id": job.id, "email": addr,
                                   "email_status": status})
                plan.per_company[c.name] = plan.per_company.get(c.name, 0) + 1
                seen_addr.add(addr)
                n += 1
    plan.problems += validate(plan.rows)
    return plan


_MX_CACHE: dict[str, bool] = {}


def deliverable(addr: str) -> bool:
    """email-validator: the syntax, and that the domain has a mail server (MX). Cached per domain."""
    from email_validator import EmailNotValidError, validate_email

    try:
        validate_email(addr, check_deliverability=False)
    except EmailNotValidError:
        return False
    domain = addr.rsplit("@", 1)[-1]
    if domain not in _MX_CACHE:
        try:
            validate_email(addr, check_deliverability=True, timeout=10)
            _MX_CACHE[domain] = True
        except EmailNotValidError:
            _MX_CACHE[domain] = False
        except Exception:  # noqa: BLE001 — a DNS hiccup is not proof of a dead domain
            _MX_CACHE[domain] = True
    return _MX_CACHE[domain]


def write(plan: Plan, *, today: datetime | None = None) -> dict:
    """Write the file and record the batch. Refuses when the plan has problems or no rows."""
    from jobhunter.outreach import handoff

    if plan.problems:
        return {"written": False, "problems": plan.problems}
    if not plan.rows:
        return {"written": False, "problems": ["no rows"]}
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    day = (today or datetime.now()).strftime("%Y%m%d")
    path = OUT_DIR / f"ZoNuLy-{plan.kind}-{day}-{len(plan.rows)}.csv"
    if path.exists():
        path = path.with_name(path.stem + f"-{datetime.now():%H%M%S}.csv")
    path.write_text(to_csv_text(plan.rows), encoding="utf-8")
    with get_session() as s:
        n = handoff.next_number(s)
        batch = CsvBatch(n=n, count=len(plan.rows), kind=plan.kind, path=str(path.relative_to(ROOT)))
        s.add(batch)
        for pk in plan.picks:
            s.add(CsvBatchContact(batch_n=n, contact_id=pk["contact_id"], company_id=pk["company_id"],
                                  job_id=pk["job_id"], email=pk["email"], email_status=pk["email_status"]))
        s.commit()
    return {"written": True, "path": str(path), "batch": f"CSV{n}", "rows": len(plan.rows)}


def mask(addr: str) -> str:
    user, _, dom = addr.partition("@")
    return f"{user[:2]}***@{dom}"


def summary(plan: Plan, *, show: int = 3) -> dict:
    """The dry-run report: counts per company, why people and roles were left out, the first rows (masked)."""
    by_status: dict[str, int] = {}
    for pk in plan.picks:
        by_status[pk["email_status"]] = by_status.get(pk["email_status"], 0) + 1
    first = []
    for r in plan.rows[:show]:
        d = r.model_dump()
        d["Email"] = mask(d["Email"])
        first.append(d)
    return {"kind": plan.kind, "rows": len(plan.rows), "companies": len(plan.per_company),
            "by_email_status": by_status, "per_company": dict(sorted(plan.per_company.items(), key=lambda x: -x[1])),
            "skipped": dict(sorted(plan.skipped.items(), key=lambda x: -x[1])), "recheck": plan.recheck,
            "problems": plan.problems, "first_rows": first, "include_found": INCLUDE_FOUND}


# ------------------------------------------------------------------ his n8n flow's results

_SENT_WORDS = {"sent", "delivered", "ok", "success", "done", "true", "yes", "mailed"}
_BOUNCE_WORDS = {"bounced", "bounce", "hard bounce", "hard_bounce", "undeliverable", "invalid", "rejected"}
_FAIL_WORDS = {"failed", "fail", "error", "false", "no", "skipped"}


def _result_word(raw: str | None) -> str | None:
    v = (raw or "").strip().lower()
    if not v:
        return None
    if v in _BOUNCE_WORDS or "bounce" in v or "undeliver" in v:
        return "bounced"
    if v in _SENT_WORDS:
        return "sent"
    if v in _FAIL_WORDS:
        return "failed"
    return None


def read_results(text: str) -> list[tuple[str, str]]:
    """(address, sent | bounced | failed) per row of a results sheet. Any column layout: the address is the
    'Email' column (or the first cell holding an @), the result the first of Status / Result / State /
    Send Status / Bounced. A row with no recognisable result is taken as sent (the sheet lists what
    went out) unless a Bounced column says yes."""
    out = []
    rdr = csv.DictReader(io.StringIO(text))
    for row in rdr:
        low = {(k or "").strip().lower(): (v or "") for k, v in row.items()}
        addr = (low.get("email") or low.get("email address") or low.get("to") or "").strip().lower()
        if "@" not in addr:
            addr = next((v.strip().lower() for v in low.values() if re.fullmatch(r"\s*[^@\s,]+@[^@\s,]+\.\w+\s*", v)), "")
        if not addr:
            continue
        res = None
        for k in ("status", "result", "state", "send status", "send_status", "delivery", "outcome"):
            res = res or _result_word(low.get(k))
        if (low.get("bounced") or "").strip().lower() in {"true", "yes", "1", "y"}:
            res = "bounced"
        out.append((addr, res or "sent"))
    return out


def import_results(path: Path, *, now: datetime | None = None, dry_run: bool = False) -> dict:
    """P5: what his n8n flow did with a ZoNuLy CSV.
        sent     → contact.mailed_by_tejmul_at (never offered again) and the batch row's result
        bounced  → the address comes off the contact (kept as dead_email, email_status "bounced",
                   on the email_removed blocklist so no writer brings it back), the row's result
        failed   → only the row's result (nothing left his outbox; the person may be offered again
                   only in a new batch, which the batch lock already prevents)
        an applied-batch row that went out → its Application becomes referral_requested
    Every sheet is filed in data/merge_sent/ (SENT) unless every row failed."""
    from jobhunter.db import Application, ApplicationEvent, EmailRemoved

    now = now or utcnow()
    text = Path(path).read_text(encoding="utf-8", errors="replace")
    rows = read_results(text)
    out = {"rows": len(rows), "sent": 0, "bounced": 0, "failed": 0, "matched": 0, "unknown": 0,
           "referral_requested": 0, "by_status": {}, "dry_run": dry_run}
    with get_session() as s:
        for addr, res in rows:
            out[res] += 1
            bcs = s.exec(select(CsvBatchContact).where(CsvBatchContact.email == addr)).all()
            contacts = s.exec(select(Contact).where((Contact.email == addr) | (Contact.email_unverified == addr))).all()
            if not bcs and not contacts:
                out["unknown"] += 1
                continue
            out["matched"] += 1
            for bc in bcs:
                st = bc.email_status or "unknown"
                d = out["by_status"].setdefault(st, {"sent": 0, "bounced": 0, "failed": 0})
                d[res] += 1
                bc.result, bc.result_at = res, now
                s.add(bc)
                batch = s.get(CsvBatch, bc.batch_n)
                if res != "failed" and batch is not None and batch.kind == "applied" and bc.job_id:
                    a = s.exec(select(Application).where(Application.job_id == bc.job_id)).first()
                    if a is not None and a.status == "applied":
                        prev, a.status, a.status_at = a.status, "referral_requested", now
                        s.add(a)
                        s.add(ApplicationEvent(application_id=a.id, at=now, status_from=prev,
                                               status_to="referral_requested", by="import",
                                               note=f"referral ask sent to {mask(addr)} (CSV{bc.batch_n})"))
                        out["referral_requested"] += 1
            for c in contacts:
                if res in ("sent", "bounced") and c.mailed_by_tejmul_at is None:
                    c.mailed_by_tejmul_at = now
                if res == "bounced":
                    field = "email" if (c.email or "").lower() == addr else "email_unverified"
                    if field == "email":
                        c.email = None
                    else:
                        c.email_unverified = None
                    c.dead_email, c.email_status = addr, "bounced"
                    c.research_notes = f"{c.research_notes or ''}\naddress bounced (n8n) {now:%Y-%m-%d}: {addr}".strip()[:2000]
                    s.add(c)
                    s.flush()
                    if not s.exec(select(EmailRemoved).where(EmailRemoved.address == addr)).first():
                        s.add(EmailRemoved(address=addr, contact_id=c.id, company_id=c.company_id, field=field,
                                           reasons="bounced (his n8n send results)", batch="send-results"))
                s.add(c)
        if dry_run:
            s.rollback()
        else:
            s.commit()
    if not dry_run and (out["sent"] or out["bounced"]):
        SENT_DIR.mkdir(parents=True, exist_ok=True)
        dest = SENT_DIR / f"{now:%Y-%m-%d}-results-{Path(path).name}"
        if Path(path).resolve().parent != SENT_DIR.resolve():
            dest.write_text(text, encoding="utf-8")
            out["filed"] = str(dest.relative_to(ROOT)) if dest.is_relative_to(ROOT) else str(dest)
    return out


__all__ = ["COLUMNS", "Plan", "Row", "address_of", "build", "deliverable", "import_results", "message",
           "read_results", "role_ok", "subject", "summary", "to_csv_text", "validate", "write"]
