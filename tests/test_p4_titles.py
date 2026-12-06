"""Master brief P4 (2026-12-06): the defects of Tejmul's last CSV (114 rows, 33 companies), each pinned
by the exact string it showed."""

from __future__ import annotations

import pytest
from sqlmodel import Session, SQLModel, create_engine, select

from jobhunter import fresher, pipeline
from jobhunter import normalize as norm
from jobhunter.db import Job
from jobhunter.scrapers.base import RawJob


@pytest.mark.parametrize("raw,clean,days", [
    ("Forward Deployed AI Engineer 292 days ago", "Forward Deployed AI Engineer", 292),
    ("System Engineer 36 days ago", "System Engineer", 36),
    ("Backend Engineer - Posted 3 weeks ago", "Backend Engineer", 21),
    ("ML Engineer · 1 month ago", "ML Engineer", 30),
])
def test_date_text_leaves_the_title_and_becomes_a_fallback_date(raw, clean, days):
    c = norm.clean_title(raw)
    assert (c.title, c.ago_days) == (clean, days)


def test_the_company_name_prefix_is_removed():
    assert norm.clean_title("Tracxn - Backend Developer", "Tracxn").title == "Backend Developer"
    assert norm.clean_title("Tracxn - Backend Developer", "Tracxn Technologies").title == "Backend Developer"
    assert norm.clean_title("Backend Engineer at Acme", "Acme Inc").title == "Backend Engineer"


def test_a_truncated_title_is_flagged_and_not_stored():
    assert norm.clean_title("Lab Engineer/Assistant-Electronics ...").truncated
    assert norm.clean_title("Senior Platform Engineer, Infrastruc…").truncated
    assert not pipeline.keep(RawJob(company_name="Acme", title="Software Engineer, Distributed Sys...",
                                    url="https://x/1", source="careers"))


@pytest.mark.parametrize("title", ["AI SSE", "BDC Platform Administrator 7+", "Senior Software Engineer",
                                   "Staff Engineer", "Lead Developer", "Principal ML Engineer"])
def test_senior_titles_read_senior(title):
    assert norm.is_senior(title)
    assert fresher.classify(title).status == fresher.NOT_FRESHER


def test_level_two_is_not_fresher_unless_the_posting_says_zero_to_two_years():
    assert fresher.classify("Software Engineer II").status == fresher.NOT_FRESHER
    assert fresher.classify("Software Engineer II", "Experience: 0-2 years.").status == fresher.FRESHER
    assert fresher.classify("SDE 1").status == fresher.FRESHER
    assert not norm.is_senior("C++ Engineer") and not norm.is_senior("Web3 Engineer")


@pytest.mark.parametrize("title", ["Electro Optics Engineering Intern", "Lab Engineer/Assistant-Electronics",
                                   "VLSI Design Engineer", "PCB Design Engineer", "Photonics Engineer"])
def test_non_software_titles_are_not_relevant(title):
    assert not norm.title_relevant(title)


def test_placeholders_are_not_roles():
    c = norm.clean_title("Multiple Engineering Positions")
    assert c.placeholder and not fresher.engineering_title(c.title)
    assert norm.is_placeholder("General Application") and not norm.is_placeholder("Software Engineer")


@pytest.mark.parametrize("raw,clean", [("DATA SCIENTIST", "Data Scientist"),
                                       ("SENIOR DEVOPS ENGINEER - AI/ML", "Senior DevOps Engineer - AI/ML"),
                                       ("IOS DEVELOPER", "iOS Developer"),
                                       ("Software Engineer", "Software Engineer")])
def test_capitals(raw, clean):
    assert norm.clean_title(raw).title == clean


def test_every_writer_gets_a_clean_title(tmp_path):
    eng = create_engine(f"sqlite:///{tmp_path / 't.db'}")
    SQLModel.metadata.create_all(eng)
    with Session(eng) as s:
        s.add(Job(company_name="Tracxn", title="Tracxn - Backend Developer 12 days ago", url="u1", source="careers"))
        s.add(Job(company_name="Acme", title="Multiple Engineering Positions", url="u2", source="careers"))
        s.commit()
        a, b = (s.exec(select(Job).where(Job.url == u)).one() for u in ("u1", "u2"))
        assert a.title == "Backend Developer" and a.posted_at is not None and a.posted_at_source == "text"
        assert b.title_issue == "placeholder"


def test_a_title_listing_both_levels_stays_open_and_a_count_is_not_seniority():
    assert fresher.classify("Software Engineer I/II").status != fresher.NOT_FRESHER
    assert fresher.classify("Software Engineer I and II - Client Engineering").status != fresher.NOT_FRESHER
    assert not norm.is_senior("QuantScope (35+ exchanges, 6-provider LLM fallback)")
    assert norm.is_senior("Applied ML engineer, Evals & data (5+ Years, 60L)")


def test_experience_after_the_date_text_is_still_read():
    c = norm.clean_title("Production Engineer (Assembly & Testing) 43 days ago 5+ years")
    assert c.title == "Production Engineer (Assembly & Testing)" and c.exp_hint == "5+ years"
