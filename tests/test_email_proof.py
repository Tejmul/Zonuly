"""Every stored address carries proof of where it was found, or it is not stored (2026-12-05).

Tejmul: "permanently remove every guessed email address … and make sure guessed emails can never be
added again". The rule (jobhunter/email_proof.py) is enforced three times over:

    the write hook   db._no_unproved_source — every ORM writer, every channel
    the triggers     contact_address_proof_insert / _update — raw SQL, any other tool
    the sender       outreach.sender.found_problem — the last net before a mail leaves
"""

from __future__ import annotations

import sqlite3

import pytest
from sqlalchemy.exc import IntegrityError
from sqlmodel import Session, SQLModel, create_engine, select, text

from jobhunter import email_proof
from jobhunter.db import Company, Contact, Email, EmailCheck, EmailRemoved, ExtractionReject


@pytest.fixture()
def session():
    engine = create_engine("sqlite:///:memory:")
    SQLModel.metadata.create_all(engine)       # the triggers come with the contact table
    with Session(engine) as s:
        s.add(Company(id=1, name="Acme", domain="acme.in"))
        s.commit()
        yield s


def _one(s, name):
    return s.exec(select(Contact).where(Contact.name == name)).one()


# ------------------------------------------------------------------ the rule itself

@pytest.mark.parametrize("addr,why", [
    ("firstname@acme.in", "placeholder local part"),
    ("first.last@acme.in", "placeholder local part"),
    ("john.doe@acme.in", "placeholder local part"),
    ("xxxx@acme.in", "placeholder local part"),
    ("f9d1bc0f385a408ca7371e6825e5596d@acme.in", "generated local part"),
    ("ben@bens-macbook-pro.local", "placeholder domain"),
    ("u003emike.johnston@redspace.com", "markup in the address"),
    ("travis@example.org", "placeholder domain"),
])
def test_placeholders_and_machine_made_addresses_read_as_fake(addr, why):
    assert email_proof.looks_fake(addr) == why


@pytest.mark.parametrize("addr", [
    "648178158@qq.com",            # a QQ account number
    "s8901489@gmail.com",          # a student id
    "jeff7190@gmail.com",
    "email@markus-beuckelmann.de", # a person's own domain
    "o'brien@acme.in",
    "jan.peer@sentry.io",          # Sentry is a real company
    "kiran.das@acme.in",
])
def test_real_mailboxes_do_not_read_as_fake(addr):
    assert email_proof.looks_fake(addr) is None


def test_a_published_page_is_proof_but_a_data_broker_page_is_not():
    ok = email_proof.derive("asha@acme.in", source="web", notes="address published at https://acme.in/team")
    assert ok == email_proof.Proof("page", "https://acme.in/team", "address published at https://acme.in/team")
    for broker in ("https://www.signalhire.com/overview/acme/employees", "https://rocketreach.co/acme",
                   "https://contactout.com/Asha-Rao-1", "https://www.leadiq.com/c/acme"):
        got = email_proof.derive("asha@acme.in", source="web", notes=f"address published at {broker}")
        assert isinstance(got, str) and got.startswith("data-broker page"), broker


def test_each_allowed_source_and_its_url():
    gh = email_proof.derive("dev@acme.in", source="github", github="https://github.com/dev1")
    assert (gh.source, gh.url) == ("github", "https://github.com/dev1")
    ap = email_proof.derive("asha@acme.in", source="linkedin-public", linkedin="https://www.linkedin.com/in/asha",
                            check_source="apify", check_verdict="safe", check_detail="deliverable, not catch-all")
    assert (ap.source, ap.url) == ("provider", "https://www.linkedin.com/in/asha")
    rp = email_proof.derive("asha@acme.in", source="github", replied_email_id=7, replied_thread="18c0ffee")
    assert rp.source == "replied" and rp.url.endswith("#all/18c0ffee")
    hu = email_proof.derive("asha@acme.in", source="hunter")
    assert (hu.source, hu.url) == ("provider", "https://hunter.io/search/acme.in")


def test_no_source_a_pattern_source_or_a_login_less_commit_is_no_proof():
    assert email_proof.derive("asha@acme.in", source="site") == "no proof"
    assert email_proof.derive("asha@acme.in", source="github") == "no proof"          # no login: no commit to point at
    assert email_proof.derive("asha@acme.in", source="pattern", check_source="reacher",
                              check_verdict="safe") == "pattern source"               # a check does not launder a guess


# ------------------------------------------------------------------ the write hook (every ORM writer)

def test_a_guessed_address_never_enters_at_insert(session):
    session.add(Contact(company_id=1, name="Guess", source="site", email="kiran.das@acme.in"))
    session.commit()
    c = _one(session, "Guess")
    assert c.email is None and c.email_unverified is None and c.email_source is None
    assert c.email_status == "rejected:no-proof"
    assert [r.value for r in session.exec(select(ExtractionReject)).all()] == ["kiran.das@acme.in"]
    assert [r.address for r in session.exec(select(EmailRemoved)).all()] == ["kiran.das@acme.in"]


def test_a_found_address_is_kept_unproved_with_its_proof_written(session):
    session.add(Contact(company_id=1, name="Found", source="web", email="asha@acme.in",
                        research_notes="address published at https://acme.in/team"))
    session.commit()
    c = _one(session, "Found")
    assert c.email is None and c.email_unverified == "asha@acme.in"        # no mail-server check yet
    assert (c.email_source, c.email_proof_url) == ("page", "https://acme.in/team")


def test_a_proved_and_found_address_becomes_mailable(session):
    session.add(EmailCheck(address="asha@acme.in", verdict="safe", source="apify", detail="deliverable"))
    session.commit()
    session.add(Contact(company_id=1, name="Proved", source="linkedin-public", email="asha@acme.in",
                        linkedin="https://www.linkedin.com/in/asha"))
    session.commit()
    c = _one(session, "Proved")
    assert c.email == "asha@acme.in" and c.email_source == "provider"


def test_a_broker_address_is_refused_and_blocklisted(session):
    session.add(Contact(company_id=1, name="Broker", source="web", email="ravi.kumar@acme.in",
                        research_notes="address published at https://contactout.com/Ravi-Kumar"))
    session.commit()
    assert _one(session, "Broker").email_unverified is None
    removed = session.exec(select(EmailRemoved)).one()
    assert removed.address == "ravi.kumar@acme.in" and removed.reasons.startswith("data-broker page")


def test_a_removed_address_never_comes_back_even_with_good_proof(session):
    session.add(EmailRemoved(address="ravi.kumar@acme.in", reasons="no proof", batch="cleanup-2026-12-05"))
    session.commit()
    session.add(Contact(company_id=1, name="Back", source="web", email="ravi.kumar@acme.in",
                        research_notes="address published at https://acme.in/about"))
    session.commit()
    c = _one(session, "Back")
    assert c.email is None and c.email_unverified is None
    assert c.email_status == "rejected:on-the-removed-address-blocklist"


def test_a_stale_proof_does_not_vouch_for_a_new_address(session):
    session.add(Contact(company_id=1, name="Swap", source="web", email="asha@acme.in",
                        research_notes="address published at https://acme.in/team"))
    session.commit()
    c = _one(session, "Swap")
    c.email_unverified, c.research_notes = "someone.else@acme.in", None    # a new address, no new proof
    session.add(c)
    session.commit()
    c = _one(session, "Swap")
    assert c.email_unverified is None and c.email_source is None


def test_an_address_that_bounced_here_is_not_stored_again(session):
    session.add(Contact(company_id=1, name="Dead", source="web", dead_email="asha@acme.in",
                        email="asha@acme.in", research_notes="address published at https://acme.in/team"))
    session.commit()
    assert _one(session, "Dead").email_unverified is None


# ------------------------------------------------------------------ the triggers (raw SQL)

_RAW = ("insert into contact (company_id, name, source, confidence, is_recruiter, created_at, {cols}) "
        "values (1, 'Raw', 'web', 'scraped', 0, '2026-12-05', {vals})")


def _raw(session, cols, vals):
    session.exec(text(_RAW.format(cols=cols, vals=vals)))


def test_raw_sql_without_proof_is_aborted(session):
    with pytest.raises(IntegrityError, match="email_source must be"):
        _raw(session, "email_unverified", "'kiran.das@acme.in'")
    session.rollback()


def test_raw_sql_with_proof_is_allowed_and_a_blocklisted_one_is_aborted(session):
    _raw(session, "email_unverified, email_source, email_proof_url", "'asha@acme.in', 'page', 'https://acme.in/team'")
    session.commit()
    session.add(EmailRemoved(address="ravi@acme.in", reasons="no proof"))
    session.commit()
    with pytest.raises(IntegrityError, match="blocklist"):
        _raw(session, "email_unverified, email_source, email_proof_url", "'ravi@acme.in', 'page', 'https://acme.in/x'")
    session.rollback()


def test_raw_sql_cannot_strip_the_proof_off_a_stored_address(session):
    _raw(session, "email_unverified, email_source, email_proof_url", "'asha@acme.in', 'github', 'https://github.com/a'")
    session.commit()
    with pytest.raises(IntegrityError):
        session.exec(text("update contact set email_proof_url = '' where name = 'Raw'"))
    session.rollback()
    with pytest.raises(IntegrityError):
        session.exec(text("update contact set email_source = 'pattern' where name = 'Raw'"))
    session.rollback()


# ------------------------------------------------------------------ the sender's last net

def test_the_sender_refuses_a_removed_or_unproved_address(session):
    from jobhunter.outreach.sender import found_problem

    session.add(EmailCheck(address="asha@acme.in", verdict="safe", source="apify"))
    session.commit()
    session.add(Contact(id=10, company_id=1, name="Asha", source="linkedin-public", email="asha@acme.in",
                        linkedin="https://www.linkedin.com/in/asha"))
    session.commit()
    ok = Email(contact_id=10, company_id=1, to_email="asha@acme.in", subject="s", body="b")
    assert found_problem(session, ok) is None

    other = Email(contact_id=10, company_id=1, to_email="someone@acme.in", subject="s", body="b")
    assert found_problem(session, other) == "address is not this contact's proved address"

    session.add(EmailRemoved(address="asha@acme.in", reasons="bounced"))
    session.commit()
    assert found_problem(session, ok) == "address was removed (no proof of where it was found)"


# ------------------------------------------------------------------ the one-off cleanup's verdicts

def test_the_cleanup_keeps_proved_and_found_and_removes_the_rest(tmp_path):
    import importlib.util
    from pathlib import Path

    spec = importlib.util.spec_from_file_location(
        "rue", Path(__file__).resolve().parents[1] / "scripts" / "remove_unproved_emails.py")
    rue = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(rue)

    db = tmp_path / "c.db"
    con = sqlite3.connect(db)
    con.executescript("""
        create table company (id integer primary key, name text);
        create table contact (id integer primary key, company_id int, name text, email text, email_unverified text,
            email_status text, email_verified_by text, source text, research_notes text, github text, handle text,
            linkedin text, dead_email text);
        create table email_check (address text primary key, verdict text, source text, detail text);
        create table email (id integer primary key, to_email text, status text, error text, gmail_thread_id text);
        create table reply (id integer primary key, email_id int);
        insert into company values (1, 'Acme');
        insert into email_check values ('asha@acme.in', 'safe', 'apify', 'deliverable');
        insert into contact (id, company_id, name, email, email_status, email_verified_by, source, linkedin)
            values (1, 1, 'Asha', 'asha@acme.in', 'real', 'apify', 'linkedin-public', 'https://linkedin.com/in/asha');
        insert into contact (id, company_id, name, email_unverified, email_status, source, research_notes)
            values (2, 1, 'Ravi', 'ravi@acme.in', 'fake:not-proved', 'web', 'address published at https://acme.in/team');
        insert into contact (id, company_id, name, email_unverified, email_status, source, research_notes)
            values (3, 1, 'Broker', 'b.k@acme.in', 'fake:not-proved', 'web', 'address published at https://rocketreach.co/acme');
        insert into contact (id, company_id, name, email_unverified, email_status, source)
            values (4, 1, NULL, 'hr@acme.in', 'fake:inbox', 'site');
        insert into contact (id, company_id, name, email_unverified, email_status, source, github)
            values (5, 1, 'Gone', 'gone@acme.in', 'fake:dead', 'github', 'https://github.com/gone');
        insert into contact (id, company_id, name, email_unverified, email_status, source, research_notes)
            values (6, 1, NULL, 'xxx@acme.in', 'fake:inbox', 'web', 'address published at https://acme.in/c');
    """)
    con.commit()
    judged = rue.judge(*rue.load(con))
    verdicts = {addr: why for _, _, addr, _, why in judged}
    assert verdicts["asha@acme.in"] == [] and verdicts["ravi@acme.in"] == []
    assert verdicts["b.k@acme.in"][0].startswith("data-broker page")
    assert verdicts["hr@acme.in"] == ["no proof"]
    assert verdicts["gone@acme.in"] == ["bounced or mailbox does not exist"]
    assert verdicts["xxx@acme.in"][0].startswith("looks fake")


# ------------------------------------------------------------------ name-shaped addresses (second pass)
# 2026-12-05, Tejmul: "i see the guessed mails are not removed firstname.lastname@company.com which
# are in this pattern remove them" — option "All name-shaped, everywhere". An address that is just
# the person's name in a pattern stays only when it is proved by use: a reply, or a delivery.

@pytest.mark.parametrize("addr,name,shape", [
    ("priya.sharma@acme.in", "Priya Sharma", "first.last"),
    ("priya_sharma@acme.in", "Priya Sharma", "first_last"),
    ("priyasharma@acme.in", "Priya Sharma", "firstlast"),
    ("psharma@acme.in", "Priya Sharma", "flast"),
    ("p.sharma@acme.in", "Priya Sharma", "f.last"),
    ("priya.s@acme.in", "Priya Sharma", "first.l"),
    ("priyas@acme.in", "Priya Sharma", "firstl"),
    ("sharma.priya@acme.in", "Priya Sharma", "last.first"),
    ("priya@acme.in", "Priya Sharma", "first"),
    ("jose.garcia@acme.in", "José García", "first.last"),
    ("priya.sharma@gmail.com", "Priya K Sharma", "first.last"),
])
def test_an_address_built_from_the_name_is_name_shaped(addr, name, shape):
    assert email_proof.name_shaped(addr, name) == shape


@pytest.mark.parametrize("addr,name", [
    ("priya@acme.in", "Priya"),                 # one-word name: nothing to build a pattern from
    ("ps1994@acme.in", "Priya Sharma"),         # a handle the person chose
    ("hr@acme.in", "Priya Sharma"),
    ("priya.sharma@acme.in", None),
])
def test_other_addresses_are_not_name_shaped(addr, name):
    assert email_proof.name_shaped(addr, name) is None


def test_a_name_shaped_address_needs_a_reply_or_a_delivery():
    li = "https://www.linkedin.com/in/priya"
    refused = email_proof.derive("priya.sharma@acme.in", name="Priya Sharma", check_source="apify",
                                 check_verdict="safe", linkedin=li)
    assert isinstance(refused, str) and refused.startswith("name-shaped: first.last")
    delivered = email_proof.derive("priya.sharma@acme.in", name="Priya Sharma", check_source="apify",
                                   check_verdict="safe", linkedin=li, delivered=True)
    assert isinstance(delivered, email_proof.Proof) and delivered.source == "provider"
    replied = email_proof.derive("priya.sharma@acme.in", name="Priya Sharma", replied_email_id=7)
    assert isinstance(replied, email_proof.Proof) and replied.source == "replied"


def test_the_apify_finder_cannot_store_a_name_shaped_address(session):
    session.add(EmailCheck(address="priya.sharma@acme.in", verdict="safe", source="apify"))
    session.commit()
    session.add(Contact(company_id=1, name="Priya Sharma", source="linkedin-public", email="priya.sharma@acme.in",
                        email_source="provider", email_proof_url="https://www.linkedin.com/in/priya",
                        linkedin="https://www.linkedin.com/in/priya"))
    session.commit()
    p = _one(session, "Priya Sharma")
    assert p.email is None and p.email_unverified is None
    assert p.email_status.startswith("rejected:name-shaped")
    assert session.exec(select(EmailRemoved).where(EmailRemoved.address == "priya.sharma@acme.in")).one()


def test_a_name_shaped_address_already_mailed_without_a_bounce_is_kept(session):
    session.add(EmailCheck(address="kiran.das@acme.in", verdict="safe", source="apify"))
    session.add(Email(contact_id=30, company_id=1, to_email="kiran.das@acme.in", subject="s", body="b", status="sent"))
    session.commit()
    session.add(Contact(id=30, company_id=1, name="Kiran Das", source="linkedin-public", email="kiran.das@acme.in",
                        linkedin="https://www.linkedin.com/in/kiran"))
    session.commit()
    k = _one(session, "Kiran Das")
    assert k.email == "kiran.das@acme.in" and k.email_source == "provider"

    from jobhunter.outreach.sender import found_problem
    assert found_problem(session, Email(contact_id=30, company_id=1, to_email="kiran.das@acme.in",
                                        subject="s", body="b")) is None


def test_the_sender_refuses_a_name_shaped_address_never_delivered(session):
    from jobhunter.outreach.sender import found_problem

    # stored before the rule existed: written straight past the ORM hook, with a proof
    session.add(Contact(id=31, company_id=1, name="Meera Iyer", source="linkedin-public"))
    session.commit()
    session.connection().execute(text(
        "update contact set email = 'meera.iyer@acme.in', email_source = 'provider', "
        "email_proof_url = 'https://www.linkedin.com/in/meera' where id = 31"))
    session.expire_all()
    e = Email(contact_id=31, company_id=1, to_email="meera.iyer@acme.in", subject="s", body="b")
    assert found_problem(session, e).startswith("address is the person's name in a pattern (first.last)")


def test_a_mail_server_check_does_not_overwrite_delivered(session):
    session.add(EmailCheck(address="anu.k@acme.in", verdict="safe", source="reacher"))
    session.commit()
    session.add(Contact(company_id=1, name="Anu Kumar", source="github", email="anu.k@acme.in",
                        email_verified_by="delivered", github="https://github.com/anuk", handle="anuk"))
    session.commit()
    assert _one(session, "Anu Kumar").email_verified_by == "delivered"


def test_the_cleanup_removes_name_shaped_and_already_blocklisted_addresses(tmp_path):
    import importlib.util
    from pathlib import Path

    spec = importlib.util.spec_from_file_location(
        "rue2", Path(__file__).resolve().parents[1] / "scripts" / "remove_unproved_emails.py")
    rue = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(rue)

    con = sqlite3.connect(tmp_path / "n.db")
    con.executescript("""
        create table company (id integer primary key, name text);
        create table contact (id integer primary key, company_id int, name text, email text, email_unverified text,
            email_status text, email_verified_by text, source text, research_notes text, github text, handle text,
            linkedin text, dead_email text);
        create table email_check (address text primary key, verdict text, source text, detail text);
        create table email (id integer primary key, to_email text, status text, error text, gmail_thread_id text);
        create table reply (id integer primary key, email_id int);
        create table email_removed (address text);
        insert into company values (1, 'Acme');
        insert into email_check values ('priya.sharma@acme.in', 'safe', 'apify', 'deliverable');
        insert into email_check values ('kiran.das@acme.in', 'safe', 'apify', 'deliverable');
        insert into email (id, to_email, status) values (1, 'kiran.das@acme.in', 'sent');
        insert into email_removed values ('info@acme.in');
        insert into contact (id, company_id, name, email, source, linkedin)
            values (1, 1, 'Priya Sharma', 'priya.sharma@acme.in', 'linkedin-public', 'https://linkedin.com/in/p');
        insert into contact (id, company_id, name, email, source, linkedin)
            values (2, 1, 'Kiran Das', 'kiran.das@acme.in', 'linkedin-public', 'https://linkedin.com/in/k');
        insert into contact (id, company_id, name, email_unverified, source, research_notes)
            values (3, 1, 'Ravi Menon', 'info@acme.in', 'web', 'address published at https://acme.in/contact');
        insert into contact (id, company_id, name, email_unverified, source, github, handle)
            values (4, 1, 'Dev Rao', 'dev.rao@gmail.com', 'github', 'https://github.com/devr', 'devr');
    """)
    con.commit()
    verdicts = {addr: why for _, _, addr, _, why in rue.judge(*rue.load(con))}
    assert verdicts["priya.sharma@acme.in"][0].startswith("name-shaped: first.last")
    assert verdicts["kiran.das@acme.in"] == []                       # mailed, no bounce: proved by use
    assert verdicts["info@acme.in"] == ["on the removed-address blocklist"]
    assert verdicts["dev.rao@gmail.com"][0].startswith("name-shaped")


def test_a_middle_name_or_a_scraped_tail_does_not_hide_the_pattern():
    assert email_proof.name_shaped("christof.wegmann@photonengine.com", "Christof Wegmann Unite Tokyo") == "first.last"
    assert email_proof.name_shaped("rsharma@acme.in", "Rahul Kumar Sharma") == "flast"
