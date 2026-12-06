""""Ready to ask" and tier 1/2 need a fresher engineering role (review issue 7, 2026-12-05).

latch.bio was #1 on /companies as "T1 ready to ask" while its best role was "AI Biologist", scored
40/100 as not an engineering title.
"""

from __future__ import annotations

from types import SimpleNamespace as NS

import pytest
from sqlmodel import Session, SQLModel, create_engine

from jobhunter import fresher, network, targeting
from jobhunter.db import Company, Job


@pytest.mark.parametrize("title,status,ok", [
    ("AI Biologist - Cancer Biology (Applications)", "fresher", False),   # latch.bio: not engineering
    ("Software Engineer I", "fresher", True),
    ("Software Engineer", "unknown", False),                               # P10.3: plain title, but no text read
    ("Software Engineer II", "not_fresher", False),                        # level II, no years
    ("Senior Backend Engineer", "not_fresher", False),
    ("Data Annotator (freelance)", "fresher", False),                      # gig work
    ("Graduate Engineer Trainee", "fresher", True),
])
def test_eligible(title, status, ok):
    assert fresher.eligible(NS(title=title, fresher=status)) is ok


def test_best_role_is_the_highest_scored_eligible_role():
    jobs = [NS(title="AI Biologist", fresher="fresher", selection_score=90),
            NS(title="SDE I", fresher="fresher", selection_score=70),
            NS(title="Backend Engineer, New Grad", fresher="fresher", selection_score=80)]
    n, best = network.best_role(jobs)
    assert n == 2 and best.title == "Backend Engineer, New Grad"


def test_ready_needs_hiring_a_lead_and_a_role():
    c = NS(hiring_status="verified")
    role = [NS(title="SDE I", fresher="fresher", selection_score=70)]
    bio = [NS(title="AI Biologist", fresher="fresher", selection_score=40)]
    assert network.ready_to_ask(c, role, ["lead"])
    assert not network.ready_to_ask(c, bio, ["lead"])
    assert not network.ready_to_ask(c, role, [])
    assert not network.ready_to_ask(NS(hiring_status="unchecked"), role, ["lead"])


def _graded(titles):
    engine = create_engine("sqlite:///:memory:")
    SQLModel.metadata.create_all(engine)
    with Session(engine) as s:
        c = Company(id=1, name="latch.bio", hq_region="remote", ppo_lpa=158.4, ppo_evidence="stated band",
                    hiring_status="verified")
        s.add(c)
        for i, (t, d) in enumerate(titles):
            s.add(Job(company_id=1, company_name="latch.bio", title=t, description=d, url=f"u{i}",
                      fingerprint=f"f{i}", source="t"))
        s.commit()
        g = targeting.grade_company(s, c)
        return g, c


def test_a_company_with_no_fresher_engineering_role_cannot_be_tier1():
    g, c = _graded([("AI Biologist - Cancer Biology (Applications)", "New grads welcome.")])
    assert c.tier == "prospect"
    assert "no fresher engineering role" in c.tier_reason


def test_with_one_it_keeps_its_pay_tier():
    g, c = _graded([("Software Engineer I", "0-1 years of experience.")])
    assert c.tier == "tier1"
