"""Who approves a draft: you (manual) or the rules (auto). Review issue 12, 2026-12-05.

`outreach.review_mode` in config.yaml (or ZONULY_REVIEW_MODE), "manual" by default.

  manual  Nothing is sent until you click Approve on that exact draft. Your click stores
          approved_by="human" and a hash of the recipient, subject and body; the sender refuses a
          draft approved any other way, or one changed after you approved it. The rules
          (autoreview, patterns) may still REJECT a draft that can never go; they never approve.
  auto    The rules approve (outreach/autoreview.py, on Tejmul's instruction of 2026-10-26).

In BOTH modes the sender refuses a lead whose name is quarantined (a page heading), an address
that is not the contact's proved one (sender.found_problem), a role that is not a fresher role,
and a company whose description is marked missing. Those are `lead_problem`; this module never
loosens a check, it only adds them.
"""

from __future__ import annotations

import hashlib
import os

from jobhunter import CONFIG

MANUAL, AUTO = "manual", "auto"
HUMAN = "human"


def mode() -> str:
    """The review mode now: manual unless config or the environment say auto."""
    v = (os.environ.get("ZONULY_REVIEW_MODE") or (CONFIG.get("outreach") or {}).get("review_mode") or MANUAL)
    return AUTO if str(v).strip().lower() == AUTO else MANUAL


def is_manual() -> bool:
    return mode() == MANUAL


def _opt_out_free(body: str) -> str:
    from jobhunter.outreach import suppress

    line = getattr(suppress, "OPT_OUT_LINE", "") or ""
    return (body or "").replace(line, "").strip() if line else (body or "").strip()


def draft_hash(to_email: str | None, subject: str | None, body: str | None) -> str:
    """The exact draft you approved: recipient, subject and body (the opt-out line, which the
    sender may add, is left out)."""
    raw = "\n".join([(to_email or "").strip().lower(), (subject or "").strip(), _opt_out_free(body or "")])
    return hashlib.sha256(raw.encode()).hexdigest()


def approval_problem(email) -> str | None:
    """Manual mode: why this approved draft may not go — not approved by you, or changed since."""
    if not is_manual():
        return None
    if email.approved_by != HUMAN:
        return "review mode is manual: waiting for your Approve on this draft"
    if email.approved_hash != draft_hash(email.to_email, email.subject, email.body):
        return "review mode is manual: the draft changed after you approved it — approve it again"
    return None


def lead_problem(session, email) -> str | None:
    """Refused in both modes: a quarantined name, an unproved address, a non-fresher role, a
    company description marked missing."""
    from jobhunter import fresher
    from jobhunter.db import Company, Contact, Job
    from jobhunter.outreach.sender import found_problem
    from sqlmodel import col, select

    contact = session.get(Contact, email.contact_id) if email.contact_id else None
    if contact is not None and contact.quarantined:
        return f"the lead's name is quarantined ({contact.quarantine_reason or 'not a person'})"
    why = found_problem(session, email)
    if why:
        return why
    if email.kind != "cold":
        return None
    company = session.get(Company, email.company_id) if email.company_id else None
    if company is None or not (company.description or "").strip():
        return "the company's description is marked missing"
    if email.job_id:
        job = session.get(Job, email.job_id)
        if job is None or job.fresher != fresher.FRESHER:
            return (f"the role is not a fresher role ({job.title}: {job.fresher_why or job.fresher or 'level not stated'})"
                    if job is not None else "the role this draft asks about no longer exists")
    else:
        jobs = session.exec(select(Job.title, Job.fresher).where(Job.company_id == email.company_id,
                                                                 col(Job.fresher) == fresher.FRESHER)).all()
        if not any(fresher.eligible(j) for j in jobs):
            return "the company has no fresher engineering role open"
    return None


def describe() -> dict:
    """For /api/health and the pages that say who approves."""
    m = mode()
    return {"mode": m,
            "label": "You approve every email" if m == MANUAL else "Rules approve (auto-review)",
            "detail": ("Nothing is sent until you click Approve on that exact draft; the rules may only reject."
                       if m == MANUAL else
                       "Cold drafts are approved or rejected by rules (outreach/autoreview.py), every verdict in "
                       "logs/autoreview.log.")}
