"""Sending inboxes (2026-10-30): per-inbox ramp, verified-only domain inboxes, address checks,
a follow-up from the inbox its first mail left from."""

from __future__ import annotations

from dataclasses import replace
from datetime import datetime, timedelta

import pytest
from sqlmodel import Session, SQLModel, create_engine

from jobhunter.db import Company, Contact, Email, EmailCheck, Job, utcnow
from jobhunter.outreach import inboxes, ledger, sender, verify_address, warmup


@pytest.fixture(autouse=True)
def _auto_review_mode(monkeypatch):
    """These tests are about the rules approving and the sender sending: review mode auto
    (2026-12-05, issue 12 — manual is the default and is tested in test_review_mode.py)."""
    monkeypatch.setenv("ZONULY_REVIEW_MODE", "auto")


ZOHO = inboxes.Inbox(key="zoho-test", address="tejmul@tejmul.in", name="Tejmul Movin", smtp_host="smtp.zoho.in",
                     imap_host="imap.zoho.in", password_env="ZOHO_PASS_TEST", cap=30,
                     warmup={"first": 5, "step": 5, "every": 2})


@pytest.fixture()
def db(tmp_path, monkeypatch):
    path = tmp_path / "inboxes.db"
    engine = create_engine(f"sqlite:///{path}")
    SQLModel.metadata.create_all(engine)
    monkeypatch.setattr(sender, "get_session", lambda: Session(engine))
    monkeypatch.setattr(sender, "init_db", lambda: None)
    monkeypatch.setattr(ledger, "DB_PATH", path)
    monkeypatch.setattr(ledger, "effective_cap", lambda day: 100)
    monkeypatch.setattr(sender, "OUTBOX", tmp_path / "outbox")
    monkeypatch.setattr(sender, "SEND_MODE", "dryrun")
    gmail_box = replace(inboxes._gmail(), verified_only=False)
    monkeypatch.setattr(inboxes, "all_inboxes", lambda: [gmail_box, ZOHO])
    monkeypatch.setattr(inboxes, "sending", lambda live: [gmail_box, ZOHO])
    monkeypatch.setattr(sender, "in_send_window", lambda now=None: True)
    monkeypatch.setattr(inboxes, "due", lambda session, inbox, now=None: 5)
    return engine


def _people(engine, specs, *, proved: bool = True):
    """specs: [(company, person, confidence)] -> [(company_id, contact_id)]

    `proved=False` leaves the address unproved, for the tests that are ABOUT an unproved
    address — one whose domain has no mail server, say. A proved address cannot also lack a
    mail server, so those two facts must not be asserted of the same contact."""
    out = []
    with Session(engine) as s:
        for comp, person, conf in specs:
            c = Company(name=comp, domain=f"{comp.lower()}.com", description="Builds payment software for merchants, with one API for every rail.")
            s.add(c)
            s.commit()
            s.refresh(c)
            s.add(Job(company_id=c.id, company_name=c.name, title="SDE I", url=f"u-{c.id}", fingerprint=f"fp-{c.id}", source="t", description="0-1 years of experience."))  # a fresher engineering role (issue 12)
            s.commit()
            addr = f"{person.split()[0].lower()}@{comp.lower()}.com"
            # db._only_verified_addresses keeps an address on contact.email only when a `safe`
            # email_check row already proves it (2026-10-30). Without this the fixture's person
            # has no mailable address at all and every assertion below is testing nothing.
            if proved:
                s.add(EmailCheck(address=addr, verdict="safe", source="reacher"))
                s.commit()          # the proof must already be flushed: the before_flush hook looks
                                # it up with no_autoflush, so an uncommitted row is invisible to it
            # the CONTACT is always a found, verified address: db.looks_guessed refuses to store
            # one whose provenance says "pattern-guessed" (2026-11-02), and these tests are about
            # how an inbox paces sending by the EMAIL's address_confidence, which `_email` sets.
            p = Contact(email_source="github", email_proof_url="https://github.com/test-fixture", email_verified_by="delivered", company_id=c.id, name=person, email=addr,
                        source="github", confidence="verified", affiliation="verified-current",
                        affiliation_source="org-member", email_kind="company")
            s.add(p)
            s.commit()
            s.refresh(p)
            out.append((c.id, p.id))
    return out


def _email(engine, cid, pid, conf, **kw) -> int:
    with Session(engine) as s:
        p = s.get(Contact, pid)
        # an unproved address lives in email_unverified, so read both: that is exactly the
        # draft the address check is meant to stop before it leaves
        e = Email(contact_id=pid, company_id=cid, to_email=p.email or p.email_unverified,
                  subject="Referral", body="Hi,\n\nAn ask.\n\nTejmul",
                  status="approved", address_confidence=conf, approved_at=utcnow() - timedelta(minutes=5), **kw)
        s.add(e)
        s.commit()
        s.refresh(e)
        return e.id


def test_a_new_inbox_ramps_from_its_first_send_and_never_passes_its_cap(db):
    with Session(db) as s:
        assert inboxes.quota(s, ZOHO, "2026-11-02") == 5             # no sends yet: the first step
        (cid, pid), = _people(db, [("Acme", "Priya Sharma", "verified")])
        eid = _email(db, cid, pid, "verified")
        e = s.get(Email, eid)
        e.sender_inbox, e.sent_at, e.status = ZOHO.key, datetime(2026, 11, 2, 6), "sent"   # Monday
        s.add(e)
        s.commit()
        assert inboxes.quota(s, ZOHO, "2026-11-03") == 5
        assert inboxes.quota(s, ZOHO, "2026-11-04") == 10
        assert inboxes.quota(s, ZOHO, "2026-11-06") == 15            # Fri: 4 sending days in
        assert inboxes.quota(s, ZOHO, "2027-01-04") == 30            # weeks later: its cap, never more


def test_verified_goes_from_the_domain_inbox_and_a_guess_only_from_the_gmail(db, monkeypatch):
    monkeypatch.setattr(verify_address, "state", lambda contact, addr, conf: "verified" if conf == "verified" else "guessed")
    (c1, p1), (c2, p2) = _people(db, [("Acme", "Priya Sharma", "verified"), ("Beta", "Kiran Das", "scraped")])
    good = _email(db, c1, p1, "verified")
    guess = _email(db, c2, p2, "scraped")
    out = sender.send_due(datetime(2026, 11, 2, 12), stagger=False)
    assert out["sent"] == 2
    with Session(db) as s:
        assert s.get(Email, good).sender_inbox == ZOHO.key
        assert s.get(Email, guess).sender_inbox == inboxes.GMAIL
    assert "X-ZoNuLy-Inbox: zoho-test" in (sender.OUTBOX / f"{good:05d}.eml").read_text()
    assert "From: Tejmul Movin <tejmul@tejmul.in>" in (sender.OUTBOX / f"{good:05d}.eml").read_text()


def test_a_checked_good_guess_may_go_from_the_domain_inbox(db, monkeypatch):
    monkeypatch.setattr(verify_address, "has_mail_server", lambda d: True)
    monkeypatch.setattr(verify_address, "configured", lambda: True)
    monkeypatch.setattr(verify_address, "millionverifier", lambda a: "ok")
    (cid, pid), = _people(db, [("Acme", "Priya Sharma", "scraped")])
    eid = _email(db, cid, pid, "scraped")
    out = sender.send_due(datetime(2026, 11, 2, 12), stagger=False)
    assert out["sent"] == 1
    with Session(db) as s:
        assert s.get(Email, eid).sender_inbox == ZOHO.key
        # the fixture's address is proved (a safe email_check row), so it is labelled real on save
        # (2026-11-23) and the paid check is not needed: real counts as ok
        assert s.get(Contact, pid).email_status == "real"


def test_an_address_with_no_mail_server_is_never_sent(db, monkeypatch):
    monkeypatch.setattr(verify_address, "has_mail_server", lambda d: False)
    # unproved on purpose: this is the case the check exists for
    (cid, pid), = _people(db, [("Acme", "Priya Sharma", "pattern-guessed")], proved=False)
    eid = _email(db, cid, pid, "pattern-guessed")
    r = sender.send_email(eid, ignore_window=True)
    # refused — by the address check, or by the earlier "not proved real" guard that now runs
    # first. What matters is that nothing left; the exact wording is the sender's business.
    assert "not sent" in r["error"], r
    with Session(db) as s:
        assert s.get(Email, eid).status == "failed"
        assert s.get(Email, eid).sent_at is None


def test_a_follow_up_leaves_from_the_inbox_its_first_mail_left_from(db):
    (cid, pid), = _people(db, [("Acme", "Priya Sharma", "verified")])
    first = _email(db, cid, pid, "verified")
    with Session(db) as s:
        e = s.get(Email, first)
        e.status, e.sent_at, e.sender_inbox = "sent", utcnow() - timedelta(days=6), ZOHO.key
        e.gmail_message_id = e.gmail_thread_id = "<abc@tejmul.in>"
        s.add(e)
        s.commit()
    fu = _email(db, cid, pid, "verified", kind="followup", parent_email_id=first)
    r = sender.send_email(fu, ignore_window=True, inbox=inboxes.GMAIL)   # asked for the Gmail: the thread wins
    assert r.get("sent") and r["inbox"] == ZOHO.key


def test_each_inbox_has_its_own_send_times():
    a = warmup.slots("2026-11-02", 5, window=(10, 19))
    b = warmup.slots("2026-11-02", 5, window=(10, 19), seed="zoho-test")
    assert a == warmup.slots("2026-11-02", 5, window=(10, 19), seed="gmail") and a != b


def test_one_bounce_rests_that_inbox_and_the_others_go_on(db, monkeypatch):
    (c1, p1), (c2, p2), (c3, p3) = _people(db, [("Acme", "Priya Sharma", "verified"), ("Beta", "Kiran Das", "verified"),
                                               ("Gamma", "Meena Iyer", "verified")])
    dead = _email(db, c1, p1, "verified")
    with Session(db) as s:
        e = s.get(Email, dead)
        e.status, e.sender_inbox, e.sent_at = "failed", ZOHO.key, utcnow() - timedelta(hours=3)
        e.error = "bounced: 550 5.1.1 address not found"
        s.add(e)
        s.commit()
        assert "rests" in inboxes.brake(s, ZOHO)
        assert inboxes.brake(s, inboxes._gmail()) is None
    _email(db, c2, p2, "verified")
    _email(db, c3, p3, "verified")
    out = sender.send_due(datetime.now(), stagger=False)      # the bounce is 3 h old by the real clock
    assert out["sent"] == 1 and "rests" in out["inboxes"][ZOHO.key], out
    assert all(r.get("inbox") == inboxes.GMAIL for r in out["results"] if r.get("sent"))


def test_a_network_drop_does_not_rest_an_inbox(db):
    (cid, pid), = _people(db, [("Acme", "Priya Sharma", "verified")])
    eid = _email(db, cid, pid, "verified")
    with Session(db) as s:
        e = s.get(Email, eid)
        e.status, e.sender_inbox, e.error = "failed", ZOHO.key, "OSError: [Errno 60] Operation timed out"
        s.add(e)
        s.commit()
        assert inboxes.brake(s, ZOHO) is None


def test_a_lifted_rest_ignores_old_failures_but_a_new_one_rests_it_again(db):
    (c1, p1), (c2, p2) = _people(db, [("Acme", "Priya Sharma", "verified"), ("Beta", "Kiran Das", "verified")])
    old = _email(db, c1, p1, "verified")
    with Session(db) as s:
        e = s.get(Email, old)
        e.status, e.sender_inbox, e.sent_at, e.error = "failed", ZOHO.key, utcnow() - timedelta(hours=5), "bounced: 5.1.1"
        s.add(e)
        s.commit()
        assert inboxes.brake(s, ZOHO)
        inboxes.lift(s, ZOHO.key)
        s.commit()
        assert inboxes.brake(s, ZOHO) is None
    new = _email(db, c2, p2, "verified")
    with Session(db) as s:
        e = s.get(Email, new)
        e.status, e.sender_inbox, e.sent_at, e.error = "failed", ZOHO.key, utcnow() + timedelta(seconds=5), "bounced: 5.1.1"
        s.add(e)
        s.commit()
        assert inboxes.brake(s, ZOHO)


def test_an_inbox_behind_its_slots_never_catches_up_faster_than_the_gap(db, monkeypatch):
    """2026-10-30: 12 catch-up mails in an hour from the Gmail, then a block."""
    (c1, p1), (c2, p2) = _people(db, [("Acme", "Priya Sharma", "verified"), ("Beta", "Kiran Das", "verified")])
    first = _email(db, c1, p1, "verified")
    with Session(db) as s:
        e = s.get(Email, first)
        e.status, e.sender_inbox, e.sent_at = "sent", inboxes.GMAIL, utcnow() - timedelta(minutes=5)
        s.add(e)
        s.commit()
    _email(db, c2, p2, "verified")
    monkeypatch.setattr(inboxes, "sending", lambda live: [inboxes._gmail()])
    monkeypatch.setattr(inboxes, "due", lambda session, inbox, now=None: 20)    # far behind its slots
    out = sender.send_due(datetime.now(), stagger=False)
    assert out["sent"] == 0 and "waiting" in out["inboxes"][inboxes.GMAIL]
