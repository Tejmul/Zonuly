"""Every page shows the same number for the same metric (review issue 9, 2026-12-05).

The review read "people who could refer" as 55,049 on the Dashboard and 21,197 on Leads, "people
with an address" as 38,033 / 5,543 / 0.8%, complete companies as 1,114 / 1,113 / 0.1%, companies
tracked as 6,204 / 7,078, and Sarvam's leads as 18 on the Dashboard and 15 on its own page. This
calls each page's API on one database and asserts the shared metrics are equal, and equal to
jobhunter/metrics.py.
"""

from __future__ import annotations

import sys

import pytest
from fastapi.testclient import TestClient
from sqlmodel import Session, SQLModel, create_engine

from jobhunter import api, metrics
from jobhunter.db import Company, Contact, EmailCheck, Job

DESC = "Acme builds payment rails for Indian merchants, from UPI to cards, with one API."


@pytest.fixture()
def client(tmp_path, monkeypatch):
    engine = create_engine(f"sqlite:///{tmp_path / 'm.db'}")
    SQLModel.metadata.create_all(engine)
    for name, mod in list(sys.modules.items()):
        if name.startswith("jobhunter") and mod is not None:
            if hasattr(mod, "get_session"):
                monkeypatch.setattr(mod, "get_session", lambda: Session(engine), raising=False)
            if hasattr(mod, "init_db"):
                monkeypatch.setattr(mod, "init_db", lambda: None, raising=False)
    with Session(engine) as s:
        common = dict(website="https://x.in", description=DESC, hiring_status="verified", hq_region="india")
        s.add(Company(id=1, name="Acme", domain="acme.in", tier="tier1", complete=True, complete_missing="[]", **common))
        s.add(Company(id=2, name="Beta", domain="beta.in", tier="prospect", complete=False, **common))
        s.add(Company(id=3, name="Gone", domain="gone.in", tier="reject", complete=True, **common))      # a reject
        s.add(Company(id=4, name="Dup", domain="dup.in", tier="tier1", status="merged", **common))     # merged
        s.add(Company(id=5, name="Star", domain="star.in", tier="reject", list_key="india-star", list_rank=1,
                      complete=False, **common))                                                        # on a list
        s.add(EmailCheck(address="asha.dev@acme.in", verdict="safe", source="apify"))
        s.add(Job(company_id=1, company_name="Acme", title="SDE I", url="u1", fingerprint="f1", source="t",
                  description="0-1 years of experience."))
        s.commit()
        ready = dict(affiliation="verified-current", role_class="engineer", referral_rank=2)
        s.add(Contact(company_id=1, name="Asha Rao", source="linkedin-public", email="asha.dev@acme.in",
                      email_source="provider", email_proof_url="https://apify.com/run/1",
                      linkedin="https://www.linkedin.com/in/asha", **ready))           # ready, proved address
        s.add(Contact(company_id=1, name="Ravi Kumar", source="github", github="https://github.com/ravi", **ready))
        s.add(Contact(company_id=1, name="Digital Design", source="site", **ready))  # a heading: quarantined
        s.add(Contact(company_id=2, name="Nita Shah", source="github", github="https://github.com/nita",
                      affiliation="unconfirmed"))                                      # found, not ready
        s.add(Contact(company_id=4, name="Old Row", source="github", github="https://github.com/old", **ready))
        s.commit()
    return TestClient(api.app)


def test_every_page_agrees(client):
    m = {k: v["value"] for k, v in client.get("/api/metrics").json()["metrics"].items()}
    ov = client.get("/api/overview").json()
    leads = client.get("/api/leads", params={"who": "ready", "limit": 1}).json()
    audit = client.get("/api/audit").json()["addresses"]
    grouped = client.get("/api/companies/grouped").json()["stats"]

    # people found
    assert m["people_total"] == ov["contacts"]["total"] == ov["leads"]["people_total"] == audit["people_total"] == 4
    # referrals: people with an email, proved or found (Asha proved; nobody else has one)
    assert m["referrals"] == ov["contacts"]["referrals"] == 1
    # ready to ask (people): Dashboard, Leads, Scraping health
    assert m["ready_referrers"] == ov["contacts"]["ready"] == leads["counts"]["total"] == audit["ready_referrers"] == 2
    # people with a proved address
    assert (m["people_with_address"] == m["verified_addresses"] == ov["contacts"]["verified"] == ov["leads"]["with_email"]
            == leads["counts"]["people_with_address"] == audit["people_with_address"] == 1)
    # companies: complete and tracked
    assert m["companies_complete"] == ov["companies"] == grouped["shown_complete"] == audit["companies_complete"] == 1
    assert (m["companies_tracked"] == ov["companies_tracked"] == grouped["shown_complete"] + grouped["being_filled"]
            == audit["companies_tracked"] == 3)                       # Acme, Beta, the listed Star
    assert m["companies_scraped_all"] == ov["companies_all"] == grouped["scraped_all"] == 5


def test_a_company_has_the_same_leads_on_every_page(client):
    detail = client.get("/api/companies/1/detail").json()
    grouped = {r["id"]: r for r in client.get("/api/companies/grouped").json()["companies"]}
    assert detail["leads"] == grouped[1]["referrals"]["reachable"]
    assert all(p["name"] != "Digital Design" for p in detail["people"])


def test_every_metric_has_a_definition(client):
    for k, v in client.get("/api/metrics").json()["metrics"].items():
        assert v["definition"], k
        assert getattr(metrics, k).__doc__, k
