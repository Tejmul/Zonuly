"""Page headings are not people (review issue 3, 2026-12-05).

Quest Global's /services/ pages gave us "Let's connect", "Hi-Tech Facilities", "Digital Design",
"Data-driven design" and "Specialized testing environments" as leads, one with a stray `">` in
its title. guardrails.lead_name is applied by the flush hook to every new or changed contact: a
failing row is quarantined (kept, never shown, counted or mailed), not deleted.
"""

from __future__ import annotations

import pytest
from sqlmodel import Session, SQLModel, create_engine

from jobhunter import guardrails, metrics
from jobhunter.db import Company, Contact, Job


@pytest.mark.parametrize("name", [
    "Let’s connect", "Hi-Tech Facilities", "Specialized testing environments", "Digital Design",
    "Data-driven design", "Privacy Policy", "Career Opportunities", "Human Resources", "First Last",
    "Learn more about us", "Our Team", "Priya <b>Sharma</b>", 'Anil" onclick=',
    "One Two Three Four Five Six",
])
def test_headings_html_and_formats_are_not_people(name):
    assert not guardrails.lead_name(name)


@pytest.mark.parametrize("name", ["Priya Sharma", "José María García López", "Bharath Mohan Govindaraj", "ZHAO Jin-Xiang"])
def test_real_names_pass(name):
    assert guardrails.lead_name(name)


def test_a_known_first_name_passes_but_a_bare_word_does_not():
    assert guardrails.lead_name("Andrico", name_source="address-first")
    assert not guardrails.lead_name("Andrico")


def test_no_name_is_not_a_heading():
    assert guardrails.lead_name(None) and guardrails.lead_name("  ")


def test_a_name_read_off_a_services_page_is_refused_but_a_team_page_is_fine():
    assert not guardrails.lead_name("Rachel Thomas", notes="named at https://acme.com/services/cloud")
    assert not guardrails.lead_name("Rachel Thomas", notes="named at https://acme.com/blog/launch")
    assert guardrails.lead_name("Rachel Thomas", notes="named at https://acme.com/about/team")
    assert guardrails.lead_name("Rachel Thomas", notes="named at https://acme.com/news/funding")


@pytest.mark.parametrize("raw,clean", [
    ('Sustainable Engineering ">', "Sustainable Engineering"),
    ("<b>Senior</b> Engineer &amp; Lead", "Senior Engineer & Lead"),
    ("Backend Engineer />", "Backend Engineer"),
    ("Plain title", "Plain title"),
])
def test_html_is_stripped_from_titles(raw, clean):
    assert guardrails.strip_html(raw) == clean


@pytest.fixture()
def session():
    engine = create_engine("sqlite:///:memory:")
    SQLModel.metadata.create_all(engine)
    with Session(engine) as s:
        s.add(Company(id=1, name="Quest Global", domain="questglobal.com"))
        s.commit()
        yield s


def test_the_hook_quarantines_at_insert_and_cleans_the_title(session):
    session.add(Contact(company_id=1, name="Specialized testing environments", role='Sustainable Engineering ">',
                        source="site", research_notes="named at https://www.questglobal.com/services/epcm"))
    session.add(Contact(company_id=1, name="Asha Rao", role="Software Engineer", source="site",
                        affiliation="verified-current", linkedin="https://linkedin.com/in/asha"))
    session.commit()
    junk = session.query(Contact).filter(Contact.name == "Specialized testing environments").one()
    asha = session.query(Contact).filter(Contact.name == "Asha Rao").one()
    assert junk.quarantined and junk.quarantine_reason.startswith("name:")
    assert junk.role == "Sustainable Engineering"
    assert not asha.quarantined
    assert not guardrails.is_ready(junk)
    assert metrics.people_total(session) == 1


def test_a_fixed_name_leaves_quarantine(session):
    session.add(Contact(id=5, company_id=1, name="Digital Design", source="site"))
    session.commit()
    p = session.get(Contact, 5)
    assert p.quarantined
    p.name = "Meera Iyer"
    session.add(p)
    session.commit()
    assert not p.quarantined and p.quarantine_reason is None


def test_job_titles_lose_html_too(session):
    session.add(Job(company_name="Quest Global", title='Backend Engineer ">', url="u", fingerprint="f", source="t"))
    session.commit()
    assert session.query(Job).one().title == "Backend Engineer"


def test_one_word_on_a_row_with_a_profile_is_a_login_not_a_heading():
    assert guardrails.lead_name("kbysani", has_profile=True)
    assert not guardrails.lead_name("kbysani")
