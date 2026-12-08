"""2026-12-08: Refresh on the Apply page changes the roles and pushes the list to GitHub (today10.refresh,
jobhunter/apply_publish.py); the public instance reads the pushed list when it is newer than its snapshot."""

from __future__ import annotations

import json
import subprocess
from datetime import timedelta

import pytest
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient
from sqlmodel import Session, select

from jobhunter import access, apply_publish, snapshot_cache, today10
from jobhunter.db import Application, ApplicationEvent
from tests.test_p6_today10 import NOW, _seed, eng  # noqa: F401 — the fixture


@pytest.fixture()
def pub(eng, monkeypatch, tmp_path):  # noqa: F811
    monkeypatch.setattr(apply_publish, "get_session", lambda: Session(eng))
    monkeypatch.setattr(apply_publish, "init_db", lambda: None)
    monkeypatch.setattr(apply_publish, "PATH", tmp_path / "public" / "apply.json")
    return eng


def _live(e):
    with Session(e) as s:
        return sorted(a.job_id for a in s.exec(select(Application).where(Application.status == "suggested")))


# ------------------------------------------------------------------ refresh

def test_refresh_puts_new_roles_in_place_of_the_untouched_ones(eng):  # noqa: F811
    _seed(eng, 8)
    today10.COUNT, old_count = 3, today10.COUNT
    try:
        today10.run(now=NOW, recheck=False, link_check=False)
        first = _live(eng)
        with Session(eng) as s:
            marked = s.exec(select(Application).where(Application.rank == 1)).one().id
        today10.mark(marked, "applied")
        out = today10.refresh(now=NOW + timedelta(hours=1), link_check=False)
        assert out["refreshed_away"] == 2 and out["picked"] == 3        # a full new set, whatever was marked
        second = _live(eng)
        assert len(second) == 3 and not set(first) & set(second)
        with Session(eng) as s:
            assert s.get(Application, marked).status == "applied"         # what he did stays
            closed = s.exec(select(Application).where(Application.status == "closed")).all()
            assert len(closed) == 2 and all(today10._refreshed(a) for a in closed)
            ev = s.exec(select(ApplicationEvent).where(ApplicationEvent.note == today10.REFRESHED)).all()
            assert len(ev) == 2                                           # an event each, nothing deleted
            day = today10.listing(s, day="2026-12-06")
            assert len(day) == 4 and today10.REFRESHED not in {c["notes"] for c in day}
    finally:
        today10.COUNT = old_count


def test_refresh_keeps_the_list_when_nothing_else_is_waiting(eng):  # noqa: F811
    _seed(eng, 2)
    today10.run(now=NOW, recheck=False, link_check=False)
    out = today10.refresh(now=NOW + timedelta(hours=1), link_check=False)
    assert out["picked"] == 0 and out["refreshed_away"] == 0
    assert len(_live(eng)) == 2


def test_a_refreshed_away_role_rests_then_may_return_but_a_rolled_off_one_never(eng):  # noqa: F811
    _seed(eng, 2)
    today10.COUNT, old_count = 1, today10.COUNT
    try:
        today10.run(now=NOW, recheck=False, link_check=False)
        [first] = _live(eng)
        today10.refresh(now=NOW + timedelta(hours=1), link_check=False)
        assert _live(eng) != [first]
        with Session(eng) as s:
            rows = s.exec(select(Application)).all()
            assert today10._free(next(a for a in rows if a.job_id == first), NOW + timedelta(days=1)) is False
            assert today10._free(next(a for a in rows if a.job_id == first), NOW + timedelta(days=4)) is True
            # offered again after the rest, then rolled off: the last note decides — closed for good
            a = next(a for a in rows if a.job_id == first)
            today10._set(s, a, "suggested", by="system", note="offered again")
            today10._set(s, a, "closed", by="system", note="rolled off: not applied within 3 days")
            s.commit()
            assert not today10._free(a, NOW + timedelta(days=30))
    finally:
        today10.COUNT = old_count


def test_two_refreshes_at_once_do_not_overlap(eng):  # noqa: F811
    assert today10._refresh_lock.acquire(blocking=False)
    try:
        assert today10.refresh(now=NOW, link_check=False)["busy"] is True
    finally:
        today10._refresh_lock.release()


# ------------------------------------------------------------------ the published list

def test_the_payload_carries_no_notes_and_marks_replaced_rows(pub):
    _seed(pub, 4)
    today10.COUNT, old_count = 2, today10.COUNT
    try:
        today10.run(now=NOW, recheck=False, link_check=False)
        today10.refresh(now=NOW + timedelta(hours=1), link_check=False)
    finally:
        today10.COUNT = old_count
    data = apply_publish.payload(NOW + timedelta(hours=1))
    assert apply_publish.valid(data) and len(data["cards"]) == 4
    assert all("notes" not in c for c in data["cards"])
    assert sum(c["replaced"] for c in data["cards"]) == 2
    assert data["published_at"] == "2026-12-06T03:00:00+00:00" and data["counts"]["suggested"] == 2


def test_listing_from_the_published_list_matches_the_database(pub):
    _seed(pub, 4)
    today10.COUNT, old_count = 2, today10.COUNT
    try:
        today10.run(now=NOW, recheck=False, link_check=False)
        today10.refresh(now=NOW + timedelta(hours=1), link_check=False)
    finally:
        today10.COUNT = old_count
    data = json.loads(json.dumps(apply_publish.payload(NOW)))
    with Session(pub) as s:
        for kw in ({}, {"day": "2026-12-06"}, {"statuses": ("closed",)}, {"day": "2026-12-06", "statuses": ("closed",)}):
            want = [c["id"] for c in today10.listing(s, **kw)]
            got = [c["id"] for c in apply_publish.listing_from(data, **kw)]
            assert got == want, kw


def test_publish_writes_the_file_and_uploads_it(pub, monkeypatch):
    _seed(pub, 1)
    today10.run(now=NOW, recheck=False, link_check=False)
    calls = []

    def fake(args, timeout=60):
        calls.append(args[1:3])
        code = 1 if args[1:3] == ["release", "view"] else 0           # no release yet: it is made
        return subprocess.CompletedProcess(args, code, "", "")

    monkeypatch.setattr(apply_publish, "_gh", lambda: "gh")
    monkeypatch.setattr(apply_publish, "_run", fake)
    out = apply_publish.publish(NOW)
    assert out["pushed"] is True and out["cards"] == 1
    assert calls == [["release", "view"], ["release", "create"], ["release", "upload"]]
    assert json.loads(apply_publish.PATH.read_text())["cards"][0]["status"] == "suggested"


def test_a_failed_push_is_reported_not_raised(pub, monkeypatch):
    monkeypatch.setattr(apply_publish, "_gh", lambda: "gh")
    monkeypatch.setattr(apply_publish, "_run",
                        lambda args, timeout=60: subprocess.CompletedProcess(args, 1, "", "HTTP 401"))
    out = apply_publish.publish(NOW)
    assert out["pushed"] is False and "401" in out["error"]


def test_never_published_from_the_public_instance(monkeypatch):
    monkeypatch.setattr(access, "PUBLIC", True)
    assert apply_publish.publish()["pushed"] is False
    from jobhunter import api

    with pytest.raises(HTTPException) as e:
        api.apply_refresh()
    assert e.value.status_code == 403


def test_the_public_instance_uses_the_pushed_list_only_when_newer_than_its_snapshot():
    data = {"version": 1, "published_at": "2026-12-08T05:00:00+00:00", "cards": [], "counts": {}}
    assert apply_publish.newer_than_snapshot(data, {"built_at": "2026-12-07T10:27:00+00:00"})
    assert not apply_publish.newer_than_snapshot(data, {"built_at": "2026-12-08T06:00:00+00:00"})
    assert apply_publish.newer_than_snapshot(data, None)
    assert not apply_publish.newer_than_snapshot({"version": 1}, None)


def test_public_apply_list_serves_the_pushed_cards(monkeypatch):
    from jobhunter import api

    card = {"id": 7, "status": "suggested", "day": "2026-12-08", "rank": 1, "company": "Acme", "replaced": False}
    data = {"version": 1, "published_at": "2026-12-08T05:00:00+00:00", "cards": [card],
            "counts": {"suggested": 1}}
    monkeypatch.setattr(apply_publish, "published_for_public", lambda: data)
    out = api.apply_list(day=None, status=None, limit=50)
    assert [c["id"] for c in out["cards"]] == [7] and out["counts"] == {"suggested": 1}
    assert "replaced" not in out["cards"][0]


def test_live_reads_expire_in_the_public_cache(monkeypatch):
    monkeypatch.setattr(access, "PUBLIC", True)
    app = FastAPI()
    n = {"apply": 0}

    @app.get("/api/apply")
    def apply():
        n["apply"] += 1
        return {"n": n["apply"]}

    app.add_middleware(snapshot_cache.SnapshotCache)
    client = TestClient(app)
    assert client.get("/api/apply").json() == {"n": 1}
    second = client.get("/api/apply")
    assert second.json() == {"n": 1} and "s-maxage=60" in second.headers["cache-control"]
    clock = [snapshot_cache.time.monotonic() + 61]
    monkeypatch.setattr(snapshot_cache.time, "monotonic", lambda: clock[0])
    assert client.get("/api/apply").json() == {"n": 2}


def test_gh_runs_on_his_sign_in_not_the_scrapers_token(monkeypatch):
    monkeypatch.setenv("GITHUB_TOKEN", "scraper")
    monkeypatch.setenv("GH_TOKEN", "scraper")
    seen = {}
    monkeypatch.setattr(subprocess, "run", lambda args, **kw: seen.update(kw) or subprocess.CompletedProcess(args, 0))
    apply_publish._run(["gh", "release", "view"])
    assert "GITHUB_TOKEN" not in seen["env"] and "GH_TOKEN" not in seen["env"] and "PATH" in seen["env"]


def test_fetch_busts_the_edge_cache_and_keeps_the_last_good_copy(monkeypatch):
    good = {"version": 1, "published_at": "2026-12-08T05:00:00+00:00", "cards": [], "counts": {}}
    seen = []

    class R:
        def __init__(self, code, body):
            self.status_code, self._body = code, body

        def json(self):
            return self._body

    replies = [R(200, good), R(404, None)]
    monkeypatch.setattr(apply_publish.httpx, "get", lambda u, **kw: seen.append(kw["params"]) or replies.pop(0))
    monkeypatch.setattr(apply_publish, "_cache", {"at": 0.0, "data": None})
    assert apply_publish.fetch(force=True) == good and "v" in seen[0]
    assert apply_publish.fetch(force=True) == good                      # a 404 blip keeps the last copy
    assert apply_publish.fetch() == good and len(seen) == 2             # cached: no third request


# ------------------------------------------------------------------ 2026-12-08: remote only, the stipend bar

def test_an_office_job_in_india_is_not_on_the_remote_list(eng):  # noqa: F811
    from tests.test_p6_today10 import _company, _job
    with Session(eng) as s:
        _company(s, 1, "Office")
        _job(s, 1, "Office", location="Bengaluru, Karnataka, India")
        _company(s, 2, "Home")
        _job(s, 2, "Home", location="Remote - India")
        _company(s, 3, "World")
        _job(s, 3, "World", location="Anywhere in the World", salary_max_lpa=None)
        s.commit()
    out = today10.run(now=NOW, recheck=False, link_check=False)
    assert sorted(r["company"] for r in out["roles"]) == ["Home", "World"]
    assert out["skipped"]["not remote"] == 1


def test_a_low_rupee_stipend_is_refused_even_without_the_word_stipend(eng):  # noqa: F811
    from tests.test_p6_today10 import _company, _job
    with Session(eng) as s:
        _company(s, 1, "Five")
        _job(s, 1, "Five", title="Software Developer Intern", salary_max_lpa=None,
             description="We hire new graduates. Pay: ₹5,000.00 - ₹10,000.00 per month. Python.")
        _company(s, 2, "Stored")
        _job(s, 2, "Stored", title="Frontend Developer Intern", salary_max_lpa=None, stipend_inr_month=7500)
        _company(s, 3, "Good")
        _job(s, 3, "Good", title="Backend Intern", salary_max_lpa=None,
             description="We hire new graduates. Stipend: ₹60,000 per month. Python.")
        s.commit()
    out = today10.run(now=NOW, recheck=False, link_check=False)
    assert [r["company"] for r in out["roles"]] == ["Good"]
    assert out["skipped"]["stipend"] == 2


def test_live_cards_that_fail_the_rules_now_are_dropped_and_the_list_topped_up(eng, monkeypatch):  # noqa: F811
    from tests.test_p6_today10 import _company, _job
    with Session(eng) as s:
        _company(s, 1, "Office")
        _job(s, 1, "Office", location="Hyderabad")
        s.commit()
    monkeypatch.setattr(today10, "REMOTE_ONLY", False)
    today10.run(now=NOW, recheck=False, link_check=False)
    with Session(eng) as s:
        _company(s, 2, "Home")
        _job(s, 2, "Home", location="Remote - India")
        s.commit()
    monkeypatch.setattr(today10, "REMOTE_ONLY", True)
    out = today10.run(now=NOW + timedelta(hours=1), recheck=False, link_check=False)
    assert out["dropped"] == 1 and [r["company"] for r in out["roles"]] == ["Home"]
    with Session(eng) as s:
        office = s.exec(select(Application).where(Application.company_id == 1)).one()
        assert office.status == "closed" and "not remote" in office.notes and today10._dropped(office)
        assert not today10._free(office, NOW + timedelta(days=30))


def test_remote_within_the_uk_is_not_worldwide():
    from jobhunter import remote_policy as rp
    pol = rp.classify("London or remote within the UK", "A global fintech serving customers globally.")
    assert pol.label == rp.REGION_LOCKED
    assert rp.classify("Remote - India", "").label == rp.INDIA_EXPLICIT
    assert rp.is_remote("Remote - India", "") and not rp.is_remote("Bengaluru, India", "")


def test_global_remote_leads_remote_india(eng):  # noqa: F811
    from tests.test_p6_today10 import _company, _job
    with Session(eng) as s:
        _company(s, 1, "IndiaRemote")
        _job(s, 1, "IndiaRemote", location="Remote - India", salary_max_lpa=None)
        _company(s, 2, "World")
        _job(s, 2, "World", location="Anywhere in the World", salary_max_lpa=None)
        s.commit()
    out = today10.run(now=NOW, recheck=False, link_check=False)
    assert [r["company"] for r in out["roles"]] == ["World", "IndiaRemote"]


def test_a_perk_available_anywhere_is_not_a_worldwide_role():
    from jobhunter import remote_policy as rp
    perk = "Employee discounts – discounts you can access anywhere, anytime for all major shops."
    assert rp.classify("Oxford / London / Manchester / Remote", perk).label != rp.WORLDWIDE
    assert rp.classify("Remote", "Fully remote: we hire from anywhere in the world.").label == rp.WORLDWIDE
