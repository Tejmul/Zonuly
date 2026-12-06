"""Master brief P2/P3 (2026-12-06): the board index — Common Crawl blocks, slugs, names, candidates, new adapters."""

from __future__ import annotations

import pytest
from sqlmodel import Session, SQLModel, create_engine, select

from jobhunter import index_discover as d
from jobhunter import poller
from jobhunter.db import AtsBoard
from jobhunter.scrapers import ats_extra as ax


def test_blocks_cover_every_index_block_that_overlaps_a_prefix():
    idx = [
        "com,acme)/ 2026\tcdx-00001.gz\t0\t10\t1\n",
        "com,ashbyhq,jobs)/aaa 2026\tcdx-00001.gz\t10\t20\t2\n",     # block 2 holds ashby's first slugs
        "com,ashbyhq,jobs)/mmm 2026\tcdx-00001.gz\t30\t20\t3\n",
        "com,ashbyhq,jobt)/ 2026\tcdx-00002.gz\t50\t20\t4\n",       # past the prefix
        "com,zeta)/ 2026\tcdx-00002.gz\t70\t20\t5\n",
    ]
    got = d.blocks_for(idx, ["com,ashbyhq,jobs)/"])["com,ashbyhq,jobs)/"]
    # block 1 ends where ashby starts (it may hold nothing of it, but its range touches it: read, cheap);
    # blocks 2 and 3 hold it; block 4 starts after it
    assert ("cdx-00001.gz", 10, 20) in got and ("cdx-00001.gz", 30, 20) in got
    assert ("cdx-00002.gz", 70, 20) not in got


@pytest.mark.parametrize("url,want", [
    ("https://job-boards.greenhouse.io/acme/jobs/123", ("greenhouse", "acme")),
    ("https://jobs.ashbyhq.com/acme/abc-def", ("ashby", "acme")),
    ("https://acme.teamtailor.com/jobs/1-x", ("teamtailor", "acme")),
    ("https://acme.jobs.personio.de/job/1", ("personio", "acme")),
    ("https://ats.rippling.com/acme/jobs/u-1", ("rippling", "acme")),
    ("https://acme.bamboohr.com/careers/12", ("bamboohr", "acme")),
    ("https://acme.bamboohr.com/login", None),                     # a BambooHR host that is not a careers page
])
def test_slug_from_url(url, want):
    assert d.slug_from_url(url) == want


@pytest.mark.parametrize("title,want", [
    ("Jobs at Acme Robotics", "Acme Robotics"), ("Acme Careers", "Acme"), ("Acme - Job Board", "Acme"),
    ("Careers", None), ("acme.com", None), ("Current openings - Beta Labs", "Beta Labs"),
])
def test_names_from_a_board_page_title(title, want):
    assert d.clean_title(title) == want


@pytest.fixture()
def eng(tmp_path, monkeypatch):
    e = create_engine(f"sqlite:///{tmp_path / 'i.db'}")
    SQLModel.metadata.create_all(e)
    monkeypatch.setattr(d, "get_session", lambda: Session(e))
    monkeypatch.setattr(d, "init_db", lambda: None)
    return e


def test_found_boards_become_candidates_the_poll_never_reads(eng):
    f = d.Found()
    f.board("greenhouse", "acme", "commoncrawl:x")
    f.board("ashby", "www", "commoncrawl:x")                    # a vendor subdomain, not a slug
    f.board("smartrecruiters", "acme", "x")                     # not polled: switched off
    assert d.store_candidates(f) == {"greenhouse": 1}
    assert d.store_candidates(f) == {}                          # idempotent
    with Session(eng) as s:
        b = s.exec(select(AtsBoard)).one()
        assert b.status == poller.CANDIDATE and b.company_id is None
        from datetime import datetime
        assert poller.due(s, None, datetime(2030, 1, 1), everything=True) == []


# ------------------------------------------------------------------ P3 adapters (shapes seen live 2026-12-06)

def test_rippling_folds_one_row_per_location_and_refuses_a_partial_page():
    rows = [{"id": "u1", "name": "Backend Engineer", "url": "https://ats.rippling.com/acme/jobs/u1",
             "locations": [{"name": "Bengaluru, India", "workplaceType": "ON_SITE"}]},
            {"id": "u1", "name": "Backend Engineer", "url": "https://ats.rippling.com/acme/jobs/u1",
             "locations": [{"name": "Remote (India)", "workplaceType": "REMOTE"}]}]
    jobs = ax.parse_rippling({"items": rows, "totalItems": 2, "totalPages": 1}, "acme", "Acme")
    assert len(jobs) == 1 and jobs[0].remote and "Bengaluru" in jobs[0].location and "Remote" in jobs[0].location
    assert ax.parse_rippling({"items": rows, "totalItems": 1500, "totalPages": 2}, "acme", "Acme") is None


def test_rippling_detail_pay():
    j = ax.parse_rippling_detail({"uuid": "u1", "name": "SWE", "url": "https://x", "payRangeDetails": [
        {"rangeStart": 90000, "rangeEnd": 120000, "currency": "USD", "frequency": "YEARLY"}]}, "acme", "Acme")
    assert j.salary_raw == "USD 90000-120000"


def test_personio_xml():
    xml = """<?xml version="1.0"?><workzag-jobs><position><id>7</id><office>Pune</office><name>Software Engineer</name>
    <jobDescriptionCombined><![CDATA[<p>Build</p>]]></jobDescriptionCombined><yearsOfExperience>0-1</yearsOfExperience>
    <createdAt>2026-12-01T10:00:00+00:00</createdAt><salaryInformation><min>600000</min><max>900000</max>
    <currencyCode>INR</currencyCode><type>yearly</type></salaryInformation></position></workzag-jobs>"""
    (j,) = ax.parse_personio(xml, "acme", "Acme")
    assert j.url == "https://acme.jobs.personio.de/job/7" and j.salary_raw == "INR 600000-900000"
    assert "Experience: 0-1 years" in j.description and j.location == "Pune"
    assert ax.parse_personio("<html>not it</html>", "acme", "Acme") is None


def test_teamtailor_rss():
    rss = """<?xml version="1.0"?><rss version="2.0" xmlns:tt="https://teamtailor.com/locations"><channel>
    <title>Acme</title><item><title>Frontend Engineer</title><link>https://acme.teamtailor.com/jobs/1-fe</link>
    <pubDate>Fri, 04 Dec 2026 22:43:09 +0100</pubDate><remoteStatus>fully</remoteStatus>
    <tt:locations><tt:location><tt:city>Bengaluru</tt:city><tt:country>India</tt:country></tt:location></tt:locations>
    </item></channel></rss>"""
    (j,) = ax.parse_teamtailor(rss, "acme", "Acme")
    assert j.remote and j.location.startswith("Remote") and "India" in j.location


def test_gem_and_pinpoint():
    (g,) = ax.parse_gem([{"title": "SWE", "absolute_url": "https://jobs.gem.com/acme/1", "location": {"name": "Remote"},
                          "location_type": "remote", "first_published_at": "2026-12-01T00:00:00Z"}], "acme", "Acme")
    assert g.remote and g.posted_at
    (p,) = ax.parse_pinpoint({"data": [{"id": 3, "title": "SWE", "workplace_type": "remote",
                                        "location": {"name": "India"}}]}, "acme", "Acme")
    assert p.url == "https://acme.pinpointhq.com/postings/3" and p.remote
    assert ax.parse_gem({"error": 1}, "acme", "Acme") is None


def test_the_new_boards_are_polled_and_the_xml_ones_read_as_text():
    for a in ("rippling", "gem", "pinpoint", "personio", "teamtailor"):
        assert a in poller.POLL
    assert poller.TEXT == {"personio", "teamtailor"}


def test_workday_tenant_from_a_careers_url():
    assert ax.workday_parts("https://acme.wd5.myworkdayjobs.com/en-US/External") == ("acme", "wd5", "External")
    assert ax.workday_parts("https://acme.com/careers") is None


# ------------------------------------------------------------------ P3 feeds (feeds.fast, funding.rss)

from datetime import datetime, timezone  # noqa: E402

from jobhunter import feeds  # noqa: E402
from jobhunter.scrapers import REGISTRY, get_fetcher  # noqa: E402
from jobhunter.scrapers import feeds_extra as fx  # noqa: E402
from jobhunter.scrapers import himalayas  # noqa: E402


def test_new_feeds_are_registered_and_resolve():
    for n in ("jobicy", "arbeitnow", "remotive", "workable_search"):
        assert n in REGISTRY and callable(get_fetcher(n))
    assert get_fetcher("remoteok") is not None                     # a plain module still resolves


def test_jobicy_keeps_apac_juniors_and_drops_seniors_and_us_only():
    base = {"url": "https://jobicy.com/jobs/1", "companyName": "Acme", "jobTitle": "Backend Engineer",
            "jobGeo": "APAC", "jobLevel": "Any", "pubDate": "2026-12-05 10:00:00", "annualSalaryMin": 60000,
            "annualSalaryMax": 80000, "salaryCurrency": "USD", "jobDescription": "<p>Go</p>"}
    r = fx.jobicy_row(base)
    assert r and r.source == "jobicy" and r.salary_raw == "USD 60000-80000" and "Jobicy" in r.extra["credit"]
    assert fx.jobicy_row({**base, "jobLevel": "Senior"}) is None
    assert fx.jobicy_row({**base, "jobTitle": "Senior Backend Engineer"}) is None
    assert fx.jobicy_row({**base, "jobGeo": "USA"}) is None


def test_arbeitnow_keeps_only_remote_from_india():
    row = {"title": "Python Developer", "company_name": "Acme", "url": "https://arbeitnow.com/jobs/x",
           "remote": True, "location": "Remote", "job_types": ["Full-time permanent"],
           "description": "<p>Build things</p>", "created_at": 1796509205}
    assert fx.arbeitnow_row(row) is None                            # "Remote" alone is Germany-remote
    assert fx.arbeitnow_row({**row, "location": "Worldwide"}).remote
    assert fx.arbeitnow_row({**row, "location": "Worldwide", "remote": False}) is None
    assert fx.arbeitnow_row({**row, "location": "Worldwide", "title": "Werkstudent Marketing"}) is None


def test_remotive_full_time_worldwide_only():
    row = {"title": "Frontend Developer", "company_name": "Acme", "url": "https://remotive.com/x",
           "job_type": "full_time", "candidate_required_location": "Worldwide", "description": "",
           "publication_date": "2026-12-02T20:02:27", "salary": "$60k - $80k"}
    assert fx.remotive_row(row).salary_raw == "$60k - $80k"
    assert fx.remotive_row({**row, "job_type": "freelance"}) is None
    assert fx.remotive_row({**row, "candidate_required_location": "USA Only"}) is None


def test_workable_search_drops_old_onsite_and_foreign():
    now = datetime(2026, 12, 6, tzinfo=timezone.utc)
    row = {"title": "Software Engineer", "url": "https://jobs.workable.com/view/x", "workplace": "remote",
           "company": {"title": "Acme", "website": "https://acme.io"}, "created": "2026-12-01T00:00:00Z",
           "locations": ["India"], "description": "<p>Remote, India</p>"}
    assert fx.workable_row(row, now) is not None
    assert fx.workable_row({**row, "created": "2024-03-14T12:41:24.000Z"}, now) is None
    assert fx.workable_row({**row, "workplace": "on_site"}, now) is None
    assert fx.workable_row({**row, "locations": ["Omaha, Nebraska, United States"], "description": ""}, now) is None


def test_himalayas_scopes_keep_only_rows_open_to_india():
    assert [s for s, _ in himalayas.SCOPES] == [{"country": "India"}, {"worldwide": "true"}, {"timezone": "5.5"}]
    assert himalayas.open_to_india({"locationRestrictions": []})
    assert himalayas.open_to_india({"locationRestrictions": ["India", "Nepal"]})
    assert not himalayas.open_to_india({"locationRestrictions": ["Albania", "Japan"]})   # a timezone hit
    raw = himalayas.to_raw({"title": "SWE", "companyName": "Acme", "guid": "https://himalayas.app/x",
                            "applicationLink": "https://acme.io/apply", "pubDate": 1796485583})
    assert raw.url == "https://acme.io/apply" and raw.extra["via"] == "https://himalayas.app/x"


def test_feeds_fast_sources_and_hn_days(monkeypatch):
    monkeypatch.setitem(feeds.CONFIG, "sources", {**feeds.CONFIG.get("sources", {}), "jobicy": False,
                                                  "himalayas": True, "hn_hiring": True})
    plain = feeds.fast_sources(datetime(2026, 12, 9))
    assert "jobicy" not in plain and "himalayas" in plain and "hn_hiring" not in plain
    assert "hn_hiring" in feeds.fast_sources(datetime(2026, 12, 2))


def test_the_night_does_not_reread_fast_feeds_once_feeds_fast_is_on(monkeypatch):
    monkeypatch.setattr(feeds, "job_on", lambda n: True)
    slow = feeds.slow_sources()
    assert slow is not None and not set(slow) & (set(feeds.FAST) | {"hn_hiring"})
    monkeypatch.setattr(feeds, "job_on", lambda n: False)
    assert feeds.slow_sources() is None


def test_feeds_are_schedule_runners():
    from jobhunter import schedule
    assert schedule.RUNNERS["feeds.fast"] == "jobhunter.feeds:run_fast"
    assert schedule.RUNNERS["funding.rss"] == "jobhunter.feeds:run_funding"


# ------------------------------------------------------------------ P3 SEC Form D (fixtures saved live 2026-12-06)

import json as _json  # noqa: E402
from pathlib import Path as _Path  # noqa: E402

from jobhunter.scrapers import sec_formd  # noqa: E402

_FX = _Path(__file__).parent / "fixtures"


def test_formd_search_hits_and_doc_parse():
    rows = sec_formd.hits(_json.loads((_FX / "sec_formd_search.json").read_text()))
    assert rows[0]["adsh"] == "0002168683-26-000001" and rows[0]["cik"] == "2168683"
    assert rows[0]["name"] == "BigRiver Systems, Inc."
    doc = sec_formd.parse_doc((_FX / "sec_formd_primary_doc.xml").read_text())
    assert doc["name"] == "BigRiver Systems, Inc." and doc["amount_usd_m"] == 2.0
    assert doc["first_sale"] == "2026-11-19" and doc["industry"] == "Other Health Care" and not doc["amendment"]
    assert not sec_formd.keep(doc)                                  # health care is not technology
    assert sec_formd.keep({**doc, "industry": "Other Technology"})
    assert not sec_formd.keep({**doc, "industry": "Computers", "amendment": True})
    assert not sec_formd.keep({**doc, "industry": "Computers", "amount_usd_m": 0.1})
    assert sec_formd.parse_doc("not xml") is None


def test_formd_refuses_without_a_contact_email(monkeypatch):
    monkeypatch.setitem(sec_formd._OPTS, "user_agent", "ZoNuLy/1.0")
    assert sec_formd.user_agent() is None
    assert "contact email" in feeds.run_formd()["skipped"]
    monkeypatch.setitem(sec_formd._OPTS, "user_agent", "ZoNuLy/1.0 ops@example.com")
    assert sec_formd.user_agent() == "ZoNuLy/1.0 ops@example.com"
    from jobhunter import schedule
    assert schedule.RUNNERS["funding.formd"] == "jobhunter.feeds:run_formd"


def test_verify_holds_no_session_while_it_reads_the_network(eng, monkeypatch):
    """2026-12-06: 40 sessions held across network awaits exhausted the pool (15) and killed the run."""
    import asyncio

    with Session(eng) as s:
        for i in range(60):
            s.add(AtsBoard(ats="greenhouse", slug=f"co{i}", status=poller.CANDIDATE))
        s.commit()
        ids = [b.id for b in s.exec(select(AtsBoard)).all()]
    open_now = {"n": 0, "max_during_read": 0}

    class Counted:
        def __init__(self):
            self.s = Session(eng)

        def __enter__(self):
            open_now["n"] += 1
            return self.s.__enter__()

        def __exit__(self, *a):
            open_now["n"] -= 1
            return self.s.__exit__(*a)

    async def read(http, b, slug, conditional=False):
        open_now["max_during_read"] = max(open_now["max_during_read"], open_now["n"])
        await asyncio.sleep(0)
        return poller.Snapshot(state=poller.GONE, http_status=404, why="404") if hasattr(poller, "Snapshot") \
            else type("S", (), {"state": poller.GONE, "http_status": 404, "why": "404"})()

    monkeypatch.setattr(d, "get_session", Counted)
    monkeypatch.setattr(poller, "read", read)
    out = asyncio.run(d._verify(ids, deadline=1e12))
    assert out["checked"] == 60 and out["dead"] == 60
    assert open_now["max_during_read"] == 0


def test_the_run_counts_verified_boards_and_survives_a_failing_report(monkeypatch):
    """2026-12-06: index.verify checked 21,440 boards and its row said 0 new; a report() error after verify had
    failed the whole index.discover run."""
    from contextlib import contextmanager

    rows: list[dict] = []

    class Rec:
        def __init__(self, name):
            self.row = {"source": name}
            rows.append(self.row)

        def absorb(self, out):
            self.row.update(out)

        def add(self, **kw):
            self.row.update(kw)

        def fail(self, e):
            self.row["failed"] = str(e)

    @contextmanager
    def track(name, kind=None):
        yield Rec(name)

    async def ok(http, found):
        return {}

    class Client:
        async def __aenter__(self):
            return None

        async def __aexit__(self, *a):
            return False

    monkeypatch.setattr(d.runs, "track_run", track)
    monkeypatch.setattr(d, "make_client", lambda: Client())
    monkeypatch.setattr(d, "_hn", ok)
    monkeypatch.setattr(d, "_yc", ok)
    monkeypatch.setattr(d, "_workable", ok)
    monkeypatch.setattr(d, "store_candidates", lambda found: {})
    monkeypatch.setattr(d, "seed_names", lambda found, budget_s: {"probed": 0})
    monkeypatch.setattr(d, "verify", lambda budget_s: {"checked": 120, "live": 7, "dead": 3, "verified_ids": [1]})

    def boom():
        raise TimeoutError("QueuePool limit of size 5 overflow 10 reached")

    monkeypatch.setattr(d, "report", boom)
    out = d.run(budget_s=60, commoncrawl=False)
    v = next(r for r in rows if r["source"] == "index.verify")
    assert v["fetched"] == 120 and v["new"] == 7 and "verified_ids" not in v
    assert "QueuePool" in out["report"]["error"] and out["verify"]["live"] == 7
