"""Master brief P5 (2026-12-06): the exact CSV — columns, message word for word, subjects, who goes in."""

from __future__ import annotations

import csv
import io
from datetime import datetime, timedelta
from pathlib import Path

import pytest
from sqlmodel import Session, SQLModel, create_engine, select

from jobhunter import csvout
from jobhunter.db import Company, Contact, CsvBatch, CsvBatchContact, Job

NOW = datetime(2026, 12, 6, 12, 0)
FIXTURE = Path(__file__).parent / "fixtures" / "csv_message_cold.txt"


def test_the_columns_are_exactly_his():
    assert csvout.COLUMNS == ["Name", "Company", "Role", "Email", "Email Status", "Subject", "Message"]


def test_the_cold_message_matches_his_sheet_character_for_character():
    """Built from the first row of data/merge_sent/2026-11-28-…-rightfit-sent.csv, names replaced."""
    got = csvout.message("cold", first="Asha", company="Acme", role="Backend Engineer")
    assert got == FIXTURE.read_text()


def test_the_applied_message_changes_only_the_ask():
    cold = csvout.message("cold", first="Asha", company="Acme", role="SWE")
    applied = csvout.message("applied", first="Asha", company="Acme", role="SWE", job_url="https://acme.dev/j/1")
    assert "I've just applied for the SWE role (https://acme.dev/j/1)" in applied
    assert cold.split("I recently came across")[0] == applied.split("I recently came across")[0]
    assert cold.split("No problem at all if you can't.")[1] == applied.split("No problem at all if you can't.")[1]
    assert "<https://drive.google.com/" in applied and "LinkedIn <https://www.linkedin.com/" in applied


def test_newlines_survive_inside_the_quoted_message():
    row = csvout.Row(Name="Asha Rao", Company="Acme", Role="SWE", Email="asha@acme.dev", Email_Status="verified",
                     Subject="SWE at Acme", Message="Hi Asha,\n\nLine two, with a comma")
    back = list(csv.reader(io.StringIO(csvout.to_csv_text([row]))))
    assert back[0] == csvout.COLUMNS and back[1][6] == "Hi Asha,\n\nLine two, with a comma"


def test_subjects_rotate_inside_a_company_and_stay_short():
    subs = [csvout.subject("Backend Engineer", "Acme", "Asha", n) for n in range(3)]
    assert len(set(subs)) == 3
    long_role = "Senior Staff Distributed Systems Engineer, Payments Infrastructure Platform"
    s = csvout.subject(long_role, "Acme Corporation International", "Asha", 0)
    assert len(s) <= 70 and s == "Asha, quick question"


@pytest.mark.parametrize("bad", ["Backend Engineer 292 days ago at Acme", "Lab Engineer/Assistant... at Acme"])
def test_a_junk_subject_fails_validation(bad):
    with pytest.raises(ValueError):
        csvout.Row(Name="A", Company="Acme", Role="R", Email="a@acme.dev", Email_Status="verified",
                   Subject=bad, Message="m")


def test_file_checks_catch_duplicates_and_the_company_cap(monkeypatch):
    monkeypatch.setattr(csvout, "PER_COMPANY", 1)
    r = dict(Name="A", Company="Acme", Role="R", Email_Status="verified", Subject="R at Acme", Message="m")
    rows = [csvout.Row(Email="a@acme.dev", **r), csvout.Row(Email="a@acme.dev", **r)]
    probs = csvout.validate(rows)
    assert any("duplicate" in p for p in probs) and any("per_company_cap" in p for p in probs)


# ------------------------------------------------------------------ who may go in

@pytest.fixture()
def s(tmp_path):
    eng = create_engine(f"sqlite:///{tmp_path / 'c.db'}")
    SQLModel.metadata.create_all(eng)
    with Session(eng) as session:
        yield session


def _contact(**kw):
    base = dict(company_id=1, name="Asha Rao", source="site")
    base.update(kw)
    return Contact(**base)


def test_verified_and_found_addresses(s):
    proved = _contact(email="asha.dev@acme.dev", email_status="real", email_source="provider",
                      email_proof_url="https://x", linkedin="https://linkedin.com/in/asha")
    assert csvout.address_of(proved, include_found=False) == ("asha.dev@acme.dev", "verified")
    found = _contact(email_unverified="hello.asha@acme.dev", email_source="github", email_proof_url="https://gh/c",
                     email_status="fake:not-proved")
    assert csvout.address_of(found, include_found=False) is None            # checkpoint B: off until his OK
    assert csvout.address_of(found, include_found=True) == ("hello.asha@acme.dev", "found")
    inbox = _contact(email_unverified="team@acme.dev", email_source="page", email_proof_url="https://p",
                     email_status="fake:inbox")
    assert csvout.address_of(inbox, include_found=True) is None
    shaped = _contact(email_unverified="asha.rao@acme.dev", email_source="page", email_proof_url="https://p",
                      email_status="fake:not-proved")
    assert csvout.address_of(shaped, include_found=True) is None             # name-shaped: constructed-looking
    quarantined = _contact(email="x.dev@acme.dev", email_status="real", quarantined=True)
    assert csvout.address_of(quarantined) is None


def _job(**kw):
    base = dict(company_id=1, company_name="Acme", title="Software Engineer I", url="https://acme/1",
                source="greenhouse", location="Remote - India", fresher="fresher", salary_max_lpa=30.0,
                posted_at=NOW - timedelta(days=3))
    base.update(kw)
    return Job(**base)


@pytest.mark.parametrize("change,why", [
    ({"closed_at": NOW}, "closed"),
    ({"title_issue": "placeholder"}, "title"),
    ({"posted_at": NOW - timedelta(days=292)}, "posted over"),
    ({"fresher": "not_fresher"}, "not a fresher"),
    ({"location": "Remote (US)"}, "cannot hire from India"),
    ({"salary_max_lpa": 8.0}, "pay below"),
    ({"salary_max_lpa": None}, "no stated pay"),
])
def test_role_rules(change, why):
    c = Company(id=1, name="Acme", company_score=10)
    ok = _job()
    assert csvout.role_ok(ok, c, NOW) is None
    assert why in (csvout.role_ok(_job(**change), c, NOW) or "")


def test_no_stated_pay_is_allowed_for_a_strong_company():
    assert csvout.role_ok(_job(salary_max_lpa=None), Company(id=1, name="Acme", company_score=80), NOW) is None


def test_a_person_in_an_earlier_batch_is_never_offered_again(s):
    c = _contact(email="asha.dev@acme.dev", email_status="real", email_source="provider", email_proof_url="https://x",
                 linkedin="https://linkedin.com/in/asha")
    s.add(Company(id=1, name="Acme"))
    s.add(c)
    s.commit()
    s.add(CsvBatch(n=1, count=1, kind="cold"))
    s.add(CsvBatchContact(batch_n=1, contact_id=c.id, company_id=1))
    s.commit()
    assert c.id in csvout.offered_contact_ids(s)
    assert 1 in csvout.cooled_companies(s, "cold", datetime.utcnow())
    assert csvout.cooled_companies(s, "applied", datetime.utcnow()) == set()


# ------------------------------------------------------------------ his n8n results

def test_read_results_any_layout():
    text = "Name,Email,Status\nA,a@x.dev,Sent\nB,b@x.dev,Bounced\nC,c@x.dev,error\nD,d@x.dev,\n"
    assert csvout.read_results(text) == [("a@x.dev", "sent"), ("b@x.dev", "bounced"), ("c@x.dev", "failed"),
                                         ("d@x.dev", "sent")]
    assert csvout.read_results("to,bounced\nq@x.dev,yes\n") == [("q@x.dev", "bounced")]


def test_import_results_marks_sent_and_takes_a_bounce_off(tmp_path, monkeypatch):
    from jobhunter import metrics
    from jobhunter.db import Application, EmailRemoved

    eng = create_engine(f"sqlite:///{tmp_path / 'r.db'}")
    SQLModel.metadata.create_all(eng)
    monkeypatch.setattr(csvout, "get_session", lambda: Session(eng))
    monkeypatch.setattr(csvout, "SENT_DIR", tmp_path / "merge_sent")
    with Session(eng) as s:
        s.add(Company(id=1, name="Acme"))
        ok = _contact(email="asha.dev@acme.dev", email_status="real", email_source="provider",
                      email_proof_url="https://x")
        bad = _contact(name="Ravi Kumar", email_unverified="hello.ravi@acme.dev", email_source="github",
                       email_proof_url="https://gh/c", email_status="fake:not-proved")
        s.add(ok)
        s.add(bad)
        s.commit()
        s.add(CsvBatch(n=1, count=2, kind="applied"))
        s.add(CsvBatchContact(batch_n=1, contact_id=ok.id, company_id=1, job_id=7, email="asha.dev@acme.dev",
                              email_status="verified"))
        s.add(CsvBatchContact(batch_n=1, contact_id=bad.id, company_id=1, job_id=7, email="hello.ravi@acme.dev",
                              email_status="found"))
        s.add(Application(id=1, job_id=7, company_id=1, status="applied"))
        s.commit()
        ok_id, bad_id = ok.id, bad.id
    sheet = tmp_path / "results.csv"
    sheet.write_text("Email,Status\nasha.dev@acme.dev,sent\nhello.ravi@acme.dev,bounced\nnobody@else.dev,sent\n")
    out = csvout.import_results(sheet, now=NOW)
    assert (out["sent"], out["bounced"], out["unknown"], out["referral_requested"]) == (2, 1, 1, 1)
    with Session(eng) as s:
        assert s.get(Contact, ok_id).mailed_by_tejmul_at == NOW
        b = s.get(Contact, bad_id)
        assert b.email_unverified is None and b.dead_email == "hello.ravi@acme.dev" and b.email_status == "bounced"
        assert s.exec(select(EmailRemoved).where(EmailRemoved.address == "hello.ravi@acme.dev")).first()
        assert s.get(Application, 1).status == "referral_requested"
        rates = metrics.bounce_rate_by_status(s)
        assert rates["verified"] == {"reported": 1, "bounced": 0, "rate": 0.0}
        assert rates["found"] == {"reported": 1, "bounced": 1, "rate": 1.0}
    assert (tmp_path / "merge_sent").exists()


def test_a_dry_run_import_writes_nothing(tmp_path, monkeypatch):
    eng = create_engine(f"sqlite:///{tmp_path / 'r.db'}")
    SQLModel.metadata.create_all(eng)
    monkeypatch.setattr(csvout, "get_session", lambda: Session(eng))
    monkeypatch.setattr(csvout, "SENT_DIR", tmp_path / "merge_sent")
    with Session(eng) as s:
        c = _contact(email="asha.dev@acme.dev", email_status="real", email_source="provider", email_proof_url="https://x")
        s.add(c)
        s.commit()
        cid = c.id
    sheet = tmp_path / "results.csv"
    sheet.write_text("Email,Status\nasha.dev@acme.dev,sent\n")
    assert csvout.import_results(sheet, dry_run=True)["matched"] == 1
    with Session(eng) as s:
        assert s.get(Contact, cid).mailed_by_tejmul_at is None
    assert not (tmp_path / "merge_sent").exists()
