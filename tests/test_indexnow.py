"""2026-12-12 (his ask "Add IndexNow support"): new and closed public roles are submitted to IndexNow after each tick,
with their browse pages and /jobs, in batches of at most 10,000; a failure never breaks the tick."""

from __future__ import annotations

from datetime import datetime, timedelta

import httpx
import pytest
from sqlalchemy.pool import StaticPool
from sqlmodel import Session, SQLModel, create_engine

from jobhunter import fresh_publish, indexnow, public_jobs as pj
from jobhunter.db import Company, Job, get_setting, set_setting

TEXT = "We build payments infrastructure. You will write Go and Python services, own them in production. " * 4
KEY = "0123456789abcdef0123456789abcdef"
NOW = datetime(2026, 12, 12, 12, 0)


class _Resp:
    def __init__(self, code):
        self.status_code, self.text = code, ""


@pytest.fixture()
def posts(monkeypatch):
    sent: list = []

    def post(url, json=None, **kw):
        sent.append((url, json))
        return _Resp(200)

    monkeypatch.setenv("INDEXNOW_KEY", KEY)
    monkeypatch.setattr(indexnow.httpx, "post", post)
    return sent


@pytest.fixture()
def eng(monkeypatch):
    e = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    SQLModel.metadata.create_all(e)
    monkeypatch.setattr(indexnow, "get_session", lambda: Session(e))
    monkeypatch.setattr(pj, "get_session", lambda: Session(e))
    with Session(e) as s:
        s.add(Company(id=1, name="Acme Pay"))
        for r in [
            dict(id=1, title="Backend Engineer", location="Remote - India", first_seen_at=NOW - timedelta(hours=2)),
            dict(id=2, title="Senior Staff Engineer", location="Remote - India", is_senior=True,
                 first_seen_at=NOW - timedelta(hours=2)),
            dict(id=3, title="Frontend Engineer", location="Bengaluru, India", first_seen_at=NOW - timedelta(days=9),
                 closed_at=NOW - timedelta(hours=2)),
            dict(id=4, title="Data Engineer", location="Hyderabad, India", first_seen_at=NOW - timedelta(minutes=5)),
            dict(id=5, title="Old Engineer", location="Bengaluru, India", first_seen_at=NOW - timedelta(days=3)),
        ]:
            s.add(Job(**({"company_id": 1, "company_name": "Acme Pay", "url": f"https://jobs.example/{r['id']}",
                          "source": "greenhouse", "description": TEXT, "fingerprint": f"f{r['id']}"} | r)))
        s.commit()
    return e


def test_a_post_carries_host_key_and_key_location_and_batches_at_10000(posts):
    out = indexnow.submit([f"https://zonuly.tejmul.in/jobs/{i}" for i in range(25_000)])
    assert out == {"submitted": 25_000, "urls": 25_000, "status": [200, 200, 200]}
    assert [len(b["urlList"]) for _, b in posts] == [10_000, 10_000, 5_000]
    url, body = posts[0]
    assert url == "https://api.indexnow.org/indexnow"
    assert body["host"] == "zonuly.tejmul.in" and body["key"] == KEY
    assert body["keyLocation"] == f"https://zonuly.tejmul.in/{KEY}.txt"


def test_a_failure_is_logged_and_returned_never_raised(monkeypatch):
    monkeypatch.setenv("INDEXNOW_KEY", KEY)

    def boom(*a, **kw):
        raise httpx.ConnectError("down")

    monkeypatch.setattr(indexnow.httpx, "post", boom)
    out = indexnow.submit(["https://zonuly.tejmul.in/jobs"])
    assert out["submitted"] == 0 and out["failed"] == 1 and "ConnectError" in out["status"][0]
    monkeypatch.setattr(indexnow.httpx, "post", lambda *a, **kw: _Resp(403))
    assert indexnow.submit(["https://zonuly.tejmul.in/jobs"])["status"] == [403]


def test_the_key_is_read_through_secret_so_dotenv_counts(monkeypatch):
    import jobhunter

    monkeypatch.delenv("INDEXNOW_KEY", raising=False)
    monkeypatch.setattr(jobhunter, "secret", lambda *names: KEY if names == ("INDEXNOW_KEY",) else "")
    assert indexnow.key() == KEY


def test_no_key_means_nothing_is_sent(monkeypatch, posts):
    import jobhunter

    monkeypatch.setattr(jobhunter, "_DOTENV_LOADED", True)      # the real .env must not refill it
    monkeypatch.delenv("INDEXNOW_KEY")
    assert indexnow.submit(["https://zonuly.tejmul.in/jobs"])["skipped"] == "INDEXNOW_KEY is not set"
    assert posts == []


def test_changes_are_added_and_closed_roles_with_their_browse_pages_and_jobs(eng):
    ch = indexnow.changes(NOW - timedelta(hours=3), NOW - timedelta(hours=1))
    assert (ch["added"], ch["closed"]) == (1, 1)          # the senior role never had a page; job 4 is too new
    u = ch["urls"]
    assert "https://zonuly.tejmul.in/jobs/1-backend-engineer-at-acme-pay" in u
    assert "https://zonuly.tejmul.in/jobs/3-frontend-engineer-at-acme-pay" in u
    assert "https://zonuly.tejmul.in/jobs/remote-jobs-india" in u
    assert "https://zonuly.tejmul.in/jobs/frontend-developer-jobs" in u
    assert "https://zonuly.tejmul.in/jobs" in u
    assert not any("/jobs/2-" in x or "/jobs/4-" in x or "/jobs/5-" in x for x in u)


def _pushed(e, when: datetime):
    with Session(e) as s:
        set_setting(s, fresh_publish.PUSHED_AT_KEY, when.isoformat() + "+00:00")


def test_the_tick_submits_only_what_a_settled_push_carried_and_each_window_once(eng, posts):
    with Session(eng) as s:
        set_setting(s, indexnow.THROUGH_KEY, (NOW - timedelta(hours=3)).isoformat())
    _pushed(eng, NOW - timedelta(minutes=10))                     # too new: the public instance may not show it yet
    assert indexnow.tick(NOW)["skipped"] == "no fresh push has settled yet" and posts == []
    _pushed(eng, NOW - timedelta(minutes=5))                       # a newer push; the older one settles later
    out = indexnow.tick(NOW + timedelta(minutes=32))
    assert (out["added"], out["closed"], out["submitted"]) == (1, 1, len(posts[0][1]["urlList"]))
    with Session(eng) as s:
        assert get_setting(s, indexnow.THROUGH_KEY).startswith((NOW - timedelta(minutes=10)).isoformat()[:16])
    assert indexnow.tick(NOW + timedelta(minutes=33))["skipped"] == "nothing new has settled"
    out = indexnow.tick(NOW + timedelta(minutes=40))               # the newer push has settled: job 4 now
    assert out["added"] == 1 and any("/jobs/4-data-engineer" in x for x in posts[-1][1]["urlList"])


def test_a_failed_window_is_tried_again_and_the_tick_never_raises(eng, monkeypatch):
    monkeypatch.setenv("INDEXNOW_KEY", KEY)
    monkeypatch.setattr(indexnow.httpx, "post", lambda *a, **kw: _Resp(500))
    with Session(eng) as s:
        set_setting(s, indexnow.THROUGH_KEY, (NOW - timedelta(hours=3)).isoformat())
    _pushed(eng, NOW - timedelta(hours=1))
    assert indexnow.tick(NOW)["failed"] > 0
    with Session(eng) as s:
        assert get_setting(s, indexnow.THROUGH_KEY).startswith((NOW - timedelta(hours=3)).isoformat()[:16])
    monkeypatch.setattr(indexnow, "changes", lambda *a: 1 / 0)
    assert "ZeroDivisionError" in indexnow.tick(NOW)["error"]


def test_the_first_run_starts_at_the_cutoff_without_a_backfill(eng, posts):
    _pushed(eng, NOW - timedelta(hours=1))
    assert "started_at" in indexnow.tick(NOW) and posts == []
