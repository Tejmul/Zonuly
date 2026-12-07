"""P10.4 (2026-12-07): the people engine — names on postings, GitHub people, one save path, the queue. No network."""

from __future__ import annotations

from datetime import datetime, timedelta

import pytest
from sqlmodel import Session, SQLModel, create_engine, select

from jobhunter.contacts import ats_people, engine, evidence as ev, github_people as gp, people_store as ps
from jobhunter.db import AtsBoard, Company, Contact, ContactEvidence, ContactIdentity, Job, PeopleSearch, utcnow


# ------------------------------------------------------------------ postings

def test_a_posting_names_its_recruiter_and_hiring_manager():
    text = ("About the role…\n\nRecruiter: Dina Hussain\n\nHiring Manager: Parinitha Kotrakere Ramesh\n"
            "Your recruiter will be Sam Ortiz.")
    got = ats_people.people_in(text)
    assert {"name": "Dina Hussain", "role": "Recruiter"} in got
    assert {"name": "Parinitha Kotrakere Ramesh", "role": "Hiring Manager"} in got
    assert {"name": "Sam Ortiz", "role": "Recruiter"} in got


def test_a_posting_that_publishes_an_address():
    got = ats_people.people_in("Interested? Send your resume to zubair@populate.com.")
    assert got == [{"email": "zubair@populate.com"}]


def test_steps_of_a_process_are_not_people():
    assert ats_people.people_in("Interview loop:\n- Hiring Manager\n- Coding Challenge") == []
    assert ats_people.people_in("We will contact you from @anthropic.com addresses only.") == []


def test_a_first_party_posting_is_the_companys_own_page():
    f = ats_people.found_for("https://boards.greenhouse.io/acme/jobs/1", "greenhouse", "Acme",
                             {"name": "Dina Hussain", "role": "Recruiter"})
    assert f.team_page and f.signals[0].source_type == "ats" and f.signals[0].tos_basis == "first_party_page"
    agg = ats_people.found_for("https://wellfound.com/jobs/1", "wellfound", "Acme",
                               {"name": "Dina Hussain", "role": "Recruiter"})
    assert agg.team_page is None and "Acme" in agg.public_mention and agg.signals[0].tos_basis == "public_record"


# ------------------------------------------------------------------ GitHub

def test_the_profile_company_field_is_the_claim():
    assert gp.employer_of({"company": "@Razorpay"}, "Razorpay", "razorpay.com") == "@Razorpay"
    assert gp.employer_of({"company": "@adobe", "bio": "ex:@razorpay"}, "Razorpay", "razorpay.com") is None
    assert gp.employer_of({"company": None, "bio": "Engineer @Razorpay | OSS"}, "Razorpay", "razorpay.com")
    assert gp.employer_of({"company": None, "bio": "Previously @razorpay"}, "Razorpay", "razorpay.com") is None


def test_a_link_in_the_company_field_is_not_a_claim():
    assert gp.employer_of({"company": "Also at https://gitlab.com/garethtdavies"}, "davies", None) is None


def test_a_company_account_is_not_a_person():
    f = gp.person(_profile(login="tdh-cl", name="Teladoc Health Chile", company="Teladoc Health"),
                  company_name="Teladoc Health", domain="teladochealth.com", org=None, member=False, commit=None,
                  searched=True)
    assert f is None


def test_only_an_identifiable_company_is_searched():
    assert not gp.searchable("davies", None, None)
    assert gp.searchable("tabby", "https://tabby.ai", None)


def test_a_person_who_shares_the_companys_name_is_still_a_person():
    assert not gp.names_the_company("Kevin Griffin", "Griffin", None)
    assert gp.names_the_company("Dr. Tabby", "tabby", None)
    assert gp.names_the_company("Intermedia Studio Hong Kong", "Intermedia", None)


@pytest.mark.parametrize("claim,ok", [
    ("@CartoDB", True), ("CARTO", True), ("Software Development Intern at Portnox", True), ("Tabby.ai", True),
    ("Griffin Consulting, Inc.", False), ("Griffin Media", False), ("Nexxen", True)])
def test_a_search_hit_must_name_this_company_not_a_namesake(claim, ok):
    names = {"@CartoDB": ("carto", "CartoDB"), "CARTO": ("carto", "CartoDB"), "Tabby.ai": ("tabby", "tabby-ai")}
    co, org = names.get(claim, (claim.split()[-1].strip(".,") if "Portnox" not in claim else "Portnox", None))
    if "Griffin" in claim:
        co, org = "Griffin", None
    hit = gp.person(_profile(login="x1", name="Lee Park", company=claim), company_name=co, domain=None, org=org,
                    member=False, commit=None, searched=True)
    assert (hit is not None) == ok


def test_city_lock():
    assert gp.in_city("Bangalore, India", ["bangalore", "bengaluru"])
    assert not gp.in_city("India", ["bangalore", "bengaluru"])
    assert not gp.in_city(None, ["bangalore"])
    assert gp.in_city(None, None)


def _profile(**kw):
    return {"login": "asha", "name": "Asha Rao", "type": "User", "company": None, "bio": None, "email": None,
            "blog": "", "twitter_username": None} | kw


def test_a_commit_alone_does_not_make_a_person():
    commit = {"name": "Asha", "email": "asha@corp.example", "at": datetime(2026, 11, 1), "repo": "acme/api"}
    assert gp.person(_profile(), company_name="Acme", domain="acme.io", org="acme", member=False, commit=commit,
                     searched=False) is None


def test_a_member_with_a_commit_carries_both_signals_and_the_commit_address_is_only_a_key():
    commit = {"name": "Asha", "email": "asha.commits@gmail.com", "at": datetime(2026, 11, 1), "repo": "acme/api"}
    f = gp.person(_profile(email="asha@rao.dev"), company_name="Acme", domain="acme.io", org="acme", member=True,
                  commit=commit, searched=False)
    assert {s.source_type for s in f.signals} == {"github_org", "github_commit"}
    assert f.email == "asha@rao.dev" and f.email_source == "github" and f.email_proof_url == "https://github.com/asha"
    assert f.identity_emails == ["asha.commits@gmail.com"]


def test_a_search_hit_counts_only_when_the_profile_names_the_company():
    hit = gp.person(_profile(company="Acme"), company_name="Acme", domain="acme.io", org=None, member=False,
                    commit=None, searched=True)
    assert [s.source_type for s in hit.signals] == ["github_search"]
    assert gp.person(_profile(company="Globex"), company_name="Acme", domain="acme.io", org=None, member=False,
                     commit=None, searched=True) is None


def test_the_pacer_keeps_its_gaps():
    import asyncio
    import time
    p = gp.Pacer(core_gap=0.05, search_gap=0.1)

    async def go():
        for _ in range(3):
            await p.wait("core")
    t = time.monotonic()
    asyncio.run(go())
    assert time.monotonic() - t >= 0.1 and p.calls["core"] == 3


# ------------------------------------------------------------------ the store

@pytest.fixture()
def db(monkeypatch):
    eng = create_engine("sqlite://")
    SQLModel.metadata.create_all(eng)
    for mod in (ev, ps, ats_people, engine):
        monkeypatch.setattr(mod, "get_session", lambda: Session(eng), raising=False)
        monkeypatch.setattr(mod, "init_db", lambda: None, raising=False)
    with Session(eng) as s:
        s.add(Company(id=1, name="Acme", domain="acme.io", website="https://acme.io"))
        s.commit()
    return eng


def _member(login="asha", name="Asha Rao", **kw):
    return ps.Found(name=name, source="github", channel="github", url=f"https://github.com/{login}", login=login,
                    github=f"https://github.com/{login}", name_source="github-profile", org_member=True,
                    signals=[ps.Signal("github_org", "official_api", "https://github.com/orgs/acme/people", "member")],
                    **kw)


def test_save_adds_a_tied_person_with_evidence_and_keys(db):
    out = ps.save(1, [_member(identity_emails=["asha.c@gmail.com"])])
    assert out["added"] == 1 and out["signals"] == 1
    with Session(db) as s:
        c = s.exec(select(Contact)).one()
        assert c.affiliation == "verified-current" and c.role_class == "engineer" and c.handle == "asha"
        assert c.email is None and c.email_unverified is None          # a commit address is never an address
        keys = {(k.key_type, k.key_value) for k in s.exec(select(ContactIdentity))}
        assert ("github_login", "asha") in keys and ("email", "asha.c@gmail.com") in keys
        assert s.exec(select(ContactEvidence)).one().source_type == "github_org"


def test_save_twice_refreshes_and_never_duplicates(db):
    ps.save(1, [_member()])
    out = ps.save(1, [_member(name="Asha R.")])            # same login, a different display name
    assert out["added"] == 0 and out["refreshed"] == 1
    with Session(db) as s:
        assert len(s.exec(select(Contact)).all()) == 1
        assert len(s.exec(select(ContactEvidence)).all()) == 1


def test_save_matches_by_name_at_the_same_company(db):
    with Session(db) as s:
        s.add(Contact(company_id=1, name="Asha Rao", source="site", affiliation="unconfirmed"))
        s.commit()
    out = ps.save(1, [_member()])
    assert out["refreshed"] == 1 and out["upgraded"] == 1
    with Session(db) as s:
        c = s.exec(select(Contact)).one()
        assert c.affiliation == "verified-current" and c.github == "https://github.com/asha"


def test_nobody_is_added_without_a_tie(db):
    stranger = ps.Found(name="Bo Chen", source="github", login="bo", employer_claim="Globex",
                        signals=[ps.Signal("github_search", "official_api", "https://github.com/bo")])
    assert ps.save(1, [stranger])["skipped"] == 1
    with Session(db) as s:
        assert s.exec(select(Contact)).all() == []


def test_a_published_profile_address_carries_its_proof(db):
    ps.save(1, [_member(email="builds@asharao.dev", email_source="github", email_proof_url="https://github.com/asha",
                        email_evidence="public address on the GitHub profile")])
    with Session(db) as s:
        c = s.exec(select(Contact)).one()
        assert c.email_unverified == "builds@asharao.dev" and c.email is None
        assert c.email_source == "github" and c.email_proof_url == "https://github.com/asha"


def test_a_shared_inbox_on_a_profile_drops_the_inbox_not_the_person(db):
    out = ps.save(1, [_member(email="hello@asharao.dev", email_source="github", email_proof_url="https://github.com/asha")])
    assert out["added"] == 1
    with Session(db) as s:
        c = s.exec(select(Contact)).one()
        assert c.affiliation == "verified-current" and c.email is None and c.email_unverified is None


def test_a_name_shaped_published_address_is_still_refused(db):
    ps.save(1, [_member(email="asha.rao@acme.io", email_source="github", email_proof_url="https://github.com/asha")])
    with Session(db) as s:
        c = s.exec(select(Contact)).one()
        assert c.email is None and c.email_unverified is None and c.name == "Asha Rao"


def test_a_posting_recruiter_is_added_and_counts_while_the_posting_is_open(db):
    url = "https://boards.greenhouse.io/acme/jobs/1"
    with Session(db) as s:
        s.add(Job(company_id=1, company_name="Acme", title="Software Engineer", url=url, source="greenhouse",
                  fingerprint="f1", description="Build APIs.\n\nRecruiter: Dina Hussain\n"))
        s.commit()
    out = ats_people.find(1)
    assert out["found"] == 1 and out["added"] == 1
    ev.recompute([1])
    with Session(db) as s:
        c = s.exec(select(Contact)).one()
        assert c.role_class in ("recruiter", "tech_recruiter") and c.employment_confidence == pytest.approx(0.9)
        j = s.exec(select(Job)).one()
        j.closed_at = utcnow()
        s.add(j)
        s.commit()
    ev.recompute([1])
    with Session(db) as s:
        assert s.exec(select(Contact)).one().employment_confidence == 0


# ------------------------------------------------------------------ the queue

def test_queue_puts_eligible_roles_first_and_skips_covered_and_recent(db):
    now = utcnow()
    with Session(db) as s:
        s.add(Company(id=2, name="Beta", company_score=90))
        s.add(Company(id=3, name="Gamma", company_score=10, people_coverage=0.9))
        s.add(Company(id=4, name="Delta", company_score=50))
        s.add(Company(id=5, name="Eps", company_score=95))
        for cid, title in ((1, "SDE-1"), (3, "SDE-1"), (4, "Associate Software Engineer")):
            s.add(Job(company_id=cid, company_name="x", title=title, url=f"https://x/{cid}", source="greenhouse",
                      fingerprint=f"q{cid}", posted_at=now - timedelta(days=cid)))
        s.add(AtsBoard(company_id=2, ats="greenhouse", slug="beta", status="live"))
        s.add(AtsBoard(company_id=5, ats="greenhouse", slug="eps", status="dead"))
        s.add(PeopleSearch(company_id=4, source="github", searched_at=now))
        s.commit()
    assert engine.queue("github") == [1, 2]          # 4 searched today, 3 covered, 5 has no live board
    assert engine.queue("ats") == [1, 4, 2]


def test_sync_does_not_double_count_a_signal_the_source_recorded(db):
    ps.save(1, [_member()])
    with Session(db) as s:
        c = s.exec(select(Contact)).one()
        c.affiliation_source = "org-member"               # what the older miners write
        s.add(c)
        s.commit()
    ev.sync([1])
    with Session(db) as s:
        assert len(s.exec(select(ContactEvidence).where(ContactEvidence.source_type == "github_org")).all()) == 1


def test_recompute_for_a_company_with_nobody_yet(db):
    out = ev.recompute([1])
    assert out["contacts"] == 0 and out["companies"] == 1
    with Session(db) as s:
        assert s.get(Company, 1).people_coverage == 0
