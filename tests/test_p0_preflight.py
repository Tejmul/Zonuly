"""Master brief P0 (2026-12-06): politeness in the shared client, the timetable's alignment rules,
the nightly backup's retention, the description storage gate, and the source switches."""

from __future__ import annotations

import asyncio
from datetime import datetime

import httpx
import pytest
from sqlmodel import Session, SQLModel, create_engine, select

from jobhunter import backup, schedule
from jobhunter.db import Job
from jobhunter.scrapers import base, careers_ats


# ------------------------------------------------------------------ the polite client

class _Fake(httpx.AsyncBaseTransport):
    """Answers from a script of status codes, counting requests in flight per host."""

    def __init__(self, codes, *, delay=0.0, headers=None):
        self.codes, self.delay, self.headers = list(codes), delay, headers or {}
        self.calls = 0
        self.in_flight = 0
        self.peak = 0

    async def handle_async_request(self, request):
        self.calls += 1
        self.in_flight += 1
        self.peak = max(self.peak, self.in_flight)
        await asyncio.sleep(self.delay)
        self.in_flight -= 1
        code = self.codes.pop(0) if self.codes else 200
        return httpx.Response(code, headers=self.headers, request=request)


def _get(transport, n=1, url="https://boards-api.greenhouse.io/v1/boards/x/jobs"):
    async def go():
        async with httpx.AsyncClient(transport=transport) as c:
            return await asyncio.gather(*(c.get(url) for _ in range(n)))
    return asyncio.run(go())


def test_at_most_n_requests_in_flight_per_host():
    fake = _Fake([], delay=0.02)
    _get(base.PoliteTransport(fake, per_host=2, overrides={}, base_delay=0), n=8)
    assert fake.calls == 8 and fake.peak == 2


def test_a_host_can_be_held_to_one():
    fake = _Fake([], delay=0.01)
    _get(base.PoliteTransport(fake, per_host=4, overrides={"jobs.workable.com": 1}, base_delay=0), n=5,
         url="https://jobs.workable.com/api/v1/jobs")
    assert fake.peak == 1


def test_429_and_5xx_are_retried_then_succeed():
    fake = _Fake([429, 503, 200])
    (r,) = _get(base.PoliteTransport(fake, retries=2, overrides={}, base_delay=0))
    assert r.status_code == 200 and fake.calls == 3


def test_retries_stop_and_the_failure_is_returned():
    fake = _Fake([502, 502, 502, 502])
    (r,) = _get(base.PoliteTransport(fake, retries=2, overrides={}, base_delay=0))
    assert r.status_code == 502 and fake.calls == 3


def test_a_long_retry_after_is_not_waited_for(monkeypatch):
    monkeypatch.setattr(base, "MAX_RETRY_AFTER_S", 60)
    fake = _Fake([429, 200], headers={"Retry-After": "3600"})
    (r,) = _get(base.PoliteTransport(fake, retries=2, overrides={}, base_delay=0))
    assert r.status_code == 429 and fake.calls == 1


def test_a_404_is_never_retried():
    fake = _Fake([404, 200])
    (r,) = _get(base.PoliteTransport(fake, retries=2, overrides={}, base_delay=0))
    assert r.status_code == 404 and fake.calls == 1


def test_the_client_identifies_itself():
    assert "ZoNuLy" in base.HEADERS["User-Agent"]


# ------------------------------------------------------------------ the timetable

def test_intervals_from_the_spec():
    assert schedule.interval_seconds("x", {"minutes": [5, 35]}) == 1800
    assert schedule.interval_seconds("x", {"every_hours": 3, "minute": 45}) == 10800
    assert schedule.interval_seconds("x", {"at": "06:00"}) == 86400
    assert schedule.interval_seconds("x", {"at": "03:00", "weekday": 0}) == 7 * 86400


def test_ist_times_convert_to_the_machine_zone():
    # Sunday 03:00 IST is Saturday 21:30 UTC
    assert schedule.calendar({"at": "03:00", "weekday": 0}, shift_min=-330) == [{"Hour": 21, "Minute": 30, "Weekday": 6}]
    assert schedule.calendar({"minutes": [5, 35]}, shift_min=-330) == [{"Minute": 35}, {"Minute": 5}]
    assert schedule.calendar({"every_hours": 12, "minute": 15}) == [{"Hour": 0, "Minute": 15}, {"Hour": 12, "Minute": 15}]


def test_the_live_timetable_is_aligned():
    assert schedule.check(loaded={}) == []


def test_a_budget_over_four_fifths_of_the_interval_is_a_problem(monkeypatch):
    monkeypatch.setattr(schedule, "JOBS", {"tick.free": {"label": "a", "minutes": [5, 15, 25, 35, 45, 55],
                                                         "budget_seconds": 1200, "enabled": True}})
    probs = schedule.check(loaded={})
    assert any("0.8" in p["problem"] for p in probs)


def test_two_jobs_on_one_minute_and_a_stray_agent_are_problems(monkeypatch):
    monkeypatch.setattr(schedule, "JOBS", {"a": {"label": "com.zonuly.a", "minutes": [5], "enabled": True},
                                           "b": {"label": "com.zonuly.b", "minutes": [5], "enabled": True}})
    probs = schedule.check(loaded={"com.zonuly.a": "-", "com.zonuly.apify": "-", "com.zonuly.awake": "982"})
    text = " ".join(p["problem"] for p in probs)
    assert "same minute" in text
    assert any(p["job"] == "com.zonuly.apify" for p in probs)          # a paid job loaded = flagged
    assert not any(p["job"] == "com.zonuly.awake" for p in probs)      # always_loaded


def test_paid_jobs_and_sending_are_not_in_the_timetable():
    labels = {j.get("label") for j in schedule.JOBS.values()}
    assert not labels & {"com.zonuly.apify", "com.zonuly.tick.paid", "com.zonuly.tick.send", "com.zonuly.shortlist"}


# ------------------------------------------------------------------ the backup's retention

def test_retention_keeps_newest_three_and_one_a_week_for_four_weeks():
    now = datetime(2026, 12, 31, 12, 0)
    names = [f"jobhunter-daily-202612{d:02d}-0030.db.zst" for d in range(1, 31)]
    keep = backup.to_keep(names + ["jobhunter-before-wp2-observability-20261206-0313.db"], now, newest=3, weeks=4)
    assert {"jobhunter-daily-20261230-0030.db.zst", "jobhunter-daily-20261229-0030.db.zst",
            "jobhunter-daily-20261228-0030.db.zst"} <= keep
    assert len(keep) <= 3 + 5 and "jobhunter-daily-20261201-0030.db.zst" not in keep
    assert not any(n.startswith("jobhunter-before") for n in keep)      # never considered at all


def test_rotation_never_touches_a_hand_made_backup(tmp_path):
    (tmp_path / "jobhunter-before-x.db").write_text("x")
    for d in range(1, 12):
        (tmp_path / f"jobhunter-daily-202611{d:02d}-0030.db.zst").write_text("x")
    gone = backup.rotate(tmp_path, datetime(2026, 12, 31))
    assert (tmp_path / "jobhunter-before-x.db").exists()
    assert gone and all(n.startswith("jobhunter-daily-") for n in gone)
    assert len(list(tmp_path.glob("jobhunter-daily-*"))) == backup.KEEP_NEWEST


def test_the_default_keeps_exactly_one():
    """2026-12-06, Tejmul: one database backup."""
    names = [f"jobhunter-daily-202612{d:02d}-0030.db.zst" for d in range(1, 8)]
    assert backup.to_keep(names, datetime(2026, 12, 8)) == {"jobhunter-daily-20261207-0030.db.zst"}


# ------------------------------------------------------------------ the description storage gate

@pytest.fixture()
def session(tmp_path):
    eng = create_engine(f"sqlite:///{tmp_path / 'g.db'}")
    SQLModel.metadata.create_all(eng)
    with Session(eng) as s:
        yield s


def test_a_senior_or_non_software_role_keeps_only_a_hash(session):
    text = "We need 8+ years of distributed systems experience. " * 5
    session.add(Job(company_name="Acme", title="Staff Software Engineer", url="u1", source="lever", description=text))
    session.add(Job(company_name="Acme", title="Account Executive", url="u2", source="lever", description="Sell."))
    session.add(Job(company_name="Acme", title="Software Engineer I", url="u3", source="lever",
                    description="New grads welcome. 0-1 years."))
    session.commit()
    staff, sales, sde = (session.exec(select(Job).where(Job.url == u)).one() for u in ("u1", "u2", "u3"))
    assert staff.description is None and len(staff.description_hash) == 16 and staff.fresher == "not_fresher"
    assert sales.description is None and sales.description_hash
    assert sde.description and sde.description_hash is None


def test_a_stored_description_is_never_removed_on_update(session):
    session.add(Job(company_name="Acme", title="Software Engineer I", url="u1", source="lever",
                    description="New grads welcome."))
    session.commit()
    job = session.exec(select(Job)).one()
    job.title = "Senior Software Engineer"       # becomes not_fresher on update
    session.add(job)
    session.commit()
    assert job.description == "New grads welcome."


# ------------------------------------------------------------------ the source switches

def test_smartrecruiters_is_not_read():
    assert "smartrecruiters" not in careers_ats.API_FETCHERS
    assert "smartrecruiters" not in careers_ats.BOARD_PAGES


def test_paid_steps_and_reacher_are_off_in_the_tick():
    from jobhunter import tick

    assert tick.PAID_STEPS is False and tick.PROVE_ADDRESSES is False
    assert tick.BUDGET_S <= 0.8 * schedule.interval_seconds("tick.free")


# ------------------------------------------------------------------ scheduled jobs and their locks

def test_the_full_board_refresh_is_not_in_the_free_tick():
    """2026-12-06 (P0.6): the first hand run of tick.free ran its daily refresh for over 10 min on a 5-min budget."""
    from jobhunter import tick

    assert tick.FULL_SCRAPE_IN_TICK is False
    assert schedule.RUNNERS["poll.warm"] == "jobhunter.tick:nightly_refresh" and schedule.JOBS["poll.warm"]["enabled"]


def test_a_job_whose_lock_is_held_is_skipped(tmp_path, monkeypatch):
    import fcntl

    import types

    calls = []
    fake = types.ModuleType("_p0_fake_runner")
    fake.go = lambda: calls.append(1) or {"new": 1}
    monkeypatch.setitem(__import__("sys").modules, "_p0_fake_runner", fake)
    monkeypatch.setattr(schedule, "ROOT", tmp_path)
    monkeypatch.setattr(schedule, "JOBS", {"x": {"lock": "data/x.lock"}})
    monkeypatch.setattr(schedule, "RUNNERS", {"x": "_p0_fake_runner:go"})
    (tmp_path / "data").mkdir()
    with open(tmp_path / "data" / "x.lock", "a") as held:
        fcntl.flock(held, fcntl.LOCK_EX | fcntl.LOCK_NB)
        assert "skipped" in schedule.run_job("x") and calls == []
    assert schedule.run_job("x") == {"new": 1} and calls == [1]


def test_two_jobs_on_one_lock_must_not_overlap(monkeypatch):
    """P1: poll.cold at the brief's Sunday 03:00 lands inside the 02:45 poll.hot run (same lock)."""
    import copy

    jobs = copy.deepcopy(schedule.JOBS)
    jobs["poll.cold"]["at"] = "03:00"
    monkeypatch.setattr(schedule, "JOBS", jobs)
    assert any("overlap" in p["problem"] for p in schedule._lock_overlaps())


def test_no_paid_backend_is_reachable_without_his_ok(monkeypatch):
    """Checkpoint A: a key in .env is not permission. Exa API, scrape.do, Hunter and Apify all refuse."""
    from jobhunter.actors import apify_source
    from jobhunter.contacts import hunter
    from jobhunter.research import backends, web

    monkeypatch.setattr(backends, "has_secret", lambda name: True)
    assert backends.paid_allowed() is False
    assert not {"exa-api", "scrapedo"} & set(backends.candidates("web_search") + backends.candidates("page_read"))
    monkeypatch.setattr(web.httpx, "get", lambda *a, **k: pytest.fail("no paid request"))
    monkeypatch.setattr(web.httpx, "post", lambda *a, **k: pytest.fail("no paid request"))
    assert web._exa_api_search("q", 5, 10) == []
    assert web._read_scrapedo("https://x", 10) == (None, None)
    assert web.fetch_html_scrapedo("https://x") is None
    monkeypatch.setattr(hunter, "API_KEY", "k")
    assert hunter.available() is False
    assert "paid calls are off" in apify_source.run_actor("a", {}, per_item=0.01, start_fee=0, max_items=1)["error"]
