"""Master brief P7 (2026-12-06): remote-India policy, pay in USD, the pay-first score — and its golden ranking."""

from __future__ import annotations

from datetime import date, datetime, timedelta

import pytest

from jobhunter import company_score as cs
from jobhunter import pay as paymod
from jobhunter import remote_policy as rp
from jobhunter.db import Company, Job

NOW = datetime(2026, 12, 6, 12, 0)
DESC = "We hire new graduates. 0-1 years of experience."


def _job(**kw):
    base = dict(id=1, company_id=1, company_name="Acme", title="Software Engineer I", url="https://a/1",
                source="greenhouse", fresher="fresher", location="Remote - India", description=DESC,
                first_seen_at=NOW - timedelta(days=3))
    base.update(kw)
    return Job(**base)


def _usd_lpa(usd: float) -> float:
    return usd * paymod.FX_USD["INR"] / 100_000


# ------------------------------------------------------------------ the golden ranking

def test_a_posted_india_60k_role_beats_a_us_only_150k_role():
    india = _job(salary_min_lpa=_usd_lpa(55000), salary_max_lpa=_usd_lpa(65000))
    us = _job(id=2, location="Remote (US)", salary_min_lpa=_usd_lpa(140000), salary_max_lpa=_usd_lpa(160000))
    c = Company(id=1, name="Acme")
    parts = cs.score_company(c, [india, us], NOW)
    assert cs.apply_score(india, c, parts) > cs.apply_score(us, c, parts)


def test_a_company_we_know_nothing_about_ranks_below_one_with_evidence():
    known = Company(id=1, name="Known", team_size=20, funding_announced="2026-11-01")
    known_roles = [_job(salary_min_lpa=_usd_lpa(50000), salary_max_lpa=_usd_lpa(70000),
                        location="Bengaluru, India"),
                   _job(id=2, title="Backend Engineer I"), _job(id=3, title="Frontend Engineer I")]
    blank = Company(id=2, name="Blank")
    blank_roles = [_job(id=4, company_id=2, location="Remote")]          # no pay, no place, no funding
    assert cs.score_company(known, known_roles, NOW).score() > cs.score_company(blank, blank_roles, NOW).score()


def test_no_open_fresher_role_gates_the_company_to_zero():
    c = Company(id=1, name="Acme")
    assert cs.score_company(c, [_job(fresher="not_fresher", title="Senior Engineer")], NOW).score() == 0


def test_every_role_region_locked_is_scaled_down():
    c = Company(id=1, name="Acme")
    locked = cs.score_company(c, [_job(location="Remote (US only)")], NOW).score()
    open_ = cs.score_company(c, [_job()], NOW).score()
    assert 0 < locked < open_ * 0.5


def test_a_recent_raise_boosts_up_to_fifteen_percent():
    a = cs.score_company(Company(id=1, name="A", funding_announced="2026-12-01"), [_job()], NOW)
    assert 1.1 < a.F <= 1.15
    b = cs.score_company(Company(id=1, name="A"), [_job()], NOW)
    assert b.F == 1.0


# ------------------------------------------------------------------ who can hire from India

@pytest.mark.parametrize("loc,desc,label", [
    ("Bengaluru, India", "", rp.INDIA_EXPLICIT),
    ("Remote - India", "", rp.INDIA_EXPLICIT),
    ("Remote (Worldwide)", "", rp.WORLDWIDE),
    ("Remote", "We hire anywhere in the world as contractors via Deel.", rp.WORLDWIDE),
    ("Remote (US)", "", rp.REGION_LOCKED),
    ("Remote", "Candidates must reside in the United States.", rp.REGION_LOCKED),
    ("Remote", "This is a W-2 position.", rp.REGION_LOCKED),
    ("San Francisco, CA", "", rp.REGION_LOCKED),
    ("Remote", "Work hours overlap with UTC+5:30 preferred.", rp.TIMEZONE_BAND),
    ("Remote", "Build great software with us.", rp.UNKNOWN),               # a bare remote flag is never enough
])
def test_remote_policy(loc, desc, label):
    assert rp.classify(loc, desc).label == label


def test_strict_us_hours_lower_worldwide_to_point_seven():
    p = rp.classify("Remote (Worldwide)", "EST working hours required.")
    assert p.label == rp.WORLDWIDE and p.weight == 0.7


def test_jsonld_is_read_first():
    p = rp.classify("San Francisco", "", jsonld={"applicantLocationRequirements": {"name": "India"}})
    assert p.label == rp.INDIA_EXPLICIT and "JSON-LD" in p.why


def test_weights_are_the_briefs():
    assert rp.WEIGHT == {"india_explicit": 1.0, "worldwide": 0.85, "timezone_band": 0.5, "unknown": 0.3,
                         "region_locked": 0.05}


# ------------------------------------------------------------------ pay

def test_pay_verdicts():
    assert paymod.verdict(paymod.job_pay(_job())) == "unknown"                       # never "below"
    assert paymod.verdict(paymod.job_pay(_job(salary_max_lpa=_usd_lpa(20000)))) == "below"
    assert paymod.verdict(paymod.job_pay(_job(salary_max_lpa=_usd_lpa(30000)))) == "ok"


def test_a_company_ppo_is_inferred_pay_only_from_entry_level_evidence():
    p = paymod.job_pay(_job(location="Remote (Worldwide)"),
                       Company(id=1, name="A", ppo_lpa=30.0, ppo_evidence="levels.fyi L1: $34,000 total comp"))
    assert p.source == "inferred" and p.confidence == 0.3
    senior = Company(id=1, name="A", ppo_lpa=143.0, ppo_evidence="levels.fyi Senior: $163,000 total comp")
    other_role = Company(id=1, name="A", ppo_lpa=380.0, ppo_evidence="QA Engineer Team Lead: $29,000–$36,000 USD")
    assert not paymod.job_pay(_job(), senior).known and not paymod.job_pay(_job(), other_role).known


def test_a_us_dollar_ladder_is_not_pay_for_an_india_role():
    c = Company(id=1, name="A", ppo_lpa=71.3, ppo_evidence="levels.fyi L1: $81,000 total comp")
    assert not paymod.job_pay(_job(location="Bengaluru, India"), c).known
    assert paymod.job_pay(_job(location="Remote (Worldwide)"), c).source == "inferred"
    inr = Company(id=1, name="A", ppo_lpa=24.0, ppo_evidence="PPO of ₹24 LPA on conversion")
    assert paymod.job_pay(_job(location="Bengaluru, India"), inr).source == "inferred"


def test_upside_is_never_inferred():
    c = Company(id=1, name="A", ppo_lpa=120.0, ppo_evidence="levels.fyi lowest level: $136,000")
    p = paymod.job_pay(_job(location="Remote (Worldwide)"), c)
    assert p.source == "inferred" and not paymod.upside(p, True)


def test_upside_needs_100k_and_india_eligibility():
    p = paymod.job_pay(_job(salary_max_lpa=_usd_lpa(120000)))
    assert paymod.upside(p, True) and not paymod.upside(p, False)


def test_the_fx_table_is_at_most_sixty_days_old():
    age = paymod.fx_age_days(date.today())
    assert age is not None and age <= 60, "update targeting.fx_usd and fx_updated in config.yaml"


def test_the_targets_are_the_briefs():
    assert (paymod.FLOOR_USD, paymod.TARGET_USD, paymod.UPSIDE_USD) == (24000, 50000, 100000)


@pytest.mark.parametrize("name,site,gated", [
    ("RemoteJobsOne", "https://remotejobsone.com", True),
    ("Internshiphub", "https://internshiphub.org", True),
    ("AIDA Recruitment", "", True),
    ("Telecommunications TALENT IT SOLUTIONS", "", True),
    ("Stripe", "https://careers.stripe.com/jobs", False),          # a careers subdomain or path is every employer's
    ("Torq Interface", "https://torq-interface.careers-page.com/", False),
    ("Pearson", "https://pearson.jobs", False),
])
def test_job_boards_and_staffing_firms_are_not_employers(name, site, gated):
    assert bool(cs.not_employer(Company(name=name, website=site))) is gated


def test_a_not_employer_is_gated_to_zero_but_kept():
    c = Company(id=1, name="RemoteJobsOne", website="https://remotejobsone.com")
    parts = cs.score_company(c, [_job(salary_max_lpa=_usd_lpa(90000))], NOW)
    assert parts.score() == 0 and parts.why["gate"].startswith("not an employer")
    assert cs.apply_score(_job(salary_max_lpa=_usd_lpa(90000)), c, parts) == 0
