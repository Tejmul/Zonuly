"""2026-12-07: landing said 19,933 companies, the Companies page 10,794. Tracked + held back = every row scraped,
and every held-back row says why. No network."""

from __future__ import annotations

from types import SimpleNamespace as NS

from sqlmodel import Session, SQLModel, create_engine

from jobhunter import metrics, network
from jobhunter.db import Company


def test_held_reason_names_the_rule():
    assert network.held_reason(NS(status="merged", status_reason=None, merged_into=7))[0] == "merged"
    assert network.held_reason(NS(status="quarantined", status_reason="bare and unrescuable"))[1] == \
        "bare and unrescuable"
    assert network.held_reason(NS(status="below_pay_bar", status_reason="no pay proved"))[0] == "below_pay_bar"
    assert network.held_reason(NS(status=None, overrated=True, overrated_reason="famous"))[0] == "overrated"
    assert network.held_reason(NS(status=None, overrated=None, tier_reason="staffing firm"))[1] == "staffing firm"


def test_tracked_plus_held_back_is_every_company():
    eng = create_engine("sqlite://")
    SQLModel.metadata.create_all(eng)
    with Session(eng) as s:
        s.add_all([Company(name="A"), Company(name="B", tier="reject"), Company(name="C", status="merged"),
                   Company(name="D", status="quarantined"), Company(name="E", overrated=True),
                   Company(name="F", tier="reject", list_key="india-star")])
        s.commit()
        assert metrics.companies_tracked(s) == 2
        assert metrics.companies_held_back(s) == 4
        assert metrics.companies_tracked(s) + metrics.companies_held_back(s) == metrics.companies_scraped_all(s)
