"""Evidence that a person still works at a company, and how well a company's people are covered (P10.5, 2026-12-07,
system docs/P10-PEOPLE-BRIEF-2026-12.md).

* Every signal that ties a contact to a company is one ``contact_evidence`` row: what it was (``source_type``),
  where (``source_url``), a short verbatim snippet, when it was seen, when the person last did the thing (a commit)
  and when it stops counting. Weights and lifetimes are config (``people.evidence``).
* ``employment_confidence`` = 1 − Π(1 − wᵢ) over the unexpired rows; a commit fades linearly to 0 at its lifetime.
  Outreach-ready at ``people.ready_at`` (0.8), together with the existing affiliation check.
* ``people_coverage`` = min(1, 0.35·E + 0.25·M + 0.25·R + 0.15·F): E = min(engineers ≥ ready_at, 3) / 3; M an
  engineering manager or CTO known, R a recruiter known, F a founder known (known = ≥ ``people.known_at``). The
  people engine stops at ``people.coverage_stop`` and re-queues a company when its evidence expires.
* ``contact_identity`` keys (GitHub login, Bluesky DID, HF user, personal site, LinkedIn URL, address) name one
  human, so the same person found twice is merged. A commit-log address lives only there, never exported (P10.6).

Writes go through Core statements, not the ORM, so the contact name / guessed-address hooks never re-run on a row
that only gains a number. The address proof triggers fire only on the address columns, which this never touches.
"""

from __future__ import annotations

import logging
import re
from collections import defaultdict
from dataclasses import dataclass
from datetime import datetime, timedelta

from sqlalchemy import bindparam, insert, update
from sqlmodel import col, select

from jobhunter import CONFIG
from jobhunter.db import Company, Contact, ContactEvidence, ContactIdentity, get_session, init_db, utcnow

log = logging.getLogger(__name__)

_P = CONFIG.get("people") or {}
READY_AT = float(_P.get("ready_at", 0.8))
KNOWN_AT = float(_P.get("known_at", 0.5))
COVERAGE_STOP = float(_P.get("coverage_stop", 0.8))
#: source_type -> (weight, days it lasts or None)
EVIDENCE: dict[str, tuple[float, int | None]] = {
    k: (float(v[0]), (int(v[1]) if v[1] is not None else None)) for k, v in (_P.get("evidence") or {}).items()}
FADING = {"github_commit"}
TOS = ("official_api", "first_party_page", "public_record", "manual")
KEY_TYPES = ("github_login", "bsky_did", "hf_user", "site_url", "email", "linkedin_url")


# ------------------------------------------------------------------ the arithmetic (pure)

def lifetime(source_type: str, observed_at: datetime, activity_at: datetime | None = None) -> tuple[float, datetime | None]:
    """(weight, expires_at) for a new signal. A fading signal (a commit) runs from the activity, others from when
    it was seen."""
    if source_type not in EVIDENCE:
        raise ValueError(f"unknown evidence source_type {source_type!r} — add it to config people.evidence")
    w, days = EVIDENCE[source_type]
    if days is None:
        return w, None
    start = (activity_at or observed_at) if source_type in FADING else observed_at
    return w, start + timedelta(days=days)


def weight_now(source_type: str, weight: float, observed_at: datetime, activity_at: datetime | None,
               expires_at: datetime | None, now: datetime) -> float:
    """What one signal is worth today: 0 once expired; a commit fades linearly from its activity to expiry."""
    if expires_at is not None and now >= expires_at:
        return 0.0
    if source_type in FADING and expires_at is not None:
        start = activity_at or observed_at
        span = (expires_at - start).total_seconds()
        if span <= 0:
            return 0.0
        return weight * max(0.0, 1 - (now - start).total_seconds() / span)
    return weight


def confidence(weights: list[float]) -> float:
    """1 − Π(1 − wᵢ)."""
    p = 1.0
    for w in weights:
        p *= 1 - max(0.0, min(1.0, w))
    return round(1 - p, 4)


_CTO = re.compile(r"\b(cto|chief technology officer|vp,? (?:of )?engineering|head of engineering)\b", re.I)


def bucket(role_class: str | None, role: str | None) -> str | None:
    """E (engineer), M (eng manager / CTO), R (recruiter), F (founder) — or None."""
    rc, r = (role_class or "").lower(), role or ""
    if _CTO.search(r) or rc == "eng_manager":
        return "M"
    if rc == "founder":
        return "F"
    if rc in ("recruiter", "tech_recruiter"):
        return "R"
    if rc in ("engineer", "senior_engineer"):
        return "E"
    return None


def coverage(people: list[tuple[str | None, str | None, float]]) -> float:
    """min(1, .35·E + .25·M + .25·R + .15·F) over (role_class, role, employment_confidence)."""
    eng = sum(1 for rc, r, c in people if bucket(rc, r) == "E" and c >= READY_AT)
    known = {bucket(rc, r) for rc, r, c in people if c >= KNOWN_AT}
    if any(_CTO.search(r or "") and c >= KNOWN_AT for rc, r, c in people):
        known.add("M")
    return round(min(1.0, 0.35 * min(eng, 3) / 3 + 0.25 * ("M" in known) + 0.25 * ("R" in known)
                     + 0.15 * ("F" in known)), 4)


# ------------------------------------------------------------------ writing

def _norm_key(key_type: str, value: str) -> str:
    v = (value or "").strip()
    if key_type in ("github_login", "hf_user", "email", "bsky_did"):
        v = v.lower()
    if key_type in ("site_url", "linkedin_url"):
        v = re.sub(r"^https?://(www\.|[a-z]{2}\.)?", "", v.lower()).rstrip("/")
    return v


def add(session, contact_id: int, source_type: str, *, tos_basis: str, source_url: str | None = None,
        evidence_text: str | None = None, observed_at: datetime | None = None, activity_at: datetime | None = None,
        backfilled: bool | None = None) -> ContactEvidence:
    """Record one signal. The same (contact, type, url) seen again is refreshed, not duplicated."""
    if tos_basis not in TOS:
        raise ValueError(f"tos_basis must be one of {TOS}")
    now = observed_at or utcnow()
    w, exp = lifetime(source_type, now, activity_at)
    row = session.exec(select(ContactEvidence).where(ContactEvidence.contact_id == contact_id,
                                                     ContactEvidence.source_type == source_type,
                                                     ContactEvidence.source_url == source_url)).first()
    if row is None:
        row = ContactEvidence(contact_id=contact_id, source_type=source_type, source_url=source_url, weight=w,
                              tos_basis=tos_basis, backfilled=backfilled)
    row.evidence_text = (evidence_text or row.evidence_text or "")[:300] or None
    row.observed_at, row.activity_at, row.weight, row.expires_at = now, activity_at or row.activity_at, w, exp
    session.add(row)
    return row


def add_identity(session, contact_id: int, key_type: str, key_value: str) -> int | None:
    """Record an identity key. Returns the contact that already holds it (another row for the same human), or
    None when the key is new or already this contact's."""
    if key_type not in KEY_TYPES:
        raise ValueError(f"key_type must be one of {KEY_TYPES}")
    v = _norm_key(key_type, key_value)
    if not v:
        return None
    have = session.exec(select(ContactIdentity).where(ContactIdentity.key_type == key_type,
                                                      ContactIdentity.key_value == v)).first()
    if have is None:
        session.add(ContactIdentity(contact_id=contact_id, key_type=key_type, key_value=v))
        return None
    return have.contact_id if have.contact_id != contact_id else None


# ------------------------------------------------------------------ recompute

def recompute(company_ids: list[int] | None = None, now: datetime | None = None) -> dict:
    """employment_confidence for every contact (of these companies), then people_coverage for their companies."""
    init_db()
    now = now or utcnow()
    out = {"contacts": 0, "ready": 0, "companies": 0, "covered": 0}
    with get_session() as s:
        cq = select(Contact.id, Contact.company_id, Contact.role_class, Contact.role, Contact.quarantined,
                    Contact.do_not_contact, Contact.affiliation)
        if company_ids is not None:
            cq = cq.where(col(Contact.company_id).in_(company_ids))
        contacts = s.exec(cq).all()
        ids = [c[0] for c in contacts]
        weights: dict[int, list[float]] = defaultdict(list)
        for i in range(0, len(ids), 20000):
            for e in s.exec(select(ContactEvidence.contact_id, ContactEvidence.source_type, ContactEvidence.weight,
                                   ContactEvidence.observed_at, ContactEvidence.activity_at,
                                   ContactEvidence.expires_at).where(
                    col(ContactEvidence.contact_id).in_(ids[i:i + 20000]))).all():
                weights[e[0]].append(weight_now(e[1], e[2], e[3], e[4], e[5], now))
        conf = {cid: confidence(weights.get(cid, [])) for cid in ids}
        tbl = Contact.__table__
        s.execute(update(tbl).where(tbl.c.id == bindparam("cid")).values(employment_confidence=bindparam("conf")),
                  [{"cid": cid, "conf": v} for cid, v in conf.items()])
        by_company: dict[int, list] = defaultdict(list)
        for cid, comp, rc, role, quar, dnc, aff in contacts:
            if quar or dnc or aff == "generic":
                continue
            by_company[comp].append((rc, role, conf[cid]))
        targets = set(company_ids) if company_ids is not None else {c[1] for c in contacts}
        ctbl = Company.__table__
        rows = [{"coid": co, "cov": coverage(by_company.get(co, [])), "at": now} for co in targets]
        if rows:
            s.execute(update(ctbl).where(ctbl.c.id == bindparam("coid"))
                      .values(people_coverage=bindparam("cov"), people_coverage_at=bindparam("at")), rows)
        s.commit()
    out.update(contacts=len(conf), ready=sum(1 for v in conf.values() if v >= READY_AT), companies=len(rows),
               covered=sum(1 for r in rows if r["cov"] >= COVERAGE_STOP))
    return out


def recompute_all() -> dict:
    """The daily job (schedule ``people.recompute``, 05:00 IST): confidence, coverage, expiry."""
    from jobhunter import runs

    with runs.track_run("people.recompute", kind="enrich") as rec:
        out = recompute()
        rec.absorb({"fetched": out["contacts"], "new": out["ready"]})
        rec.note(**out)
    return out


# ------------------------------------------------------------------ backfill from what contact rows already say

#: contact.affiliation_source -> (source_type, tos_basis)
_AFF_MAP = {
    "team-page": ("team_page", "first_party_page"), "site-team": ("team_page", "first_party_page"),
    "org-member": ("github_org", "official_api"), "profile-company": ("github_search", "official_api"),
    "linkedin-headline": ("search_hint", "public_record"), "public-mention": ("public_mention", "public_record"),
    "company-address": ("company_address", "public_record"), "live-mailbox": ("live_mailbox", "public_record"),
}
_GH_LOGIN = re.compile(r"github\.com/([A-Za-z0-9-]{1,39})/?$")


@dataclass
class Backfill:
    evidence: list[dict]
    identities: list[dict]
    conflicts: int
    by_type: dict[str, int]


def plan_backfill(contacts: list, have_ev: set[tuple], have_keys: dict[tuple, int]) -> Backfill:
    """The evidence and identity rows the stored contact columns already justify (pure)."""
    ev: list[dict] = []
    ids: list[dict] = []
    conflicts = 0
    by_type: dict[str, int] = defaultdict(int)
    keys = dict(have_keys)
    for c in contacts:
        if c.affiliation == "generic":
            continue                                     # a role inbox, not a person
        seen = c.affiliation_checked_at or c.created_at or utcnow()
        sigs = []
        m = _AFF_MAP.get(c.affiliation_source or "")
        if m:
            url = c.linkedin if m[0] == "search_hint" else (c.email_proof_url if m[0] in ("team_page",) else None)
            sigs.append((m[0], m[1], url, c.affiliation_evidence, seen, None))
        if c.last_commit_at:
            sigs.append(("github_commit", "official_api", c.github, "latest commit to the company's own repos",
                         seen, c.last_commit_at))
        if (c.email and getattr(c, "email_status", None) == "real" and getattr(c, "email_kind", None) == "company"
                and (c.affiliation_source or "") != "live-mailbox"):
            # a proved, deliverable address at the company's own domain: the mailbox is live today
            sigs.append(("live_mailbox", "public_record", None, "proved deliverable company address", seen, None))
        if c.source == "yc-page":
            sigs.append(("yc", "first_party_page", None, c.role, c.created_at or seen, None))
        for st, tos, url, text, obs, act in sigs:
            if (c.id, st, url) in have_ev:
                continue
            w, exp = lifetime(st, obs, act)
            ev.append({"contact_id": c.id, "source_type": st, "source_url": url, "evidence_text": (text or "")[:300] or None,
                       "observed_at": obs, "activity_at": act, "weight": w, "expires_at": exp, "tos_basis": tos,
                       "backfilled": True})
            have_ev.add((c.id, st, url))
            by_type[st] += 1
        cand = []
        login = c.handle if c.source == "github" and c.handle else None
        if not login and c.github:
            mm = _GH_LOGIN.search(c.github.strip())
            login = mm.group(1) if mm else None
        if login:
            cand.append(("github_login", login))
        if c.linkedin and "linkedin.com/in/" in c.linkedin:
            cand.append(("linkedin_url", c.linkedin))
        for addr in (c.email, c.email_unverified):
            if addr:
                cand.append(("email", addr))
        for kt, kv in cand:
            v = _norm_key(kt, kv)
            if not v:
                continue
            owner = keys.get((kt, v))
            if owner is None:
                keys[(kt, v)] = c.id
                ids.append({"contact_id": c.id, "key_type": kt, "key_value": v})
            elif owner != c.id:
                conflicts += 1                           # the same human twice: a merge candidate
    return Backfill(ev, ids, conflicts, dict(by_type))


def backfill(apply: bool = False) -> dict:
    """Write evidence + identity rows for every existing contact from its stored columns, marked backfilled."""
    init_db()
    with get_session() as s:
        contacts = s.exec(select(Contact)).all()
        have_ev = {(a, b, c) for a, b, c in s.exec(select(ContactEvidence.contact_id, ContactEvidence.source_type,
                                                          ContactEvidence.source_url)).all()}
        have_keys = {(a, b): c for a, b, c in s.exec(select(ContactIdentity.key_type, ContactIdentity.key_value,
                                                            ContactIdentity.contact_id)).all()}
        plan = plan_backfill(contacts, have_ev, have_keys)
        if apply:
            for i in range(0, len(plan.evidence), 5000):
                s.execute(insert(ContactEvidence.__table__), plan.evidence[i:i + 5000])
            for i in range(0, len(plan.identities), 5000):
                s.execute(insert(ContactIdentity.__table__), plan.identities[i:i + 5000])
            s.commit()
    out = {"contacts": len(contacts), "evidence": len(plan.evidence), "identities": len(plan.identities),
           "identity_conflicts": plan.conflicts, "by_type": plan.by_type, "applied": apply}
    if apply:
        out["recompute"] = recompute()
    return out


__all__ = ["add", "add_identity", "backfill", "bucket", "confidence", "coverage", "lifetime", "plan_backfill",
           "recompute", "recompute_all", "weight_now", "READY_AT", "COVERAGE_STOP", "EVIDENCE"]
