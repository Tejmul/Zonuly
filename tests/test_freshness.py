""""Pipeline stopped. Last data: <date>" when the data is more than a day old (review issue 11, 2026-12-05)."""

from __future__ import annotations

import json
from datetime import datetime, timedelta

import pytest
from sqlmodel import Session, SQLModel, create_engine

from jobhunter import api, audit
from jobhunter.db import Job, Setting

NOW = datetime(2026, 12, 5, 12, 0, 0)


@pytest.fixture()
def world(tmp_path, monkeypatch):
    engine = create_engine(f"sqlite:///{tmp_path / 'f.db'}")
    SQLModel.metadata.create_all(engine)
    for mod in (api, audit):
        monkeypatch.setattr(mod, "get_session", lambda: Session(engine))
    return engine


def _put(engine, *, scraped=None, audited=None):
    with Session(engine) as s:
        if scraped:
            s.add(Job(company_name="Acme", title="SDE I", url="u", fingerprint="f", source="t", scraped_at=scraped))
        if audited:
            s.add(Setting(key=audit.KEY_LAST, value=json.dumps({"at": audited})))
        s.commit()


def test_fresh_data_shows_no_banner(world):
    _put(world, scraped=NOW - timedelta(hours=3), audited=(NOW - timedelta(hours=1)).isoformat() + "+00:00")
    f = api.freshness(NOW)
    assert not f["stale"] and f["hours"] == {"scrape": 3.0, "audit": 1.0}


def test_a_scrape_older_than_a_day_stops_the_pipeline(world):
    _put(world, scraped=datetime(2026, 11, 9, 16, 46), audited=(NOW - timedelta(hours=1)).isoformat() + "+00:00")
    f = api.freshness(NOW)
    assert f["stale"] and f["last_scrape"].startswith("2026-11-09")


def test_an_old_audit_alone_is_enough(world):
    _put(world, scraped=NOW - timedelta(hours=2), audited="2026-12-03T09:00:00+05:30")
    f = api.freshness(NOW)
    assert f["stale"] and f["hours"]["audit"] > 24


def test_no_data_at_all_is_stale(world):
    assert api.freshness(NOW)["stale"]
