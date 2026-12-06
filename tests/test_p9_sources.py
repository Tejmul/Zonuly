"""Social brief P9.4 / P9.6 (2026-12-06): the sources — Mastodon tags, HN, Bluesky Jetstream, the official X API
(off) — and the schedule forms they need (every_minutes, keep_alive). Fixtures only, no network."""

from __future__ import annotations

import asyncio
import json
from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone

import httpx
import pytest

from jobhunter import schedule
from jobhunter.scrapers import hn_hiring
from jobhunter.scrapers.social import bluesky_jetstream as bj
from jobhunter.scrapers.social import mastodon_tags as mt
from jobhunter.scrapers.social import x_api_official as xa

NOW = datetime(2026, 12, 6, 12, 0)

HIRING = "We're hiring a backend engineer, fully remote! Apply: https://jobs.ashbyhq.com/acme/123"


# ------------------------------------------------------------------ Mastodon

def _status(i, content, **kw):
    return {"id": str(i), "uri": f"https://hachyderm.io/users/a/statuses/{i}", "created_at": "2026-12-06T10:00:00Z",
            "content": content, "language": kw.get("lang", "en"), "card": kw.get("card"),
            "account": {"acct": kw.get("acct", "acme"), "note": "<p>Building Acme</p>",
                        "fields": [{"name": "web", "value": '<a href="https://acme.dev">acme.dev</a>'}]}}


def test_a_status_becomes_a_post_without_tag_or_mention_links():
    st = _status(1, '<p>We\'re <a href="https://hachyderm.io/tags/hiring">#hiring</a> '
                    '<a href="https://hachyderm.io/@bob">@bob</a> '
                    '<a href="https://jobs.ashbyhq.com/acme/1">apply</a></p>', card={"url": "https://acme.dev/jobs"})
    p = mt.to_post(st, "hachyderm.io")
    assert p.uri == "https://hachyderm.io/users/a/statuses/1"
    assert p.links == ["https://jobs.ashbyhq.com/acme/1", "https://acme.dev/jobs"]
    assert p.author_urls == ["https://acme.dev"] and p.author_handle == "acme@hachyderm.io"
    assert p.lang == "en" and "hiring" in p.text


def test_a_boost_is_read_as_the_post_it_boosts():
    inner = _status(9, "<p>Hiring!</p>")
    p = mt.to_post({"id": "10", "reblog": inner, "content": ""}, "mas.to")
    assert p.uri.endswith("/statuses/9")


def _mock_client(handler):
    return httpx.AsyncClient(transport=httpx.MockTransport(handler))


def test_mastodon_keeps_since_id_and_marks_a_gated_server(monkeypatch):
    monkeypatch.setattr(mt, "SERVERS", ["hachyderm.io", "gated.example"])
    monkeypatch.setattr(mt, "TAGS", ["hiring"])
    monkeypatch.setattr(mt, "GAP_S", 0)
    asked = []

    def handler(req):
        asked.append(str(req.url))
        if req.url.host == "gated.example":
            return httpx.Response(401, json={"error": "login required"})
        return httpx.Response(200, json=[_status(5, f"<p>{HIRING}</p>"), _status(7, "<p>Hiring!</p>")])

    state = {mt._key("hachyderm.io", "hiring"): "3"}

    async def go():
        async with _mock_client(handler) as c:
            return await mt.fetch(state, client=c)

    posts, stats = asyncio.run(go())
    assert any("since_id=3" in u for u in asked)
    assert state[mt._key("hachyderm.io", "hiring")] == "7"
    assert stats["gated"] == ["gated.example"] and state["social:mastodon:gated.example:gated"]
    assert len(posts) == 2 and stats["read"] == 2
    # a gated server is skipped from then on, not retried
    asked.clear()

    async def again():
        async with _mock_client(handler) as c:
            return await mt.fetch(state, client=c)

    _, stats2 = asyncio.run(again())
    assert stats2["skipped_gated"] == ["gated.example"] and not any("gated.example" in u for u in asked)


# ------------------------------------------------------------------ HN

def test_thread_comments_are_intent_posts():
    item = {"children": [
        {"id": 11, "author": "acme", "created_at": "2026-12-01T16:00:00Z",
         "text": 'Acme | Backend Engineer | REMOTE | <a href="https://acme.dev/jobs">jobs</a>'},
        {"id": 12, "author": None, "text": "[deleted]"},
        {"id": 13, "author": "x", "created_at": "2026-12-01T16:00:00Z", "text": ""},
    ]}
    ps = hn_hiring.thread_posts(item)
    assert [p.uri for p in ps] == ["https://news.ycombinator.com/item?id=11"]
    assert ps[0].intent is True and ps[0].links == ["https://acme.dev/jobs"]


def test_search_hits_become_posts():
    hits = [{"objectID": "21", "title": "Launch HN: Acme (YC W26)", "url": "https://acme.dev", "author": "a",
             "created_at": "2026-12-06T08:00:00Z", "story_text": "We're hiring"},
            {"objectID": "22", "comment_text": "", "created_at": "2026-12-06T08:00:00Z"}]
    ps = hn_hiring.search_posts(hits)
    assert len(ps) == 1 and ps[0].links == ["https://acme.dev"] and ps[0].intent is False


def test_hn_reads_the_thread_once_then_every_6_hours_while_young(monkeypatch):
    calls = []

    async def fake_get_json(http, url, params=None, **kw):
        calls.append(url)
        if url.endswith("/search_by_date") and (params or {}).get("tags") == "story,author_whoishiring":
            return {"hits": [{"objectID": "100", "title": "Ask HN: Who is hiring? (December 2026)",
                              "created_at": "2026-12-01T16:00:00Z"}]}
        if url.endswith("/items/100"):
            return {"children": [{"id": 1, "author": "a", "created_at": "2026-12-01T17:00:00Z", "text": HIRING}]}
        return {"hits": []}

    monkeypatch.setattr(hn_hiring, "get_json", fake_get_json)
    state: dict = {}
    posts, info = asyncio.run(hn_hiring.social_fetch(None, state, NOW))
    assert info["thread_comments"] == 1 and state["social:hn:thread_id"] == "100"
    assert sum(u.endswith("/items/100") for u in calls) == 1 and state["social:hn:search_at"]
    calls.clear()
    asyncio.run(hn_hiring.social_fetch(None, state, NOW + timedelta(hours=2)))       # not due
    assert not any(u.endswith("/items/100") for u in calls) and len(calls) == 1
    calls.clear()
    asyncio.run(hn_hiring.social_fetch(None, state, NOW + timedelta(hours=7)))       # due again
    assert any(u.endswith("/items/100") for u in calls)
    calls.clear()
    asyncio.run(hn_hiring.social_fetch(None, state, NOW + timedelta(days=12)))       # old thread: left alone
    assert not any(u.endswith("/items/100") for u in calls)


# ------------------------------------------------------------------ Bluesky Jetstream

def _msg(i, text, *, op="create", links=()):
    rec = {"text": text, "createdAt": "2026-12-06T10:00:00Z", "langs": ["en"],
           "facets": [{"features": [{"$type": "app.bsky.richtext.facet#link", "uri": u}]} for u in links]}
    return json.dumps({"did": f"did:plc:{i}", "time_us": 1_000_000 + i, "kind": "commit",
                       "commit": {"operation": op, "collection": "app.bsky.feed.post", "rkey": f"r{i}",
                                  "record": rec}})


def test_parse_keeps_new_posts_only_with_facet_and_card_links():
    p = bj.parse(json.loads(_msg(1, "hello", links=["https://jobs.lever.co/acme"])))
    assert p.uri == "at://did:plc:1/app.bsky.feed.post/r1" and p.links == ["https://jobs.lever.co/acme"]
    assert bj.parse(json.loads(_msg(2, "x", op="delete"))) is None
    assert bj.parse({"kind": "identity", "did": "d"}) is None
    card = {"external": {"uri": "https://acme.dev/careers"}}
    assert bj.links_of({"embed": card}) == ["https://acme.dev/careers"]


class FakeWS:
    def __init__(self, msgs, fail_after=None, hang=False):
        self.msgs, self.fail_after, self.hang = list(msgs), fail_after, hang

    def __aiter__(self):
        return self

    async def __anext__(self):
        if self.fail_after is not None and self.fail_after <= 0:
            raise ConnectionError("dropped")
        if not self.msgs:
            if self.hang:
                await asyncio.sleep(3600)
            raise StopAsyncIteration
        if self.fail_after is not None:
            self.fail_after -= 1
        return self.msgs.pop(0)


class Harness:
    """A Consumer with every effect faked; the clock moves 1 s per message."""

    def __init__(self, streams, *, cursor=None, rss=lambda: 10.0):
        self.streams, self.urls, self.batches, self.saved, self.reports, self.slept = list(streams), [], [], [], [], []
        self.t = 0.0

        @asynccontextmanager
        async def connect(url):
            self.urls.append(url)
            if not self.streams:
                raise ConnectionError("no more streams")
            yield self.streams.pop(0)

        def clock():
            self.t += 1.0
            return self.t

        async def sleep(s):
            self.slept.append(s)

        self.c = bj.Consumer(connect=connect, ingest=lambda ps: self.batches.append(list(ps)) or {"stored": len(ps)},
                             load_cursor=lambda: cursor, save_cursor=self.saved.append,
                             report=self.reports.append, rss=rss, clock=clock, sleep=sleep, hosts=["h1", "h2"])


def test_the_consumer_filters_as_it_reads_and_writes_in_batches(monkeypatch):
    monkeypatch.setattr(bj, "BATCH_MAX", 2)
    msgs = [_msg(i, HIRING if i % 3 == 0 else "my cat is asleep on the keyboard again") for i in range(1, 10)]
    h = Harness([FakeWS(msgs)])
    why = asyncio.run(h.c.run(max_seconds=400))
    assert why == "time"
    kept = [p for b in h.batches for p in b]
    assert len(kept) == 3 and all("hiring" in p.text for p in kept)
    assert any(len(b) == 2 for b in h.batches)                      # flushed at BATCH_MAX
    assert h.saved[-1] == 1_000_009                                 # cursor saved with the batch
    assert sum(r["seen"] for r in h.reports) == 9


def test_the_consumer_resumes_a_recent_cursor_and_drops_an_old_one():
    recent = int(datetime.now(timezone.utc).timestamp() * 1e6) - 60_000_000
    h = Harness([FakeWS([])], cursor=recent)
    asyncio.run(h.c.run(max_seconds=3))
    assert h.urls[0].endswith(f"&cursor={recent}")
    old = int((datetime.now(timezone.utc) - timedelta(days=2)).timestamp() * 1e6)
    h2 = Harness([FakeWS([])], cursor=old)
    asyncio.run(h2.c.run(max_seconds=3))
    assert "cursor=" not in h2.urls[0]


def test_the_consumer_reconnects_with_backoff_on_another_host():
    h = Harness([FakeWS([_msg(1, "x")], fail_after=1), FakeWS([_msg(2, "y")], fail_after=1), FakeWS([])])
    asyncio.run(h.c.run(max_seconds=30))
    assert h.urls[0].startswith("wss://h1/") and h.urls[1].startswith("wss://h2/")
    # a connection that worked resets the backoff; failed connects double it
    assert h.slept[:4] == [1.0, 1.0, 1.0, 2.0]
    assert h.urls[1].endswith("&cursor=1000001")                    # resumes where it stopped


def test_the_memory_guard_flushes_and_exits():
    h = Harness([FakeWS([_msg(1, HIRING), _msg(2, HIRING)])], rss=lambda: 999.0)
    assert asyncio.run(h.c.run()) == "memory"
    assert h.batches == [h.batches[0]] and len(h.batches[0]) == 1
    assert "memory guard" in h.reports[-1]["final"]


def test_a_silent_stream_is_reported_and_reconnected(monkeypatch):
    monkeypatch.setattr(bj, "SILENT_SECONDS", 5)
    monkeypatch.setattr(bj, "BATCH_SECONDS", 0.01)
    h = Harness([FakeWS([], hang=True), FakeWS([])])
    asyncio.run(h.c.run(max_seconds=40))
    silent = [r for r in h.reports if r["silent"]]
    assert silent and silent[0]["final"] == "silent: reconnecting"
    assert len(h.urls) >= 2


def test_a_silent_window_is_a_failed_scrape_run(monkeypatch):
    rows = []
    import jobhunter.runs as runs

    monkeypatch.setattr(runs, "record", lambda *a, **kw: rows.append((a, kw)))
    bj._report({"started_at": NOW, "seconds": 900, "seen": 0, "silent": True})
    bj._report({"started_at": NOW, "seconds": 900, "seen": 40_000, "kept": 30, "stored": 12, "silent": False})
    assert rows[0][1]["status"] == "failed" and "no message" in rows[0][1]["error_sample"]
    assert rows[1][1]["status"] is None and rows[1][1]["fetched"] == 40_000 and rows[1][1]["new_items"] == 12


# ------------------------------------------------------------------ the official X API (off)

def test_the_x_api_refuses_while_switched_off(monkeypatch):
    called = []
    out = xa.fetch(enabled=False, token="t", get=lambda *a, **k: called.append(1))
    assert out["refused"].startswith("social.x_api.enabled is false") and not called
    assert xa.ENABLED is False                                      # shipped off (checkpoint A)


def test_the_x_api_never_reads_cookies(monkeypatch):
    monkeypatch.setenv("X_AUTH_TOKEN", "cookie")
    monkeypatch.setenv("X_CT0", "cookie")
    monkeypatch.setattr(xa, "secret", lambda k: "" if k == "X_API_BEARER" else "cookie")
    out = xa.fetch(enabled=True, get=lambda *a, **k: pytest.fail("no request without a bearer token"))
    assert "X_API_BEARER" in out["refused"]


class _R:
    status_code = 200

    def __init__(self, n):
        self.n = n

    def json(self):
        return {"data": [{"id": str(i), "text": HIRING, "author_id": "u1", "created_at": "2026-12-06T10:00:00Z",
                          "lang": "en", "entities": {"urls": [{"expanded_url": "https://jobs.ashbyhq.com/acme"}]}}
                         for i in range(self.n)],
                "includes": {"users": [{"id": "u1", "username": "acme", "description": "CTO at Acme",
                                        "entities": {"url": {"urls": [{"expanded_url": "https://acme.dev"}]}}}]},
                "meta": {"result_count": self.n}}


def test_the_x_api_stops_at_the_daily_cap(monkeypatch):
    monkeypatch.setattr(xa, "DAILY_POST_CAP", 150)
    store: dict = {}
    asked = []

    def get(url, headers=None, params=None):
        assert headers["Authorization"] == "Bearer tok"
        asked.append(params["max_results"])
        return _R(params["max_results"])

    out = xa.fetch(enabled=True, token="tok", spend=xa.Spend(store, now=NOW), get=get)
    assert asked == [100, 50] and out["read"] == 150 and "cap reached" in out["stopped"]
    assert store["social:x_api:posts:2026-12-06"] == "150"
    assert float(store["social:x_api:usd:2026-12"]) == pytest.approx(0.75)
    p = out["posts"][0]
    assert p.platform == "x_api" and p.author_urls == ["https://acme.dev"] and p.links == ["https://jobs.ashbyhq.com/acme"]


def test_the_x_api_stops_at_the_monthly_dollar_cap(monkeypatch):
    store = {"social:x_api:usd:2026-12": "49.99"}
    out = xa.fetch(enabled=True, token="tok", spend=xa.Spend(store, now=NOW),
                   get=lambda *a, **k: pytest.fail("over the monthly cap: no request"))
    assert out["read"] == 0 and "cap reached" in out["stopped"]


def test_the_x_api_estimate():
    e = xa.estimate(300)
    assert e["usd_per_day"] == pytest.approx(300 * xa.PRICE) and e["usd_per_month"] == pytest.approx(300 * xa.PRICE * 30)


# ------------------------------------------------------------------ schedule forms

def test_every_minutes_spells_out_the_day():
    cal = schedule.calendar({"every_minutes": 45, "minute": 22})
    assert cal[0] == {"Hour": 0, "Minute": 22} and cal[1] == {"Hour": 1, "Minute": 7}
    assert len(cal) == 32 and schedule.interval_seconds("x", {"every_minutes": 45}) == 2700


def test_keep_alive_is_a_keepalive_plist_without_a_calendar():
    spec = {"label": "com.zonuly.social.bluesky", "command": ["social", "bluesky"], "keep_alive": True}
    assert schedule.calendar(spec) == [] and schedule.interval_seconds("x", spec) is None
    pl = schedule._plist("social.bluesky", spec, 0)
    assert pl["KeepAlive"] is True and pl["RunAtLoad"] is True and "StartCalendarInterval" not in pl
    assert "/usr/bin/caffeinate" not in pl["ProgramArguments"] and pl["ProgramArguments"][-2:] == ["social", "bluesky"]


def test_the_social_jobs_are_aligned_and_x_is_off():
    jobs = schedule.JOBS
    for name in ("social.bluesky", "social.mastodon", "social.hn", "social.classify"):
        assert jobs[name]["enabled"] is True, name
    assert jobs["social.x_api"]["enabled"] is False
    for name in ("social.mastodon", "social.hn", "social.classify", "social.x_api"):
        assert name in schedule.RUNNERS
    assert [p for p in schedule.check(loaded={}) if p["job"].startswith("social")] == []


# ------------------------------------------------------------------ X through the logged-in session (2026-12-06 evening)

from jobhunter.research import x_search  # noqa: E402
from jobhunter.scrapers.social import x_session as xs  # noqa: E402


def _tweet(i, text, *, url=None, bio_url=None):
    return {"__typename": "Tweet", "rest_id": str(i),
            "legacy": {"full_text": text, "created_at": "Sun Dec 06 10:00:00 +0000 2026", "lang": "en",
                       "entities": {"urls": [{"expanded_url": url}] if url else []}},
            "core": {"user_results": {"result": {"legacy": {
                "screen_name": "acme_cto", "name": "Asha", "description": "CTO @ Acme",
                "entities": {"url": {"urls": [{"expanded_url": bio_url}] if bio_url else []}}}}}}}


def test_an_x_record_carries_the_real_links_and_the_bio():
    r = x_search._record(_tweet(1, "We're hiring https://t.co/x", url="https://jobs.ashbyhq.com/acme",
                                bio_url="https://acme.dev"))
    assert r["links"] == ["https://jobs.ashbyhq.com/acme"] and r["bio_urls"] == ["https://acme.dev"]
    p = xs.to_post(r)
    assert p.platform == "x" and p.uri == "https://x.com/acme_cto/status/1" and p.posted_at == NOW.replace(hour=10)
    assert p.author_urls == ["https://acme.dev"] and p.links == ["https://jobs.ashbyhq.com/acme"]


def _x_run(monkeypatch, results, *, left=10):
    seen = []
    import jobhunter.social as social

    monkeypatch.setattr(social, "ingest", lambda platform, posts: seen.append((platform, posts)) or
                        type("N", (), {"seen": len(posts), "stored": len(posts), "as_dict": lambda self: {}})())
    calls = []
    budget = {"left": left}

    def search(q, limit=20, fresh=False):
        calls.append(q)
        budget["left"] -= 1
        return results.pop(0) if results else {"posts": []}

    state = {}
    out = xs.run(search=search, budget=lambda: dict(budget), state=state)
    return out, calls, seen, state


def test_the_x_job_ingests_posts_and_rotates_its_queries(monkeypatch):
    rec = x_search._record(_tweet(1, "We're hiring a founding engineer, remote", url="https://jobs.ashbyhq.com/acme"))
    out, calls, seen, state = _x_run(monkeypatch, [{"posts": [rec]}])
    assert len(calls) == xs.PER_RUN and seen[0][0] == "x" and len(seen[0][1]) == 1
    assert state[xs._CURSOR] == str(xs.PER_RUN)


def test_the_x_job_leaves_the_reserve_for_harvest(monkeypatch):
    out, calls, _, _ = _x_run(monkeypatch, [], left=xs.RESERVE + 1)
    assert len(calls) == 1 and "leaving" in out["stopped"]


def test_a_logged_out_session_stops_the_x_job(monkeypatch):
    err = {"posts": [], "error": "X did not serve search — the session is logged out or the account is restricted."}
    out, calls, _, _ = _x_run(monkeypatch, [err])
    assert len(calls) == 1 and "not retried" in out["stopped"]
