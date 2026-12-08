"""2026-12-09: a role abroad is on the Apply list when it has a visa route (jobhunter/visa_route.py) — his answer:
"show unless and untill that country gives sponcership of visa suppose in germany s no visa problem … so show them"."""

from __future__ import annotations

from sqlmodel import Session

from jobhunter import normalize as norm
from jobhunter import today10
from jobhunter import visa_route as vr
from tests.test_p6_today10 import NOW, _company, _job, eng  # noqa: F401 — the fixture

EN = "We hire new graduates to build our Python and TypeScript platform. English is our working language."


def test_a_full_time_role_in_germany_has_a_route():
    r = vr.route("Berlin, Germany", EN, "Software Engineer")
    assert r and r.kind == "open" and r.country == "germany" and "Blue Card" in r.why and r.quote == "Berlin, Germany"


def test_an_internship_in_germany_needs_the_posting_to_offer_sponsorship():
    assert vr.route("Berlin", EN, "AI Engineer intern") is None
    r = vr.route("Berlin", EN + " Visa sponsorship is available for this role.", "AI Engineer intern")
    assert r and r.kind == "posting" and "Visa sponsorship is available" in r.quote


def test_a_us_or_uk_role_has_a_route_only_when_the_posting_offers_one():
    assert vr.route("London, UK", EN, "Software Engineer") is None
    assert vr.route("San Jose", EN, "Software Engineer") is None
    r = vr.route("Sunnyvale, California USA", EN + " Relocation support and visa sponsorship provided.", "Engineer")
    assert r and r.kind == "posting" and "H-1B is a lottery" in r.why


def test_the_posting_can_rule_a_move_out():
    assert vr.route("Munich, Germany", EN + " You must be authorized to work in Germany.", "Engineer") is None
    assert vr.route("Munich, Germany", EN + " We are unable to sponsor visas.", "Engineer") is None
    assert vr.route("Hamburg", EN + " Fluent German (C1) is required.", "Engineer") is None
    assert vr.route("Hamburg", EN + " Fluent German is a plus.", "Engineer")           # nice to have: still a route


def test_a_food_developer_is_not_a_software_role():
    assert not norm.title_relevant("Food Developer (f/m/d)")
    assert norm.title_relevant("Software Developer")


def test_roles_in_germany_are_on_the_list_and_the_uk_one_is_not(eng):  # noqa: F811
    with Session(eng) as s:
        _company(s, 1, "World")
        _job(s, 1, "World", location="Anywhere in the World", salary_max_lpa=None)
        _company(s, 2, "Berlin")
        _job(s, 2, "Berlin", location="Berlin, Germany", description=EN, salary_max_lpa=None)
        _company(s, 3, "London")
        _job(s, 3, "London", location="London, UK", description=EN, salary_max_lpa=None)
        s.commit()
    out = today10.run(now=NOW, recheck=False, link_check=False)
    roles = {r["company"]: r for r in out["roles"]}
    assert sorted(roles) == ["Berlin", "World"]
    assert "relocate: Germany" in roles["Berlin"]["reason"]
    with Session(eng) as s:
        cards = {c["company"]: c for c in today10.listing(s)}
    assert cards["Berlin"]["eligibility"] == "visa_route" and "Berlin, Germany" in cards["Berlin"]["eligibility_why"]
    assert cards["World"]["eligibility"] == "worldwide"


def test_visa_route_off_keeps_the_list_remote_only(eng, monkeypatch):  # noqa: F811
    monkeypatch.setattr(today10, "VISA_ROUTE", False)
    with Session(eng) as s:
        _company(s, 1, "Berlin")
        _job(s, 1, "Berlin", location="Berlin, Germany", description=EN, salary_max_lpa=None)
        s.commit()
    assert today10.run(now=NOW, recheck=False, link_check=False)["roles"] == []


def test_visa_slots_lift_routes_into_a_full_list(eng, monkeypatch):  # noqa: F811
    monkeypatch.setattr(today10, "COUNT", 3)
    monkeypatch.setattr(today10, "VISA_SLOTS", 1)
    with Session(eng) as s:
        for i in range(1, 5):                               # four remote roles that outrank anything abroad
            _company(s, i, f"Remote{i}")
            _job(s, i, f"Remote{i}", location="Anywhere in the World", salary_max_lpa=None)
        for i in (5, 6):
            _company(s, i, f"Berlin{i}", score=1.0)
            _job(s, i, f"Berlin{i}", location="Berlin, Germany", description=EN, salary_max_lpa=None)
        s.commit()
    out = today10.run(now=NOW, recheck=False, link_check=False)
    names = [r["company"] for r in out["roles"]]
    assert len(names) == 3 and sum(n.startswith("Berlin") for n in names) == 1
    assert names[-1].startswith("Berlin")                   # it takes the last place, not the first
