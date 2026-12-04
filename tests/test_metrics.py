"""One definition of "has an address" for every page (jobhunter/metrics.py, 2026-12-05).

The Dashboard said 52,377, Leads 6,659 and Scraping health 1.5% for "people with an address",
because each counted its own way (two of them included unproved hints). Now all three call
metrics, and an unproved address is neither counted nor shown.
"""

from __future__ import annotations

import pytest
from sqlmodel import Session, SQLModel, create_engine

from jobhunter import metrics
from jobhunter.db import Company, Contact, EmailCheck


@pytest.fixture()
def session():
    engine = create_engine("sqlite:///:memory:")
    SQLModel.metadata.create_all(engine)
    with Session(engine) as s:
        s.add(Company(id=1, name="Acme", domain="acme.in"))
        s.add(Company(id=2, name="Zeta", domain="zeta.in"))
        s.add(EmailCheck(address="asha.dev@acme.in", verdict="safe", source="apify"))
        s.commit()
        s.add(Contact(company_id=1, name="Asha Rao", source="linkedin-public", email="asha.dev@acme.in",
                      linkedin="https://www.linkedin.com/in/asha"))                 # proved -> counted
        s.add(Contact(company_id=1, name="Ravi Kumar", source="web", email="ravi.dev@acme.in",
                      research_notes="address published at https://acme.in/team"))  # found, unproved -> not
        s.add(Contact(company_id=2, name="Nita Shah", source="github"))                   # no address
        s.commit()
        yield s


def test_only_a_proved_address_counts(session):
    assert metrics.people_total(session) == 3
    assert metrics.people_with_address(session) == 1
    assert metrics.companies_with_address(session) == 1
    assert metrics.address_counts_by_company(session) == {1: 1}


def test_an_unproved_address_is_never_shown(session):
    from sqlmodel import select

    ravi = session.exec(select(Contact).where(Contact.name == "Ravi Kumar")).one()
    assert ravi.email_unverified == "ravi.dev@acme.in"            # kept, waiting for a check
    assert metrics.has_address(ravi) is False and metrics.shown_address(ravi) is None


def test_the_audit_fill_rates_use_the_same_definition(session):
    from jobhunter import audit

    fill = audit.fill_rates(session)
    assert fill["counts"]["people_with_email"] == metrics.companies_with_address(session)
