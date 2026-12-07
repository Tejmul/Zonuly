"""P10.5 (2026-12-07): evidence that a person still works there, and company people coverage. No network."""

from __future__ import annotations

from datetime import datetime, timedelta
from types import SimpleNamespace

import pytest
from sqlmodel import Session, SQLModel, create_engine, select

from jobhunter.contacts import evidence as ev
from jobhunter.db import Company, Contact, ContactEvidence, ContactIdentity

NOW = datetime(2026, 12, 7, 12, 0)


def test_confidence_is_one_minus_the_product():
    assert ev.confidence([]) == 0
    assert ev.confidence([0.9]) == 0.9
    assert ev.confidence([0.8, 0.5]) == pytest.approx(0.9)
    assert ev.confidence([0.3, 0.3]) == pytest.approx(0.51)


def test_a_team_page_lasts_30_days():
    w, exp = ev.lifetime("team_page", NOW)
    assert w == 0.9 and exp == NOW + timedelta(days=30)
    assert ev.weight_now("team_page", w, NOW, None, exp, NOW + timedelta(days=29)) == 0.9
    assert ev.weight_now("team_page", w, NOW, None, exp, NOW + timedelta(days=30)) == 0


def test_a_commit_fades_to_zero_at_a_year():
    commit = NOW - timedelta(days=100)
    w, exp = ev.lifetime("github_commit", NOW, commit)
    assert exp == commit + timedelta(days=365)
    assert ev.weight_now("github_commit", w, NOW, commit, exp, commit) == pytest.approx(0.8)
    assert ev.weight_now("github_commit", w, NOW, commit, exp, commit + timedelta(days=182.5)) == pytest.approx(0.4)
    assert ev.weight_now("github_commit", w, NOW, commit, exp, commit + timedelta(days=366)) == 0


def test_an_ats_posting_never_expires_on_its_own():
    assert ev.lifetime("ats", NOW) == (0.9, None)


def test_an_unknown_source_type_is_refused():
    with pytest.raises(ValueError):
        ev.lifetime("linkedin_scrape", NOW)


def test_coverage_formula():
    eng = ("engineer", "Software Engineer", 0.9)
    assert ev.coverage([]) == 0
    assert ev.coverage([eng]) == pytest.approx(0.35 / 3, abs=1e-3)
    assert ev.coverage([eng] * 5) == pytest.approx(0.35)
    full = [eng] * 3 + [("eng_manager", "EM", 0.6), ("recruiter", "Recruiter", 0.6), ("founder", "Founder", 0.6)]
    assert ev.coverage(full) == 1.0
    assert ev.coverage([("other", "CTO & co-founder", 0.9)]) == pytest.approx(0.25)    # a CTO counts as M
    assert ev.coverage([("engineer", "SWE", 0.7)]) == 0                                # under ready_at: not E


def _c(**kw):
    base = dict(id=1, affiliation="likely-current", affiliation_source=None, affiliation_checked_at=NOW,
                created_at=NOW, linkedin=None, email_proof_url=None, affiliation_evidence=None, last_commit_at=None,
                github=None, source="web", role="Engineer", handle=None, email=None, email_unverified=None)
    base.update(kw)
    return SimpleNamespace(**base)


def test_backfill_maps_stored_columns_and_skips_inboxes():
    cs = [_c(id=1, affiliation_source="team-page", email_proof_url="https://acme.dev/team",
             affiliation_evidence="Asha Rao — Backend Engineer"),
          _c(id=2, source="github", handle="AshaR", github="https://github.com/AshaR",
             last_commit_at=NOW - timedelta(days=10), email_unverified="asha@users.noreply.github.com"),
          _c(id=3, affiliation="generic", affiliation_source="company-address", email="jobs@acme.dev"),
          _c(id=4, source="github", handle="ashar", affiliation_source="org-member")]
    plan = ev.plan_backfill(cs, set(), {})
    types = sorted((e["contact_id"], e["source_type"]) for e in plan.evidence)
    assert types == [(1, "team_page"), (2, "github_commit"), (4, "github_org")]
    assert all(e["backfilled"] for e in plan.evidence)
    assert {"contact_id": 2, "key_type": "github_login", "key_value": "ashar"} in plan.identities
    assert plan.conflicts == 1                                  # contact 4 is the same login: merge candidate
    assert not any(i["contact_id"] == 3 for i in plan.identities)


def test_backfill_is_idempotent():
    cs = [_c(id=1, affiliation_source="team-page", email_proof_url="https://acme.dev/team")]
    have = {(1, "team_page", "https://acme.dev/team")}
    assert ev.plan_backfill(cs, have, {}).evidence == []


@pytest.fixture()
def s(monkeypatch):
    eng = create_engine("sqlite://")
    SQLModel.metadata.create_all(eng)
    monkeypatch.setattr(ev, "get_session", lambda: Session(eng))
    monkeypatch.setattr(ev, "init_db", lambda: None)
    with Session(eng) as session:
        yield session


def test_add_refreshes_and_recompute_writes_confidence_and_coverage(s):
    s.add(Company(id=1, name="Acme"))
    s.add(Contact(id=1, company_id=1, name="Asha Rao", source="site", role_class="engineer", role="Engineer"))
    s.commit()
    ev.add(s, 1, "team_page", tos_basis="first_party_page", source_url="https://acme.dev/team", observed_at=NOW)
    ev.add(s, 1, "team_page", tos_basis="first_party_page", source_url="https://acme.dev/team", observed_at=NOW)
    ev.add(s, 1, "github_org", tos_basis="official_api", observed_at=NOW)
    s.commit()
    assert len(s.exec(select(ContactEvidence)).all()) == 2
    out = ev.recompute(now=NOW + timedelta(days=1))
    assert out["ready"] == 1
    s.expire_all()
    assert s.get(Contact, 1).employment_confidence == pytest.approx(0.98)
    assert s.get(Company, 1).people_coverage == pytest.approx(0.35 / 3, abs=1e-3)
    ev.recompute(now=NOW + timedelta(days=40))                    # both signals expired
    s.expire_all()
    assert s.get(Contact, 1).employment_confidence == 0


def test_identity_keys_find_the_same_human(s):
    assert ev.add_identity(s, 1, "github_login", "AshaR") is None
    s.commit()
    assert ev.add_identity(s, 2, "github_login", "ashar") == 1
    assert ev.add_identity(s, 1, "linkedin_url", "https://in.linkedin.com/in/asha/") is None
    s.commit()
    assert s.exec(select(ContactIdentity.key_value).where(ContactIdentity.key_type == "linkedin_url")).one() == \
        "linkedin.com/in/asha"


def test_a_proved_company_mailbox_is_evidence():
    cs = [_c(id=9, email="asha@acme.dev", email_status="real", email_kind="company"),
          _c(id=10, email="asha@gmail.com", email_status="real", email_kind="personal")]
    assert [(e["contact_id"], e["source_type"]) for e in ev.plan_backfill(cs, set(), {}).evidence] == \
        [(9, "live_mailbox")]
