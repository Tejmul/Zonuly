"""Master brief P1 (2026-12-06): a role closes after 2 complete snapshots without it, never on a 429 /
5xx / timeout / 304; it reopens when listed again; a board that moved queues rediscovery; tiers; the
hash short-circuit; the parsers the poll shares with the scrapers."""

from __future__ import annotations

from datetime import datetime, timedelta

import httpx
import pytest
from sqlmodel import Session, SQLModel, create_engine, select

from jobhunter import poller
from jobhunter.db import AtsBoard, Company, Job
from jobhunter.scrapers import ashby, greenhouse
from jobhunter.scrapers.base import RawJob

NOW = datetime(2026, 12, 6, 12, 0)


@pytest.fixture()
def s(tmp_path):
    eng = create_engine(f"sqlite:///{tmp_path / 'p1.db'}")
    SQLModel.metadata.create_all(eng)
    with Session(eng) as session:
        c = Company(name="Acme")
        session.add(c)
        session.commit()
        b = AtsBoard(company_id=c.id, ats="greenhouse", slug="acme", first_seen_at=NOW - timedelta(days=100))
        session.add(b)
        session.commit()
        for i, title in enumerate(["Software Engineer I", "Backend Engineer"], 1):
            session.add(Job(company_id=c.id, company_name="Acme", title=title, url=f"https://x/{i}",
                            source="greenhouse", fingerprint=None))
        session.commit()
        yield session


def _raw(*urls_titles):
    return [RawJob(company_name="Acme", title=t, url=u, source="greenhouse") for u, t in urls_titles]


def _snap(state, jobs=(), **kw):
    return poller.Snapshot(state, jobs=list(jobs), **kw)


def _board(s):
    return s.exec(select(AtsBoard)).one()


def _job(s, url):
    return s.exec(select(Job).where(Job.url == url)).one()


def test_closed_only_after_two_complete_snapshots_without_it(s):
    b = _board(s)
    only_one = _raw(("https://x/1", "Software Engineer I"))
    poller.apply_snapshot(s, b, _snap(poller.COMPLETE, only_one), NOW)
    s.commit()
    assert _job(s, "https://x/2").missing_count == 1 and _job(s, "https://x/2").closed_at is None
    b.id_set_hash = None                           # force a full compare the second time
    poller.apply_snapshot(s, b, _snap(poller.COMPLETE, only_one), NOW + timedelta(hours=3))
    s.commit()
    gone = _job(s, "https://x/2")
    assert gone.closed_at is not None and gone.close_reason == "missing_from_board"
    assert _job(s, "https://x/1").closed_at is None and _job(s, "https://x/1").board_id == b.id


@pytest.mark.parametrize("state,status", [(poller.ERROR, 429), (poller.ERROR, 503), (poller.ERROR, None),
                                          (poller.UNCHANGED, 304)])
def test_a_failed_or_unchanged_read_never_counts_a_miss(s, state, status):
    b = _board(s)
    for _ in range(3):
        poller.apply_snapshot(s, b, _snap(state, http_status=status, why="x"), NOW)
    s.commit()
    assert all(j.missing_count in (None, 0) and j.closed_at is None for j in s.exec(select(Job)).all())


def test_a_role_listed_again_is_reopened(s):
    b = _board(s)
    j = _job(s, "https://x/2")
    j.board_id, j.closed_at, j.close_reason, j.missing_count = b.id, NOW, "missing_from_board", 2
    s.add(j)
    s.commit()
    res = poller.apply_snapshot(s, b, _snap(poller.COMPLETE, _raw(("https://x/2", "Backend Engineer"))), NOW)
    assert res["reopened"] == 1 and j.closed_at is None and j.missing_count == 0


def test_a_role_that_moved_url_on_the_same_board_is_not_closed(s):
    b = _board(s)
    for _ in range(2):
        b.id_set_hash = None
        poller.apply_snapshot(s, b, _snap(poller.COMPLETE, _raw(("https://x/1", "Software Engineer I"),
                                                               ("https://x/99", "Backend Engineer"))), NOW)
    s.commit()
    assert _job(s, "https://x/2").closed_at is None          # same company + title: fingerprint match


def test_an_unchanged_list_is_one_update(s):
    b = _board(s)
    jobs = _raw(("https://x/1", "Software Engineer I"), ("https://x/2", "Backend Engineer"))
    poller.apply_snapshot(s, b, _snap(poller.COMPLETE, jobs), NOW)
    s.commit()
    res = poller.apply_snapshot(s, b, _snap(poller.COMPLETE, jobs), NOW + timedelta(hours=3))
    assert res["state"] == poller.UNCHANGED and res["seen"] == 2
    assert _job(s, "https://x/1").last_seen_at == NOW + timedelta(hours=3)


def test_new_postings_are_handed_back_for_persist(s):
    b = _board(s)
    res = poller.apply_snapshot(s, b, _snap(poller.COMPLETE, _raw(("https://x/1", "Software Engineer I"),
                                                                 ("https://x/3", "ML Engineer"))), NOW)
    assert [j.url for j in res["new"]] == ["https://x/3"] and res["new"][0].company_name == "Acme"


def test_a_live_board_that_404s_has_moved_and_its_roles_stay_open(s):
    b = _board(s)
    b.last_ok_at = NOW - timedelta(days=1)
    res = poller.apply_snapshot(s, b, _snap(poller.GONE, http_status=404), NOW)
    assert res.get("moved") and b.status == "moved" and b.moved_at == NOW
    assert all(j.closed_at is None for j in s.exec(select(Job)).all())


def test_a_board_that_never_answered_becomes_dead(s):
    b = AtsBoard(company_id=None, ats="lever", slug="nobody", first_seen_at=NOW)   # no roles ever read off it
    s.add(b)
    s.commit()
    for _ in range(poller.DEAD_AFTER):
        poller.apply_snapshot(s, b, _snap(poller.GONE, http_status=404), NOW)
    assert b.status == "dead"


def test_closing_a_gone_boards_roles(s):
    b = _board(s)
    for j in s.exec(select(Job)).all():
        j.board_id = b.id
        s.add(j)
    s.commit()
    assert poller.close_board_jobs(s, b, NOW) == 2


# ------------------------------------------------------------------ classify()

def _resp(code, url="https://boards-api.greenhouse.io/v1/boards/acme/jobs"):
    return httpx.Response(code, request=httpx.Request("GET", url))


@pytest.mark.parametrize("code,parsed,want", [
    (200, [], poller.COMPLETE), (200, None, poller.ERROR), (304, None, poller.UNCHANGED),
    (404, None, poller.GONE), (410, None, poller.GONE), (429, None, poller.ERROR), (503, None, poller.ERROR),
    (403, None, poller.ERROR),
])
def test_classify(code, parsed, want):
    assert poller.classify("https://boards-api.greenhouse.io/v1/boards/acme/jobs", _resp(code), parsed) == want


def test_a_redirect_to_the_vendor_is_moved_and_a_timeout_is_an_error():
    r = _resp(200, url="https://www.bamboohr.com/")
    assert poller.classify("https://acme.bamboohr.com/careers/list", r, None) == poller.MOVED
    assert poller.classify("https://acme.bamboohr.com/careers/list", None, None, exc="ReadTimeout") == poller.ERROR


# ------------------------------------------------------------------ tiers

def test_tiers(s):
    b = _board(s)
    j = _job(s, "https://x/1")
    j.board_id, j.fresher, j.last_seen_at = b.id, "fresher", NOW
    s.add(j)
    s.commit()
    assert poller.tier_for(s, b, NOW) == "hot"
    j.fresher = "unknown"
    s.add(j)
    s.commit()
    assert poller.tier_for(s, b, NOW) == "warm"                 # an engineering role, not fresher
    j.closed_at = NOW
    s.add(j)
    s.commit()
    b.eng_job_count = 0
    assert poller.tier_for(s, b, NOW + timedelta(days=90)) == "cold"   # nothing open, nothing seen for 60 days


def test_a_recent_raise_makes_a_board_hot(s):
    b = _board(s)
    c = s.get(Company, b.company_id)
    c.funding_announced = (NOW - timedelta(days=20)).strftime("%Y-%m-%d")
    s.add(c)
    s.commit()
    assert poller.tier_for(s, b, NOW) == "hot"


def test_next_poll_follows_the_tier():
    b = AtsBoard(ats="lever", slug="x", tier="hot")
    poller.schedule_next(b, NOW)
    assert b.next_poll_at == NOW + timedelta(hours=3)
    b.tier = "cold"
    poller.schedule_next(b, NOW)
    assert b.next_poll_at == NOW + timedelta(days=7)


# ------------------------------------------------------------------ the shared parsers

def test_greenhouse_list_and_pay_transparency():
    jobs = greenhouse.parse_board({"jobs": [{"id": 7, "title": "SWE I", "absolute_url": "https://g/7",
                                             "first_published": "2026-12-01T00:00:00Z",
                                             "pay_input_ranges": [{"min_cents": 9000000, "max_cents": 12000000,
                                                                   "currency_type": "USD"}]}]}, "acme")
    assert jobs[0].salary_raw == "USD 90000-120000" and jobs[0].extra["ats_id"] == "7"
    assert jobs[0].description is None and jobs[0].extra["posted_at_source"] == "board"
    assert greenhouse.parse_board({"error": "x"}, "acme") is None


def test_ashby_drops_unlisted_postings():
    data = {"jobs": [{"title": "A", "jobUrl": "https://a/1", "isListed": False},
                     {"title": "B", "jobUrl": "https://a/2", "isListed": True}]}
    assert [j.title for j in ashby.parse_board(data, "acme")] == ["B"]


def test_a_role_already_missing_closes_when_the_same_list_comes_back(s):
    """The hash short-circuit must not freeze a miss at 1: an unchanged complete list without the role
    is its second miss. A 304 never is."""
    b = _board(s)
    only_one = _raw(("https://x/1", "Software Engineer I"))
    poller.apply_snapshot(s, b, _snap(poller.COMPLETE, only_one), NOW)
    s.commit()
    poller.apply_snapshot(s, b, _snap(poller.UNCHANGED, http_status=304), NOW + timedelta(hours=1))
    s.commit()
    assert _job(s, "https://x/2").closed_at is None and _job(s, "https://x/2").missing_count == 1
    res = poller.apply_snapshot(s, b, _snap(poller.COMPLETE, only_one), NOW + timedelta(hours=3))
    s.commit()
    assert res["state"] == poller.UNCHANGED and res["closed"] == 1
    assert _job(s, "https://x/2").close_reason == "missing_from_board" and _job(s, "https://x/1").closed_at is None


def test_a_404_board_whose_roles_we_stored_has_moved_not_died(s):
    b = _board(s)                               # Acme has two greenhouse-sourced roles in the fixture
    res = poller.apply_snapshot(s, b, _snap(poller.GONE, http_status=404), NOW)
    assert res.get("moved") and b.status == "moved"


def test_a_board_with_a_role_waiting_on_its_second_miss_is_read_in_full():
    import asyncio

    seen = {}

    class T(httpx.AsyncBaseTransport):
        async def handle_async_request(self, request):
            seen.update(request.headers)
            return httpx.Response(304, request=request)

    b = AtsBoard(ats="lever", slug="acme", etag='"abc"')

    async def go(conditional):
        async with httpx.AsyncClient(transport=T()) as http:
            return await poller.read(http, b, "Acme", conditional=conditional)

    assert asyncio.run(go(True)).state == poller.UNCHANGED and seen.get("if-none-match") == '"abc"'
    seen.clear()
    asyncio.run(go(False))
    assert "if-none-match" not in seen


def test_a_scheduled_poll_takes_the_boards_that_fall_due_while_it_runs(s, monkeypatch):
    """2026-12-10: poll.warm starts at 01:00 IST; a board it read at 01:12 came due at 01:12 the next night — after
    that run had started — so it waited 48 h (3,773 of 5,215 BambooHR boards overdue). Each timetable run now also
    takes what falls due within its own budget; the overdue ones still go first."""
    b = _board(s)
    b.tier, b.next_poll_at = "warm", NOW + timedelta(minutes=12)
    s.add(b)
    s.commit()
    assert poller.due(s, ["warm"], NOW) == []
    assert poller.due(s, ["warm"], NOW + timedelta(seconds=5400)) == [b.id]

    seen = {}
    monkeypatch.setattr(poller, "poll", lambda tiers, **kw: seen.setdefault(tuple(tiers), kw))
    poller.poll_hot()
    poller.poll_warm()
    poller.poll_cold()
    for tiers in (("hot",), ("warm", "hot"), ("cold",)):
        assert seen[tiers]["ahead_s"] == seen[tiers]["budget_s"] > 0

    from jobhunter import tick

    monkeypatch.setattr(tick, "board_refresh", lambda: {})
    seen.clear()
    tick.nightly_refresh()
    assert seen[("warm", "hot")]["ahead_s"] >= seen[("warm", "hot")]["budget_s"]
