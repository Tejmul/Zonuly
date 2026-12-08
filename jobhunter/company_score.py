"""The pay-first company score (2026-12-06, master brief P7; formula from the December upgrade brief WP5).

    company_score = 100 × (0.60·P' + 0.25·C' + 0.15·R') × G × F

P  pay        clamp((pay_usd − floor) / (upside − floor), 0, 1), +0.1 (cap 1) if upside. pay_usd = the best
              India-eligible posted midpoint, else any posted midpoint × 0.6, else an inferred figure.
              k_P: posted-India 1.0, posted-other 0.7, inferred 0.3, none 0.
C  conversion 0.35·min(fresher_roles_open/3, 1) + 0.25·intern_program + 0.20·min(hiring_velocity/0.15, 1)
              + 0.10·exp(−raise_recency_days/173) + 0.10·(any conversion tag); k_C = share of inputs seen.
R  remote     the best remote_policy weight across open fresher roles; k_R 1.0 with text evidence, else 0.4.
Missing data is pulled toward the prior: s' = k·s + (1 − k)·prior (prior 0.30).
G  gate       0 if no open fresher engineering role (not software); 0.3 if every open role is region_locked.
F  freshness  1 + 0.15·exp(−raise_recency_days/60), cap 1.15.

No sponsorship term. A role's apply_score is the same parts for that one role (P from its own pay, R
from its own policy, C and F from its company). Weights, priors and factors are config `scoring:`.

Layering: db, fresher, pay, remote_policy, normalize; called by the tick's recompute and the CSV / Today's 10.
"""

from __future__ import annotations

import json
import logging
import math
import re
from dataclasses import dataclass, field
from datetime import datetime, timedelta

from sqlmodel import col, select

from jobhunter import CONFIG, fresher
from jobhunter import pay as paymod
from jobhunter import remote_policy as rp
from jobhunter import visa_route

log = logging.getLogger(__name__)

_S = CONFIG.get("scoring") or {}
W_P, W_C, W_R = float(_S.get("w_pay", 0.60)), float(_S.get("w_conversion", 0.25)), float(_S.get("w_remote", 0.15))
PRIOR = float(_S.get("prior", 0.30))
OTHER_MID_FACTOR = float(_S.get("other_mid_factor", 0.6))
VERSION = str(_S.get("version", "2026-12-06.1"))
_TAGS = re.compile(r"\b(contract[- ]to[- ]hire|c2h|paid (?:trial|work trial)|work trial|trial (?:period|project)|"
                   r"intern(?:ship)?[- ]to[- ](?:full[- ]time|fte|ft)|pre[- ]placement offer|\bppo\b|"
                   r"conversion (?:to|into) (?:a )?full[- ]time|performance[- ]based conversion)\b", re.I)


# 2026-12-06 (P7, first live run): job reposters, staffing firms and recruiters filed as companies took the top
# places — pay-first ranking rewards whoever reposts the best-paid roles. Gated to 0 (G), never hidden.
_NOT_EMPLOYER = re.compile(r"\b(?:jobs?|careers?|hiring|recruit(?:ment|ers?|ing)?|staffing|placements?|manpower|"
                           r"talent (?:it )?solutions|talent acquisition|hr (?:solutions|services)|job ?board|"
                           r"internship ?hub)\b|remote ?jobs|jobs ?one\b|internshiphub", re.I)
_VENDOR_HOSTS = {"careers-page", "greenhouse", "lever", "ashbyhq", "workable", "breezy", "recruitee", "bamboohr",
                 "smartrecruiters", "teamtailor", "personio", "pinpointhq", "rippling", "jobvite", "icims",
                 "myworkdayjobs", "workday", "welcomekit", "notion", "wellfound", "ycombinator"}
NOT_EMPLOYERS = {str(n).strip().lower() for n in (_S.get("not_employers") or [])}


def not_employer(company) -> str | None:
    """Why this 'company' is not an employer (a reposter, a staffing firm, a recruiter's own name), or None."""
    name = (getattr(company, "name", None) or "").strip()
    if name.lower() in NOT_EMPLOYERS:
        return f"listed in scoring.not_employers: {name}"
    # the domain's own label only (remotejobsone in remotejobsone.com) — never a careers./jobs. subdomain or a
    # /careers path, which every employer has
    host = re.sub(r"^https?://", "", (getattr(company, "website", None) or "").strip().lower()).split("/")[0]
    labels = [x for x in host.split(".") if x]
    label = labels[-2] if len(labels) >= 2 else ""
    if label in _VENDOR_HOSTS:                  # a hosted careers page says nothing about the company
        label = ""
    m = _NOT_EMPLOYER.search(name) or (_NOT_EMPLOYER.search(label) if label else None)
    return f"reads as a job board / staffing firm: “{m.group(0)}”" if m else None


@dataclass
class Parts:
    P: float = 0.0
    kP: float = 0.0
    C: float = 0.0
    kC: float = 0.0
    R: float = rp.WEIGHT[rp.UNKNOWN]
    kR: float = 0.4
    G: float = 1.0
    F: float = 1.0
    why: dict = field(default_factory=dict)

    def score(self) -> float:
        p = self.kP * self.P + (1 - self.kP) * PRIOR
        c = self.kC * self.C + (1 - self.kC) * PRIOR
        r = self.kR * self.R + (1 - self.kR) * PRIOR
        return round(100 * (W_P * p + W_C * c + W_R * r) * self.G * self.F, 1)


def _p_from_usd(pay_usd: float | None, is_upside: bool) -> float:
    if not pay_usd:
        return 0.0
    span = max(1.0, paymod.UPSIDE_USD - paymod.FLOOR_USD)
    p = min(1.0, max(0.0, (pay_usd - paymod.FLOOR_USD) / span))
    return min(1.0, p + 0.1) if is_upside else p


def _raise_days(company, now: datetime) -> int | None:
    raw = (getattr(company, "funding_announced", None) or "")[:10]
    for fmt, n in (("%Y-%m-%d", 10), ("%Y-%m", 7), ("%Y", 4)):
        try:
            return max(0, (now - datetime.strptime(raw[:n], fmt)).days)
        except ValueError:
            continue
    return None


def conversion(company, roles: list, now: datetime) -> tuple[float, float, dict]:
    """(C, k_C, inputs) — every input that was observed counts toward k_C."""
    seen, why = 0, {}
    fresher_open = sum(1 for j in roles if fresher.eligible(j))
    why["fresher_roles_open"] = fresher_open
    c = 0.35 * min(fresher_open / 3, 1.0)
    seen += 1
    year_ago = now - timedelta(days=365)
    intern = any(getattr(j, "is_internship", False) and (getattr(j, "first_seen_at", None) or now) >= year_ago
                 for j in roles) or bool(getattr(company, "stipend_inr_month", None))
    why["intern_program"] = intern
    c += 0.25 * intern
    seen += 1
    month_ago = now - timedelta(days=30)
    new_eng = sum(1 for j in roles if fresher.engineering_title(j.title) and (getattr(j, "first_seen_at", None) or now)
                  >= month_ago and not getattr(j, "first_seen_backfilled", False))
    team = getattr(company, "team_size", None)
    velocity = new_eng / max(team or 10, 10)
    why["hiring_velocity"] = round(velocity, 3)
    c += 0.20 * min(velocity / 0.15, 1.0)
    seen += 1 if team else 0.5
    days = _raise_days(company, now)
    why["raise_recency_days"] = days
    if days is not None:
        c += 0.10 * math.exp(-days / 173)
        seen += 1
    text = " ".join(f"{j.title} {(getattr(j, 'description', None) or '')[:3000]}" for j in roles[:30])
    tag = _TAGS.search(text) or (re.search(r"ppo|conversion", getattr(company, "ppo_evidence", None) or "", re.I))
    why["conversion_tag"] = tag.group(0) if tag else None
    c += 0.10 * bool(tag)
    seen += 1 if tag or roles else 0
    return min(1.0, c), min(1.0, seen / 5), why


def _takes(pol) -> bool:
    """A role he can take: India-eligible, or abroad with a visa route — its stated pay counts in full."""
    return pol.eligible or pol.label == visa_route.LABEL


def score_company(company, roles: list, now: datetime | None = None) -> Parts:
    """The parts for one company from its OPEN roles (closed ones are left out by the caller)."""
    now = now or datetime.utcnow()
    parts = Parts()
    fresher_roles = [j for j in roles if fresher.eligible(j) and not getattr(j, "title_issue", None)]
    policies = [(j, visa_route.policy(j)) for j in (fresher_roles or roles)]   # a visa route lifts region_locked
    # P: pay
    best = None
    for j, pol in policies:
        p = paymod.job_pay(j, company)
        if not p.known:
            continue
        if p.source == "posted" and _takes(pol):
            cand = (1.0, p.mid_usd, paymod.upside(p, True), j)
        elif p.source == "posted":
            cand = (0.7, p.mid_usd * OTHER_MID_FACTOR, False, j)
        else:
            cand = (0.3, p.mid_usd, False, j)
        if best is None or (cand[0], cand[1]) > (best[0], best[1]):
            best = cand
    if best is None and any(paymod.job_pay(j, company).source == "inferred" for j in (fresher_roles or roles)):
        best = (0.3, paymod.lpa_to_usd(company.ppo_lpa), False, None)
    if best:
        parts.kP, parts.P = best[0], _p_from_usd(best[1], best[2])
        parts.why["pay"] = {"usd": best[1], "k": best[0], "upside": best[2],
                            "job_id": getattr(best[3], "id", None)}
    else:
        parts.why["pay"] = "unknown"
    # C: conversion
    parts.C, parts.kC, parts.why["conversion"] = conversion(company, roles, now)
    # R: remote-India
    if policies:
        top = rp.company_policy([p for _, p in policies])
        parts.R = top.weight
        parts.kR = 1.0 if top.label != rp.UNKNOWN else 0.4
        parts.why["remote"] = {"label": top.label, "why": top.why[:160]}
    # G: gates
    ne = not_employer(company)
    if ne:
        parts.G = 0.0
        parts.why["gate"] = f"not an employer — {ne}"
    elif not fresher_roles:
        parts.G = 0.0
        parts.why["gate"] = "no open fresher engineering role"
    elif all(p.label == rp.REGION_LOCKED for _, p in policies):
        parts.G = 0.3
        parts.why["gate"] = "every open fresher role is region-locked"
    # F: freshness of the last raise
    days = parts.why["conversion"].get("raise_recency_days")
    if days is not None:
        parts.F = min(1.15, 1 + 0.15 * math.exp(-days / 60))
    return parts


def apply_score(job, company, company_parts: Parts) -> float:
    """One role's score: its own pay and policy, its company's conversion and freshness. A region-locked role with
    a visa route (2026-12-09) weighs visa_route.WEIGHT and is not gated."""
    pol = visa_route.policy(job)
    p = paymod.job_pay(job, company)
    parts = Parts(C=company_parts.C, kC=company_parts.kC, F=company_parts.F)
    if p.known:
        ok = _takes(pol)
        parts.kP = 1.0 if (p.source == "posted" and ok) else 0.7 if p.source == "posted" else 0.3
        parts.P = _p_from_usd(p.mid_usd if ok else (p.mid_usd or 0) * OTHER_MID_FACTOR, paymod.upside(p, ok))
    parts.R, parts.kR = pol.weight, (1.0 if pol.label != rp.UNKNOWN else 0.4)
    if company_parts.G == 0 and str(company_parts.why.get("gate", "")).startswith("not an employer"):
        parts.G = 0.0
    elif not fresher.eligible(job) or getattr(job, "title_issue", None):
        parts.G = 0.0
    elif pol.label == rp.REGION_LOCKED:
        parts.G = 0.3
    return parts.score()


def refresh(session=None, *, company_ids: list[int] | None = None) -> dict:
    """Recompute and store company_score / score_breakdown and every open role's apply_score, pay and
    remote policy. Idempotent; commits every 200 companies."""
    from jobhunter.db import Company, Job, get_session, init_db, utcnow

    init_db()
    own = session is None
    session = session or get_session()
    now = utcnow()
    out = {"companies": 0, "roles": 0, "scored_above_0": 0}
    try:
        stmt = select(Job.company_id).where(col(Job.closed_at).is_(None), col(Job.company_id).is_not(None)).distinct()
        ids = list(session.exec(stmt).all()) if company_ids is None else company_ids
        for i, cid in enumerate(ids, 1):
            c = session.get(Company, cid)
            if c is None:
                continue
            roles = list(session.exec(select(Job).where(Job.company_id == cid, col(Job.closed_at).is_(None))).all())
            parts = score_company(c, roles, now)
            c.company_score = parts.score()
            c.score_breakdown = json.dumps({"P": round(parts.P, 3), "kP": parts.kP, "C": round(parts.C, 3),
                                            "kC": round(parts.kC, 2), "R": parts.R, "kR": parts.kR, "G": parts.G,
                                            "F": round(parts.F, 3), "why": parts.why, "version": VERSION},
                                           default=str)[:4000]
            c.score_version = VERSION
            session.add(c)
            out["companies"] += 1
            out["scored_above_0"] += c.company_score > 0
            for j in roles:
                pol = rp.classify(j.location, j.description)
                p = paymod.job_pay(j, c)
                j.remote_policy, j.remote_policy_score, j.remote_policy_why = pol.label, pol.weight, pol.why[:300]
                j.pay_min_usd, j.pay_max_usd, j.pay_source = p.min_usd, p.max_usd, p.source
                j.pay_upside = paymod.upside(p, pol.eligible)
                j.apply_score = apply_score(j, c, parts)
                session.add(j)
                out["roles"] += 1
            if i % 200 == 0:
                session.commit()
        session.commit()
    finally:
        if own:
            session.close()
    log.info("company_score: %s", out)
    return out


__all__ = ["NOT_EMPLOYERS", "Parts", "VERSION", "apply_score", "conversion", "not_employer", "refresh",
           "score_company"]
