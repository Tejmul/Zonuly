"""REVIEW_MODE manual | auto (review issue 12, 2026-12-05).

manual (the default): nothing is sent until you click Approve on that exact draft; the rules may
only reject. auto: the rules approve. Both refuse a quarantined name, an unproved address, a
non-fresher role and a company whose description is marked missing.
"""

from __future__ import annotations

import pytest
from sqlmodel import Session, SQLModel, create_engine

from jobhunter.db import Company, Contact, Email, EmailCheck, Job
from jobhunter.outreach import review_mode, sender

DESC = "Acme builds payment rails for Indian merchants, from UPI to cards, with one API."


def test_manual_is_the_default(monkeypatch):
    monkeypatch.delenv("ZONULY_REVIEW_MODE", raising=False)
    assert review_mode.mode() == "manual"
    monkeypatch.setenv("ZONULY_REVIEW_MODE", "auto")
    assert review_mode.mode() == "auto"
    monkeypatch.setenv("ZONULY_REVIEW_MODE", "something else")
    assert review_mode.mode() == "manual"           # anything unclear is the safe mode


def test_the_hash_is_the_exact_draft_without_the_opt_out_line():
    from jobhunter.outreach import suppress

    h = review_mode.draft_hash("a@x.in", "Hi", "Body")
    assert h == review_mode.draft_hash("A@X.in ", "Hi", "Body")
    assert h != review_mode.draft_hash("a@x.in", "Hi", "Body, edited")
    if suppress.OPT_OUT_LINE:
        assert h == review_mode.draft_hash("a@x.in", "Hi", suppress.with_opt_out("Body"))


@pytest.fixture()
def world(tmp_path, monkeypatch):
    engine = create_engine(f"sqlite:///{tmp_path / 'r.db'}")
    SQLModel.metadata.create_all(engine)
    for mod in (sender,):
        monkeypatch.setattr(mod, "get_session", lambda: Session(engine))
        monkeypatch.setattr(mod, "init_db", lambda: None)
    monkeypatch.setattr(sender, "SEND_MODE", "dryrun")
    monkeypatch.setattr(sender, "OUTBOX", tmp_path / "outbox")
    monkeypatch.setattr(sender, "_referrer_problem", lambda s, e: None)   # tested elsewhere
    with Session(engine) as s:
        s.add(Company(id=1, name="Acme", domain="acme.in", description=DESC))
        s.add(Company(id=2, name="Blank", domain="blank.in", description=None))       # description marked missing
        s.add(EmailCheck(address="asha.dev@acme.in", verdict="safe", source="apify"))
        s.add(EmailCheck(address="ravi.dev@blank.in", verdict="safe", source="apify"))
        s.add(Job(id=10, company_id=1, company_name="Acme", title="SDE I", url="u1", fingerprint="f1", source="t",
                  description="0-1 years of experience."))
        s.add(Job(id=11, company_id=1, company_name="Acme", title="Infrastructure Engineer", url="u2",
                  fingerprint="f2", source="t", description="2–5 years in DevOps."))
        s.commit()
        kw = dict(affiliation="verified-current", role_class="engineer", email_source="provider",
                  email_proof_url="https://apify.com/run/1", source="linkedin-public")
        s.add(Contact(id=1, company_id=1, name="Asha Rao", email="asha.dev@acme.in",
                      linkedin="https://linkedin.com/in/asha", **kw))
        s.add(Contact(id=2, company_id=2, name="Ravi Kumar", email="ravi.dev@blank.in",
                      linkedin="https://linkedin.com/in/ravi", **kw))
        s.commit()
    return engine


def _draft(engine, *, contact=1, company=1, job=10) -> int:
    with Session(engine) as s:
        to = "asha.dev@acme.in" if contact == 1 else "ravi.dev@blank.in"
        e = Email(contact_id=contact, company_id=company, job_id=job, to_email=to, subject="SDE I at Acme",
                  body="Hi, a short note.", kind="cold", status="draft")
        s.add(e)
        s.commit()
        return e.id


def _get(engine, eid) -> Email:
    with Session(engine) as s:
        return s.get(Email, eid)


def test_your_approve_records_human_and_the_hash(world):
    eid = _draft(world)
    assert sender.approve(eid, by="human").get("approved")
    e = _get(world, eid)
    assert e.approved_by == "human" and e.approved_hash == review_mode.draft_hash(e.to_email, e.subject, e.body)
    assert review_mode.approval_problem(e) is None


def test_manual_refuses_a_rules_approval_and_puts_it_back_in_the_queue(world, monkeypatch):
    monkeypatch.delenv("ZONULY_REVIEW_MODE", raising=False)
    eid = _draft(world)
    sender.approve(eid)                                    # the rules' call: no `by`
    with Session(world) as s:
        e = s.get(Email, eid)
        e.approved_by = "auto-review (rules)"
        s.add(e)
        s.commit()
    r = sender.send_email(eid, ignore_window=True)
    assert "manual" in r["error"]
    assert _get(world, eid).status == "draft"


def test_manual_refuses_a_draft_edited_after_approval(world, monkeypatch):
    monkeypatch.delenv("ZONULY_REVIEW_MODE", raising=False)
    eid = _draft(world)
    sender.approve(eid, by="human")
    with Session(world) as s:
        e = s.get(Email, eid)
        e.body = "Hi, a different note."
        s.add(e)
        s.commit()
    assert "changed after you approved" in sender.send_email(eid, ignore_window=True)["error"]


def test_auto_lets_the_rules_approval_through_the_mode_gate(world, monkeypatch):
    monkeypatch.setenv("ZONULY_REVIEW_MODE", "auto")
    eid = _draft(world)
    sender.approve(eid)
    assert review_mode.approval_problem(_get(world, eid)) is None


@pytest.mark.parametrize("mode", ["manual", "auto"])
def test_both_modes_refuse_a_non_fresher_role(world, monkeypatch, mode):
    monkeypatch.setenv("ZONULY_REVIEW_MODE", mode)
    eid = _draft(world, job=11)                            # "2–5 years": not fresher
    sender.approve(eid, by="human")
    r = sender.send_email(eid, ignore_window=True)
    assert "not a fresher role" in r["error"] and _get(world, eid).status == "failed"


@pytest.mark.parametrize("mode", ["manual", "auto"])
def test_both_modes_refuse_a_missing_description(world, monkeypatch, mode):
    monkeypatch.setenv("ZONULY_REVIEW_MODE", mode)
    eid = _draft(world, contact=2, company=2, job=None)
    sender.approve(eid, by="human")
    assert "description is marked missing" in sender.send_email(eid, ignore_window=True)["error"]


@pytest.mark.parametrize("mode", ["manual", "auto"])
def test_both_modes_refuse_a_quarantined_name(world, monkeypatch, mode):
    monkeypatch.setenv("ZONULY_REVIEW_MODE", mode)
    eid = _draft(world)
    sender.approve(eid, by="human")
    with Session(world) as s:
        c = s.get(Contact, 1)
        c.quarantined, c.quarantine_reason = True, "name: a page heading"
        s.add(c)
        s.commit()
    with Session(world) as s:
        assert "quarantined" in review_mode.lead_problem(s, s.get(Email, eid))


def test_manual_mode_rules_never_approve(world, monkeypatch):
    from jobhunter.outreach import patterns

    monkeypatch.delenv("ZONULY_REVIEW_MODE", raising=False)
    monkeypatch.setattr(patterns, "get_session", lambda: Session(world))
    eid = _draft(world)
    out = patterns.finish(eid, {"auto": True, "note": "Written from pattern 1", "pattern_id": 1})
    assert out["auto_approved"] is False and "manual" in out["note"]
    assert _get(world, eid).status == "draft"
