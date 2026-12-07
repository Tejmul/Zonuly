"""P10.4 (2026-12-07): the later people sources — Hugging Face, Bluesky, OpenAlex, HN, personal sites, Form D — and
how the engine schedules them. No network."""

from __future__ import annotations

import pytest
from sqlmodel import Session, SQLModel, create_engine

from jobhunter.contacts import (bsky_people, engine, evidence as ev, formd_people, hf_members, hn_people,
                                openalex_people, people_store as ps, personal_sites)
from jobhunter.db import Company, Contact, ContactIdentity, Job, PeopleSearch


# ------------------------------------------------------------------ Hugging Face

def test_the_hf_org_must_be_the_companys_name():
    orgs = [{"name": "sarvam", "fullname": "Sarvam Internal"}, {"name": "sarvamai", "fullname": "Sarvam AI"}]
    assert hf_members.pick_org(orgs, "Sarvam AI") in ("sarvam", "sarvamai")
    assert hf_members.pick_org([{"name": "cohere-labs-community", "fullname": "Cohere Labs Community"}], "Cohere") is None


def test_an_hf_org_must_be_confirmed():
    assert hf_members.confirmed({"isVerified": True}, "h2o.ai", None)
    assert hf_members.confirmed({"isVerified": False, "details": "We build agents. https://acme.io"}, "acme.io", None)
    assert not hf_members.confirmed({"isVerified": False, "details": "Griffin labs research"}, "griffin.com", None)
    assert not hf_members.confirmed(None, "acme.io", None)


def test_hf_members_need_a_real_name():
    got = hf_members.people([{"user": "nreimers", "fullname": "Nils Reimers", "type": "user"},
                             {"user": "xyz123", "fullname": "xyz123", "type": "user"},
                             {"user": "anon", "fullname": "", "type": "user"}], org="Cohere", company_name="Cohere")
    assert [f.name for f in got] == ["Nils Reimers"]
    assert got[0].hf_user == "nreimers" and got[0].signals[0].source_type == "hf" and "Cohere" in got[0].public_mention


# ------------------------------------------------------------------ Bluesky

def _actor(bio, name="Tyler Hillery", handle="tylerhillery.bsky.social"):
    return {"did": "did:plc:abc", "handle": handle, "displayName": name, "description": bio}


def test_a_bluesky_bio_must_place_them_there_now():
    f = bsky_people.person(_actor("Software Engineer (Storage) @Supabase"), company_name="Supabase",
                           domain="supabase.com")
    assert f and f.bsky_did == "did:plc:abc" and f.signals[0].source_type == "bsky" and f.site_url is None
    assert bsky_people.person(_actor("Engineering @newrelic, formerly @supabase"), company_name="Supabase",
                              domain="supabase.com") is None
    assert bsky_people.person(_actor("The official account", name="Supabase"), company_name="Supabase",
                              domain="supabase.com") is None


def test_a_custom_domain_handle_is_their_site():
    f = bsky_people.person(_actor("Engineer at @Supabase", handle="www.tylerhillery.com"), company_name="Supabase",
                           domain="supabase.com")
    assert f.site_url == "https://tylerhillery.com"


# ------------------------------------------------------------------ OpenAlex

def test_the_institution_is_matched_by_its_homepage_domain():
    res = [{"id": "I2", "display_name": "Cohere Consulting (United States)", "homepage_url": "https://www.cohere-llc.com/"},
           {"id": "I1", "display_name": "Cohere (Canada)", "homepage_url": "https://cohere.com"}]
    assert openalex_people.pick_institution(res, "cohere.com", None)["id"] == "I1"
    assert openalex_people.pick_institution(res[:1], "cohere.com", None) is None
    hatch = [{"id": "I3", "display_name": "Hatch (Canada)", "homepage_url": "https://www.hatch.com"}]
    assert openalex_people.pick_institution(hatch, "hatch.co", None) is None
    certara = [{"id": "I4", "display_name": "Certara", "homepage_url": "https://www.certara.com"}]
    assert openalex_people.pick_institution(certara, "careers.certara.com", None)["id"] == "I4"


def test_only_recent_authors_count():
    inst = {"id": "https://openalex.org/I1", "display_name": "Cohere (Canada)"}
    a = [{"id": "https://openalex.org/A1", "display_name": "Tom Hosking",
          "affiliations": [{"institution": {"id": "https://openalex.org/I1"}, "years": [2026, 2025]}]},
         {"id": "https://openalex.org/A2", "display_name": "Old Author",
          "affiliations": [{"institution": {"id": "https://openalex.org/I1"}, "years": [2021]}]}]
    got = openalex_people.people(a, inst=inst, company_name="Cohere", year=2026)
    assert [f.name for f in got] == ["Tom Hosking"] and got[0].signals[0].source_type == "openalex"


# ------------------------------------------------------------------ HN

def test_an_hn_post_that_names_who_to_write_to():
    got = hn_people.people_in("We're hiring! Email Jane Doe at jane@acme.io with your GitHub.\n-- Sam Lee, CTO")
    assert {"name": "Jane Doe", "role": None, "email": "jane@acme.io"} in got
    assert {"name": "Sam Lee", "role": "CTO"} in got
    assert not any(p.get("email") == "jane@acme.io" and not p.get("name") for p in got)


def test_an_hn_hit_is_a_public_mention_not_the_companys_page():
    f = hn_people.found_for("https://news.ycombinator.com/item?id=1", "Acme", {"name": "Sam Lee", "role": "CTO"})
    assert f.team_page is None and "Hacker News" in f.public_mention and f.signals[0].source_type == "hn"


# ------------------------------------------------------------------ personal sites

def test_a_platform_profile_is_not_a_personal_site():
    assert personal_sites.site_ok("https://asharao.dev")
    assert not personal_sites.site_ok("https://medium.com/@asha")
    assert not personal_sites.site_ok("github.com/asha")


def test_a_site_gives_its_own_address_and_a_current_mention():
    pages = [("https://asharao.dev/", '<p>I am a backend engineer at Acme, building payments.</p>'
              '<a href="mailto:me@asharao.dev">mail</a> <a href="mailto:someone@gmail.com">x</a>')]
    got = personal_sites.evidence_on(pages, site="asharao.dev", company_name="Acme", domain="acme.io")
    assert got["email"] == "me@asharao.dev" and "engineer at Acme" in got["mention"]
    old = [("https://asharao.dev/", "<p>Previously an engineer at Acme.</p>")]
    assert "mention" not in personal_sites.evidence_on(old, site="asharao.dev", company_name="Acme", domain="acme.io")


# ------------------------------------------------------------------ Form D

FORMD_XML = """<edgarSubmission><primaryIssuer><entityName>ACME AI INC</entityName></primaryIssuer>
<relatedPersonsList>
 <relatedPersonInfo><relatedPersonName><firstName>JANE</firstName><lastName>DOE</lastName></relatedPersonName>
  <relatedPersonRelationshipList><relationship>Executive Officer</relationship><relationship>Director</relationship>
  </relatedPersonRelationshipList></relatedPersonInfo>
 <relatedPersonInfo><relatedPersonName><firstName>Max</firstName><lastName>Investor</lastName></relatedPersonName>
  <relatedPersonRelationshipList><relationship>Director</relationship></relatedPersonRelationshipList></relatedPersonInfo>
</relatedPersonsList></edgarSubmission>"""


def test_form_d_related_people():
    got = formd_people.related_people(FORMD_XML)
    assert got == [{"name": "Jane Doe", "roles": ["Executive Officer", "Director"]},
                   {"name": "Max Investor", "roles": ["Director"]}]
    assert formd_people.related_people("not xml") == []


# ------------------------------------------------------------------ with a database

@pytest.fixture()
def db(monkeypatch):
    eng = create_engine("sqlite://")
    SQLModel.metadata.create_all(eng)
    for mod in (ev, ps, engine, hf_members, bsky_people, openalex_people, hn_people, personal_sites, formd_people):
        monkeypatch.setattr(mod, "get_session", lambda: Session(eng), raising=False)
        monkeypatch.setattr(mod, "init_db", lambda: None, raising=False)
    with Session(eng) as s:
        s.add(Company(id=1, name="Acme", domain="acme.io", website="https://acme.io"))
        s.commit()
    return eng


def test_a_city_locked_company_skips_sources_without_locations(db, monkeypatch):
    for mod in (hf_members, bsky_people, openalex_people):
        monkeypatch.setattr(mod, "city_lock", lambda c: ["bengaluru"])
        monkeypatch.setattr(mod, "get_json", lambda *a, **k: pytest.fail("no call for a city-locked company"))
        assert "city-locked" in mod.find(1)["skipped"]


def test_form_d_waits_for_the_sec_user_agent(db, monkeypatch):
    from jobhunter.scrapers import sec_formd
    monkeypatch.setattr(sec_formd, "user_agent", lambda: None)
    assert "user_agent" in formd_people.find(1)["skipped"]
    assert "user_agent" in engine.run("formd", budget_s=5)["skipped"]


def test_hf_find_saves_members_with_evidence(db, monkeypatch):
    monkeypatch.setattr(hf_members, "city_lock", lambda c: None)
    replies = {"quicksearch": {"orgs": [{"name": "acme", "fullname": "Acme"}]}, "overview": {"isVerified": True},
               "members": [{"user": "asha", "fullname": "Asha Rao", "type": "user"}]}
    monkeypatch.setattr(hf_members, "get_json",
                        lambda url, *a, **k: replies[next(k for k in ("members", "overview") if k in url)
                                                     if any(k in url for k in ("members", "overview")) else "quicksearch"])
    out = hf_members.find(1)
    assert out["added"] == 1 and out["org"] == "acme"
    with Session(db) as s:
        c = s.query(Contact).one()
        assert c.source == "hf" and c.affiliation == "likely-current" and c.role_class == "engineer"
        assert s.query(ContactIdentity).filter_by(key_type="hf_user", key_value="asha").one()


def test_engine_queues_site_and_hn_only_where_there_is_something_to_read(db):
    from jobhunter.db import AtsBoard
    with Session(db) as s:
        s.add(Company(id=2, name="Beta", domain="beta.io"))
        for cid in (1, 2):
            s.add(AtsBoard(company_id=cid, ats="greenhouse", slug=f"s{cid}", status="live"))
        s.add(Contact(id=10, company_id=1, name="Asha Rao", source="github", affiliation="verified-current"))
        s.add(ContactIdentity(contact_id=10, key_type="site_url", key_value="asharao.dev"))
        s.add(Job(company_id=2, company_name="Beta", title="Engineer", url="https://news.ycombinator.com/item?id=1",
                  source="hn", fingerprint="h1", description="x"))
        s.commit()
    assert engine.queue("site") == [1]
    assert engine.queue("hn") == [2]
    assert sorted(engine.queue("hf")) == [1, 2]


def test_a_job_shares_its_budget_and_passes_unused_time_on(monkeypatch):
    got = []
    monkeypatch.setattr(engine, "run", lambda src, budget_s=None, **k: got.append((src, budget_s)) or {"added": 1})
    out = engine.run_job("people.team_pages")
    total = int((engine.BUDGET_S["team"] + engine.BUDGET_S["site"]) * 0.95)
    assert got[0] == ("team", total - engine.BUDGET_S["site"])
    assert got[1][0] == "site" and got[1][1] >= engine.BUDGET_S["site"] - 1     # team used no time: site gets the rest
    assert out["added"] == 2
    assert engine.JOBS["people.socialbios"] == ("yc", "hf", "bsky", "openalex", "formd", "hn")


def test_every_source_has_a_finder():
    for src in engine.SOURCES:
        if src != "github":
            assert callable(engine._source_fn(src))
    assert set(engine.INTERVAL_DAYS) >= set(engine.SOURCES) and set(engine.BUDGET_S) >= set(engine.SOURCES)


def test_people_search_rows_carry_the_source(db):
    engine._log(1, "hf", {"found": 2, "added": 1, "calls": 2}, 1.5)
    with Session(db) as s:
        row = s.query(PeopleSearch).one()
        assert (row.source, row.found, row.added, row.calls) == ("hf", 2, 1, 2)
