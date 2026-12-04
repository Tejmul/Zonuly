"""No guessed address enters the database (2026-11-02).

Tejmul: "i dont need guessed mails i only need verified mails okk very very strict guardrial it is
also keep in the system we dont need fake emails or guessed emails from now on no fake emails
entering my database."

The rule has two halves and both matter:

  REFUSED   an address whose provenance says it was CONSTRUCTED — source "pattern", confidence
            "pattern-guessed", a research note saying "email by pattern" — is dropped outright.
            Not on `contact.email`, and not on `email_unverified` either, because a hint nobody
            can prove is a bounce waiting to happen. The refusal is recorded, never silent.
  KEPT      an address genuinely FOUND (a commit, a public profile, a page) still waits in
            `email_unverified`, unproved and unmailable. That is the input Reacher proves from;
            dropping it would end verification rather than tighten it.
"""

from __future__ import annotations

import pytest
from sqlmodel import Session, SQLModel, create_engine, select

from jobhunter.db import Company, Contact, EmailCheck, ExtractionReject, looks_guessed


@pytest.fixture()
def session():
    engine = create_engine("sqlite:///:memory:")
    SQLModel.metadata.create_all(engine)
    with Session(engine) as s:
        s.add(Company(id=1, name="Acme", domain="acme.in"))
        s.commit()
        yield s


def test_a_guessed_address_is_refused_and_not_even_kept_as_a_hint(session):
    session.add(Contact(company_id=1, name="Guessed Person", source="pattern",
                        email="first.last@acme.in"))
    session.commit()
    c = session.exec(select(Contact).where(Contact.name == "Guessed Person")).one()
    assert c.email is None, "a guessed address must never reach contact.email"
    assert c.email_unverified is None, "nor email_unverified — that was the loophole"
    assert c.email_status == "rejected:guessed"

    rej = session.exec(select(ExtractionReject)).all()
    assert [r.value for r in rej] == ["first.last@acme.in"]
    assert "guessed" in rej[0].reason


@pytest.mark.parametrize("field,value", [
    ("source", "pattern"),
    ("confidence", "pattern-guessed"),
    ("research_notes", "email by pattern: {first}@{domain}"),
])
def test_every_guess_marker_is_caught(session, field, value):
    c = Contact(company_id=1, name=f"P {field}", source="site", email="x@acme.in")
    setattr(c, field, value)
    assert looks_guessed(c), f"{field}={value!r} should read as guessed"
    session.add(c)
    session.commit()
    assert session.exec(select(Contact).where(Contact.name == f"P {field}")).one().email is None


def test_an_address_that_was_actually_found_is_still_kept_unproved(session):
    """The verification pipeline needs these. Found is not guessed — and since 2026-12-05 "found"
    has to point somewhere: a commit address carries the committer's GitHub login."""
    session.add(Contact(company_id=1, name="Found Person", source="github", email="dev@acme.in",
                        github="https://github.com/dev1"))
    session.commit()
    c = session.exec(select(Contact).where(Contact.name == "Found Person")).one()
    assert c.email is None, "unproved still never sits on contact.email"
    assert c.email_unverified == "dev@acme.in", "but it is kept for Reacher to prove"
    assert c.email_status == "fake:not-proved"
    assert session.exec(select(ExtractionReject)).all() == []


def test_a_mail_server_check_does_not_launder_a_guessed_address(session):
    """2026-12-05, Tejmul: remove an address when "its stored source says pattern / guess". Before
    today a check-if-email-exists `safe` made a pattern-built address acceptable ("proof beats
    provenance"); now a guess stays a guess however it tested."""
    session.add(EmailCheck(address="real@acme.in", verdict="safe", source="reacher"))
    session.commit()
    session.add(Contact(company_id=1, name="Proved Person", source="pattern",
                        email="real@acme.in", email_status="real"))
    session.commit()
    c = session.exec(select(Contact).where(Contact.name == "Proved Person")).one()
    assert c.email is None and c.email_unverified is None
    assert c.email_status.startswith("rejected:")


def test_an_apify_proved_address_is_labelled_real(session):
    """2026-11-23: Apify's SMTP check writes the proof and the lead saves the address directly,
    without reacher.promote. The flush hook must label it real, or the numbered CSV skips it."""
    session.add(EmailCheck(address="eng@acme.in", verdict="safe", source="apify"))
    session.commit()
    session.add(Contact(company_id=1, name="Apify Person", source="apify", email="eng@acme.in"))
    session.commit()
    c = session.exec(select(Contact).where(Contact.name == "Apify Person")).one()
    assert c.email == "eng@acme.in"
    assert c.email_verified_by == "apify"
    assert c.email_status == "real"


def test_a_bounced_address_keeps_its_bounce_even_when_proved(session):
    session.add(EmailCheck(address="gone@acme.in", verdict="safe", source="apify"))
    session.commit()
    session.add(Contact(company_id=1, name="Bounced Person", source="apify", email="gone@acme.in", email_status="bounced"))
    session.commit()
    c = session.exec(select(Contact).where(Contact.name == "Bounced Person")).one()
    assert c.email_status == "bounced"
