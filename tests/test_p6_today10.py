"""Master brief P6 (2026-12-06): Today's 10 — the rules, one a company, the roll-off, the Applied flow."""

from __future__ import annotations

from datetime import datetime, timedelta

import pytest
from fastapi import HTTPException
from sqlmodel import Session, SQLModel, create_engine, select

from jobhunter import today10
from jobhunter.db import Application, ApplicationEvent, Company, Job

NOW = datetime(2026, 12, 6, 2, 0)          # 07:30 IST
DESC = "We hire new graduates. 0-1 years of experience. Python, APIs."


@pytest.fixture()
def eng(tmp_path, monkeypatch):
    e = create_engine(f"sqlite:///{tmp_path / 't10.db'}")
    SQLModel.metadata.create_all(e)
    monkeypatch.setattr(today10, "get_session", lambda: Session(e))
    monkeypatch.setattr(today10, "init_db", lambda: None)
    monkeypatch.setattr(today10, "REPORT_DIR", tmp_path / "reports")
    return e


def _company(s, cid, name, score=50.0):
    s.add(Company(id=cid, name=name, company_score=score))


def _job(s, cid, name, title="Software Engineer I", **kw):
    base = dict(company_id=cid, company_name=name, title=title, url=f"https://jobs.example/{name}/{title}",
                source="greenhouse", location="Remote - India", description=DESC, salary_max_lpa=40.0,
                posted_at=NOW - timedelta(days=2), first_seen_at=NOW - timedelta(days=2))
    base.update(kw)
    j = Job(**base)
    s.add(j)
    return j


def _seed(e, n=12):
    with Session(e) as s:
        for i in range(1, n + 1):
            _company(s, i, f"Co{i}")
            _job(s, i, f"Co{i}", salary_max_lpa=20.0 + 5 * i)
        s.commit()


def test_ten_roles_one_a_company_best_first(eng):
    _seed(eng)
    with Session(eng) as s:
        _job(s, 12, "Co12", title="Backend Engineer I", salary_max_lpa=10.0)     # a second, weaker role at Co12
        s.commit()
    out = today10.run(now=NOW, recheck=False, link_check=False)
    assert out["picked"] == 10
    companies = [r["company"] for r in out["roles"]]
    assert len(set(companies)) == 10 and companies[0] == "Co12"               # best pay first
    assert "Backend Engineer I" not in [r["role"] for r in out["roles"]]
    with Session(eng) as s:
        assert len(s.exec(select(ApplicationEvent)).all()) == 10


def test_a_second_run_the_same_day_tops_up_never_replaces(eng):
    _seed(eng, 5)
    assert today10.run(now=NOW, recheck=False, link_check=False)["picked"] == 5
    again = today10.run(now=NOW + timedelta(hours=1), recheck=False, link_check=False)
    assert again["picked"] == 0
    with Session(eng) as s:
        assert len(s.exec(select(Application)).all()) == 5


@pytest.mark.parametrize("change", [
    {"closed_at": NOW},
    {"location": "Remote (US only)"},
    {"location": "San Francisco, CA"},
    {"salary_max_lpa": 8.0},                    # ~$9k: below the $24k floor
    {"title": "Senior Software Engineer"},
    {"title": "Software Engineer I..."},       # truncated (the flush hook sets title_issue)
    {"title": "General Application"},          # placeholder
    {"posted_at": NOW - timedelta(days=20), "first_seen_at": NOW - timedelta(days=20)},
])
def test_rules(eng, change):
    with Session(eng) as s:
        _company(s, 1, "Acme")
        _job(s, 1, "Acme", **change)
        s.commit()
    assert today10.run(now=NOW, recheck=False, link_check=False)["picked"] == 0


def test_no_stated_pay_is_fine(eng):
    with Session(eng) as s:
        _company(s, 1, "Acme", score=5)
        _job(s, 1, "Acme", salary_max_lpa=None)
        s.commit()
    assert today10.run(now=NOW, recheck=False, link_check=False)["picked"] == 1


def test_widens_to_fourteen_days_when_the_week_is_thin(eng):
    with Session(eng) as s:
        _company(s, 1, "Acme")
        _job(s, 1, "Acme", posted_at=NOW - timedelta(days=10), first_seen_at=NOW - timedelta(days=10))
        s.commit()
    out = today10.run(now=NOW, recheck=False, link_check=False)
    assert out["picked"] == 1 and out["days_used"] == 14


def test_new_today_gets_the_boost(eng):
    with Session(eng) as s:
        _company(s, 1, "Old")
        _company(s, 2, "New")
        _job(s, 1, "Old", salary_max_lpa=45.0)
        _job(s, 2, "New", salary_max_lpa=40.0, posted_at=NOW - timedelta(hours=3), first_seen_at=NOW - timedelta(hours=3))
        s.commit()
    out = today10.run(now=NOW, recheck=False, link_check=False)
    assert out["roles"][0]["company"] == "New" and "new today" in out["roles"][0]["reason"]


def test_a_dead_apply_link_drops_the_role(eng, monkeypatch):
    _seed(eng, 2)
    monkeypatch.setattr(today10, "check_links",
                        lambda urls: {u: (u + "/direct", 404 if "Co2" in u else 200) for u in urls})
    out = today10.run(now=NOW, recheck=False, link_check=True)
    assert [r["company"] for r in out["roles"]] == ["Co1"]
    assert out["skipped"].get("apply link answered 404") == 1


def test_unapplied_roll_off_after_three_days_and_never_return(eng):
    _seed(eng, 1)
    today10.run(now=NOW, recheck=False, link_check=False)
    later = NOW + timedelta(days=3, hours=1)
    out = today10.run(now=later, recheck=False, link_check=False)
    assert out["rolled_off"] == 1 and out["picked"] == 0
    with Session(eng) as s:
        a = s.exec(select(Application)).one()
        assert a.status == "closed" and "rolled off" in a.notes


def test_applied_queues_the_free_people_search(eng, monkeypatch):
    _seed(eng, 1)
    today10.run(now=NOW, recheck=False, link_check=False)
    with Session(eng) as s:
        aid = s.exec(select(Application)).one().id
    card = today10.mark(aid, "applied")
    assert card["status"] == "applied" and card["people_queued_at"]
    calls = []
    from jobhunter import referrals

    monkeypatch.setattr(referrals, "people_for_company",
                        lambda cid, linkedin=True: calls.append((cid, linkedin)) or {"before": [0, 0], "after": [2, 1]})
    out = today10.people_step(5)
    assert calls == [(1, False)] and out["done"] == 1                       # never LinkedIn
    assert today10.people_step(5)["queued"] == 0                           # done once
    with Session(eng) as s:
        notes = [e.status_to for e in s.exec(select(ApplicationEvent).where(ApplicationEvent.application_id == aid))]
        assert notes == ["suggested", "applied", "applied"]


def test_an_unknown_status_is_refused(eng):
    _seed(eng, 1)
    today10.run(now=NOW, recheck=False, link_check=False)
    with pytest.raises(ValueError):
        today10.mark(1, "maybe")


def test_the_report_lists_every_role_with_its_link(eng):
    _seed(eng, 3)
    out = today10.run(now=NOW, recheck=False, link_check=False)
    text = open(out["report"]).read()
    assert text.startswith("# Today's 10 — 2026-12-06")
    assert text.count("**Apply here:** https://jobs.example/") == 3


def test_the_buttons_are_refused_on_the_public_instance(monkeypatch):
    from jobhunter import access, api

    monkeypatch.setattr(access, "PUBLIC", True)
    with pytest.raises(HTTPException) as e:
        api.apply_mark(1, api.ApplyMark(status="applied"))
    assert e.value.status_code == 403


def test_pay_text():
    from jobhunter.pay import Pay

    assert today10.pay_text(Pay(None, None, None, 0)) == "not stated"
    assert today10.pay_text(Pay(60000, 90000, "posted", 1)) == "$60k–$90k"
    assert today10.pay_text(Pay(45000, 45000, "inferred", 0.3)) == "$45k (inferred)"


def test_a_job_board_is_never_on_the_list(eng):
    with Session(eng) as s:
        s.add(Company(id=1, name="RemoteJobsOne", website="https://remotejobsone.com", company_score=90))
        _job(s, 1, "RemoteJobsOne", salary_max_lpa=80.0)
        s.commit()
    out = today10.run(now=NOW, recheck=False, link_check=False)
    assert out["picked"] == 0 and out["skipped"].get("not an employer (job board / staffing firm)") == 1


def test_redo_supersedes_untouched_suggestions_and_may_pick_them_again(eng):
    _seed(eng, 3)
    today10.run(now=NOW, recheck=False, link_check=False)
    with Session(eng) as s:
        first = s.exec(select(Application).where(Application.rank == 1)).one().id
    today10.mark(first, "applied")
    out = today10.run(now=NOW + timedelta(hours=1), recheck=False, link_check=False, redo=True)
    assert out["skipped"]["superseded (redo)"] == 2 and out["picked"] == 2       # the applied one stays
    with Session(eng) as s:
        rows = s.exec(select(Application)).all()
        assert len(rows) == 3 and sorted(a.status for a in rows) == ["applied", "suggested", "suggested"]
        assert len(today10.listing(s, day="2026-12-06")) == 3


def test_a_refusal_is_not_a_dead_link_and_the_direct_url_is_stored(eng, monkeypatch):
    _seed(eng, 1)
    monkeypatch.setattr(today10, "check_links", lambda urls: {u: ("https://acme.dev/jobs/1", 0) for u in urls})
    out = today10.run(now=NOW, recheck=False, link_check=True)
    assert out["picked"] == 1
    with Session(eng) as s:
        assert s.exec(select(Application)).one().apply_url == "https://acme.dev/jobs/1"


def test_freehire_tracking_is_stripped():
    assert today10._TRACKING.sub(lambda x: x.group(1) if x.group(2) else "",
                                 "https://x.ai/p/?gh_jid=1&utm_source=freehire.me").rstrip("?&") == "https://x.ai/p/?gh_jid=1"
    assert today10._TRACKING.sub(lambda x: x.group(1) if x.group(2) else "",
                                 "https://l.in/jobs/view/4/?utm_source=freehire.me").rstrip("?&") == "https://l.in/jobs/view/4/"


def test_the_freehire_redirect_is_followed_to_the_employer():
    import asyncio

    class R:
        status_code = 302
        headers = {"location": "https://www.linkedin.com/jobs/view/4495799381/?utm_source=freehire.me"}

    class H:
        async def get(self, *a, **k):
            return R()

    got = asyncio.run(today10._direct(H(), "https://freehire.me/jobs/software-engineer-intern-q2-5bjrbcpi"))
    assert got == "https://www.linkedin.com/jobs/view/4495799381/"
