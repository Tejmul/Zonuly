"""2026-12-11 (his choice "Public job pages"): open roles the pipeline would offer get a public page for search engines
— never a person, an address or a closed, senior or ineligible role — with Google's JobPosting data from the posting."""

from __future__ import annotations

from datetime import datetime

import pytest
from fastapi.testclient import TestClient
from sqlmodel import Session, SQLModel, create_engine

from jobhunter import access, public_jobs as pj
from jobhunter.db import Company, Job

TEXT = "We build payments infrastructure. You will write Go and Python services, own them in production. " * 4


@pytest.fixture()
def eng(monkeypatch):
    e = create_engine("sqlite://", connect_args={"check_same_thread": False},
                      poolclass=__import__("sqlalchemy.pool", fromlist=["StaticPool"]).StaticPool)
    SQLModel.metadata.create_all(e)
    monkeypatch.setattr(pj, "get_session", lambda: Session(e))
    pj._memo.update(at=0.0, rows=None, busy=False)
    with Session(e) as s:
        s.add(Company(id=1, name="Acme Pay", website="https://acme.example"))
        rows = [
            dict(id=1, title="Backend Engineer", location="Remote - India", remote=True, eligibility_level="fresher",
                 pay_min_usd=50000, pay_max_usd=70000),
            dict(id=2, title="ML Engineer Intern", location="Berlin, Germany", remote=False, is_internship=True,
                 eligibility_level="fresher", stipend_inr_month=None),
            dict(id=3, title="Senior Staff Engineer", location="Remote - India", remote=True, is_senior=True),
            dict(id=4, title="Frontend Engineer", location="Bengaluru, India", remote=False,
                 closed_at=datetime(2026, 12, 10)),
            dict(id=5, title="Data Engineer", location="Hyderabad, India", remote=False,
                 description=TEXT + " You need 8+ years of professional experience building data platforms."),
            dict(id=6, title="Software Engineer", location="Bengaluru, India", remote=False, description="Short."),
            dict(id=7, title="Full Stack Developer", location="Bengaluru, India", remote=False,
                 eligibility_level="early_career", salary_min_lpa=18, salary_max_lpa=24),
            dict(id=8, title="Platform Engineer", location="Munich, Germany", remote=False),
        ]
        for r in rows:
            s.add(Job(**({"company_id": 1, "company_name": "Acme Pay", "url": f"https://jobs.example/{r['id']}",
                          "source": "greenhouse", "description": TEXT, "fingerprint": f"f{r['id']}",
                          "first_seen_at": datetime(2026, 12, 11, 10, r["id"])} | r)))
        s.commit()
    return e


def test_only_open_offered_roles_with_a_posting_are_public(eng):
    assert sorted(r.id for r in pj.rows()) == [1, 2, 7, 8]
    assert pj.detail(3) is None and pj.detail(4) is None and pj.detail(5) is None and pj.detail(6) is None


def test_browse_pages_group_roles_the_way_people_search(eng):
    assert [c["id"] for c in pj.listing("remote-jobs-india")["items"]] == [1]
    assert [c["id"] for c in pj.listing("jobs-in-germany")["items"]] == [8, 2]
    assert [c["id"] for c in pj.listing("internships")["items"]] == [2]
    # Germany: the Blue Card route is for a full-time role, not an internship
    assert [c["id"] for c in pj.listing("visa-sponsorship-jobs")["items"]] == [8]
    assert [c["id"] for c in pj.listing("full-stack-developer-jobs")["items"]] == [7]
    assert pj.listing("no-such-page") is None
    assert [c["id"] for c in pj.listing(q="full stack")["items"]] == [7]


def test_a_role_page_carries_jobposting_data_from_the_posting(eng):
    d = pj.detail(1)
    assert d["slug"] == "1-backend-engineer-at-acme-pay" and d["pay"] == "$50k–$70k a year"
    ld = d["json_ld"]
    assert ld["@type"] == "JobPosting" and ld["employmentType"] == "FULL_TIME"
    assert ld["jobLocationType"] == "TELECOMMUTE" and ld["applicantLocationRequirements"]["name"] == "India"
    assert ld["baseSalary"]["currency"] == "USD" and ld["baseSalary"]["value"]["minValue"] == 50000
    assert ld["hiringOrganization"]["sameAs"] == "https://acme.example"
    lpa = pj.detail(7)["json_ld"]
    assert lpa["baseSalary"]["currency"] == "INR" and lpa["baseSalary"]["value"]["maxValue"] == 2_400_000
    assert lpa["jobLocation"]["address"]["addressCountry"] == "IN"
    assert pj.detail(2)["json_ld"]["employmentType"] == "INTERN"


def test_nothing_about_people_is_in_a_public_page(eng):
    d = pj.detail(1)
    flat = str(d).lower()
    for word in ("contact", "referr", "email", "notes", "selection_why", "match_reasons"):
        assert word not in flat


def test_the_sitemap_lists_public_roles_and_non_empty_pages(eng):
    sm = pj.sitemap()
    assert sorted(j["slug"] for j in sm["jobs"]) == ["1-backend-engineer-at-acme-pay",
                                                      "2-ml-engineer-intern-at-acme-pay",
                                                      "7-full-stack-developer-at-acme-pay",
                                                      "8-platform-engineer-at-acme-pay"]
    cats = {c["slug"]: c["lastmod"] for c in sm["categories"]}
    assert cats["remote-jobs-india"] == "2026-12-11" and "jobs-in-uk" not in cats
    assert sm["latest"] == "2026-12-11"


def test_valid_through_is_the_listing_horizon_after_the_board_last_listed_it(eng):
    ld = pj.detail(1)["json_ld"]
    # never seen by a poll since: first seen 2026-12-11 10:01, plus VALID_DAYS
    assert ld["validThrough"].startswith("2027-01-10T10:01")


def test_public_routes_open_without_sign_in_and_only_for_reading():
    assert access.is_open_when_gated("GET", "/api/public/jobs")
    assert access.is_open_when_gated("GET", "/api/public/jobs/12")
    assert not access.is_open_when_gated("POST", "/api/public/jobs")
    assert not access.is_open_when_gated("GET", "/api/jobs")
    assert not access.is_open_when_gated("GET", "/api/leads")


def test_the_api_serves_them(eng):
    from jobhunter.api import app

    c = TestClient(app)
    assert c.get("/api/public/jobs", params={"cat": "remote-jobs-india"}).json()["total"] == 1
    assert c.get("/api/public/jobs/1").json()["title"] == "Backend Engineer"
    assert c.get("/api/public/jobs/3").status_code == 404
    assert c.get("/api/public/jobs", params={"cat": "nope"}).status_code == 404
    assert len(c.get("/api/public/index").json()["categories"]) == len(pj.CATEGORIES)
