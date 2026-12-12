"""2026-12-11 (his choice "Small 'new jobs' file"): the jobs a tick finds go live on the public instance within minutes.
The file carries what the snapshot would — the same address stand-ins, no posting text for a role never offered —
and the public instance applies it only when it is newer than its snapshot and the last file it applied."""

from __future__ import annotations

import importlib.util
import json
import sqlite3
from datetime import datetime, timedelta, timezone

import pytest
from sqlmodel import Session, SQLModel, create_engine

import jobhunter.db as db
from jobhunter import ROOT, fresh_publish as fp, snapshot, snapshot_cache

_spec = importlib.util.spec_from_file_location("make_demo_db", ROOT / "scripts" / "make_demo_db.py")
mdb = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(mdb)

T0 = datetime(2026, 12, 11, 2, 45, tzinfo=timezone.utc)      # the snapshot was cut


@pytest.fixture()
def dbfile(tmp_path, monkeypatch):
    """A database of the real schema in a temp file; every session in the module under test opens it."""
    path = tmp_path / "copy.db"
    eng = create_engine(f"sqlite:///{path}")
    SQLModel.metadata.create_all(eng)
    monkeypatch.setattr(db, "get_session", lambda: Session(eng))
    monkeypatch.setattr(fp, "PATH", tmp_path / "public" / "fresh.json.gz")
    return path


def _naive(d: datetime) -> str:
    return d.astimezone(timezone.utc).replace(tzinfo=None).isoformat(sep=" ")


def _job(con, id_, *, seen, closed=None, desc="Build things. Mail ana.k@acme.io", **kw):
    cols = {"id": id_, "title": f"Role {id_}", "company_name": "Acme", "company_id": kw.pop("company_id", None),
            "url": f"https://jobs.example/{id_}", "fingerprint": f"fp{id_}", "source": "greenhouse",
            "description": desc, "selection_why": '{"terms": []}', "scraped_at": _naive(seen),
            "first_seen_at": _naive(seen), "closed_at": _naive(closed) if closed else None, "is_senior": 0,
            "fresher": "fresher", "status": "new", "notified": 0, "remote": 1, "remote_anywhere": 0,
            "is_internship": 0, "salary_extracted": 0, **kw}
    con.execute(f"insert into job ({', '.join(cols)}) values ({', '.join('?' for _ in cols)})", list(cols.values()))


def test_the_stand_in_is_the_snapshots():
    for addr in ("ana.k@acme.io", "Bob@Example.COM", "x_y+z@sub.domain.co.in"):
        m1, m2 = fp._ADDRESS.search(addr), mdb._ADDRESS.search(addr)
        assert fp.stand_in(m1) == mdb._stand_in(m2)


@pytest.mark.parametrize("row", [
    {"is_senior": 1}, {"closed_at": "2026-12-11 03:00:00"}, {"fresher": "not_fresher"},
    {"eligibility_level": "not_eligible"}, {},
])
def test_a_job_is_made_public_by_the_snapshots_rules(row):
    base = {"id": 1, "description": "text", "selection_why": "{}", "is_senior": 0, "closed_at": None,
            "fresher": "fresher", "eligibility_level": "fresher"} | row
    con = sqlite3.connect(":memory:")
    con.execute("create table job (id integer primary key, description text, selection_why text, is_senior int,"
                " closed_at text, fresher text, eligibility_level text)")
    con.execute("insert into job values (:id, :description, :selection_why, :is_senior, :closed_at, :fresher,"
                " :eligibility_level)", base)
    mdb.slim(con, {"job"})
    want = con.execute("select description, selection_why from job").fetchone()
    got = fp.public_job(base)
    assert (got["description"], got["selection_why"]) == want


def test_rows_are_the_new_and_the_closed_since_the_snapshot_masked(dbfile):
    con = sqlite3.connect(dbfile)
    _job(con, 1, seen=T0 - timedelta(days=3))                                   # in the snapshot, unchanged
    _job(con, 2, seen=T0 + timedelta(hours=2))                                  # new
    _job(con, 3, seen=T0 - timedelta(days=3), closed=T0 + timedelta(hours=1))  # closed since
    con.execute("insert into company (id, name, created_at, first_seen_at) values (9, 'NewCo', ?, ?)",
                (_naive(T0), _naive(T0 + timedelta(hours=1))))
    con.execute("insert into company (id, name, created_at, first_seen_at) values (8, 'OldCo', ?, ?)",
                (_naive(T0), _naive(T0 - timedelta(days=9))))
    con.commit()
    out = fp.rows(dbfile, T0)
    assert sorted(j["id"] for j in out["jobs"]) == [2, 3]
    assert [c["id"] for c in out["companies"]] == [9]
    new = next(j for j in out["jobs"] if j["id"] == 2)
    closed = next(j for j in out["jobs"] if j["id"] == 3)
    assert "ana.k@acme.io" not in json.dumps(out) and new["description"].startswith("Build things. Mail a")
    assert new["selection_why"] is None and closed["description"] is None


def test_publish_pushes_only_when_the_rows_changed(dbfile, monkeypatch):
    from jobhunter import apply_publish

    pushed = []
    monkeypatch.setattr(apply_publish, "push", lambda path, url=None: pushed.append(path) or {"pushed": True})
    fp.mark_snapshot(f"{T0.isoformat()}  commit abc  schema x")
    con = sqlite3.connect(dbfile)
    _job(con, 2, seen=T0 + timedelta(hours=2))
    con.commit()
    monkeypatch.setattr(db, "DB_PATH", dbfile)
    first = fp.publish()
    assert first["pushed"] and first["jobs"] == 1 and len(pushed) == 1
    assert fp.publish()["skipped"] == "no change since the last push" and len(pushed) == 1
    _job(con, 4, seen=T0 + timedelta(hours=3))
    con.commit()
    assert fp.publish()["jobs"] == 2 and len(pushed) == 2


def _file(published: datetime, jobs: list[dict], companies: list[dict] | None = None) -> dict:
    return {"version": 1, "published_at": published.isoformat(), "since": T0.isoformat(), "jobs": jobs,
            "companies": companies or []}


def _row(id_, **kw):
    return {"id": id_, "title": f"Role {id_}", "company_name": "NewCo", "url": f"https://jobs.example/{id_}",
            "fingerprint": f"fp{id_}", "source": "ashby", "scraped_at": _naive(T0), "status": "new", "notified": 0,
            "remote": 1, "remote_anywhere": 0, "is_internship": 0, "salary_extracted": 0, "is_senior": 0, **kw}


def test_the_public_copy_applies_a_newer_file_once(dbfile, monkeypatch):
    monkeypatch.setattr(snapshot, "read_meta", lambda: {"built_at": T0.isoformat()})
    con = sqlite3.connect(dbfile)
    _job(con, 3, seen=T0 - timedelta(days=3))
    con.commit()
    data = _file(T0 + timedelta(hours=2), [_row(2, company_id=9), _row(3, closed_at=_naive(T0 + timedelta(hours=1)))],
                 [{"id": 9, "name": "NewCo", "created_at": _naive(T0)}])
    out = fp.apply(data, db_path=dbfile)
    assert out == {"applied": True, "jobs": 2, "companies": 1, "published_at": data["published_at"]}
    assert con.execute("select title, company_id from job where id = 2").fetchone() == ("Role 2", 9)
    assert con.execute("select closed_at from job where id = 3").fetchone()[0] is not None
    assert con.execute("select name from company where id = 9").fetchone() == ("NewCo",)
    assert fp.apply(data, db_path=dbfile) == {"applied": False, "why": "already applied"}


def test_a_file_older_than_the_snapshot_is_never_applied(dbfile, monkeypatch):
    monkeypatch.setattr(snapshot, "read_meta", lambda: {"built_at": T0.isoformat()})
    out = fp.apply(_file(T0 - timedelta(minutes=5), [_row(2)]), db_path=dbfile)
    assert out == {"applied": False, "why": "older than the snapshot"}
    assert sqlite3.connect(dbfile).execute("select count(*) from job").fetchone() == (0,)


def test_no_room_no_rows(dbfile, monkeypatch):
    monkeypatch.setattr(snapshot, "read_meta", lambda: {"built_at": T0.isoformat()})
    monkeypatch.setattr(fp, "MIN_FREE_MB", 10**9)
    out = fp.apply(_file(T0 + timedelta(hours=1), [_row(2)]), db_path=dbfile)
    assert out["applied"] is False and "MB free" in out["why"]


def test_invalidate_empties_the_response_cache():
    cache = snapshot_cache.SnapshotCache(app=None)
    cache._keep("/api/jobs?", [(b"content-type", b"application/json")], b"[]")
    assert cache.store
    snapshot_cache.invalidate()
    assert cache.epoch != snapshot_cache._EPOCH          # cleared on its next request (see __call__)


def test_health_says_what_was_applied(dbfile, monkeypatch):
    from jobhunter import access

    monkeypatch.setattr(access, "PUBLIC", True)
    monkeypatch.setattr(snapshot, "read_meta", lambda: {"built_at": T0.isoformat()})
    data = _file(T0 + timedelta(hours=1), [_row(2)])
    monkeypatch.setattr(fp, "fetch", lambda: data)
    monkeypatch.setattr(db, "DB_PATH", dbfile)
    assert fp.apply_latest()["applied"]
    st = fp.status()
    assert st["applied_at"] == (T0 + timedelta(hours=1)).isoformat() and st["last_check"]["jobs"] == 1


def test_since_follows_the_snapshot_the_public_instance_serves(dbfile, monkeypatch):
    """PLAN.md §10 (2026-12-12): with the cron deploy, what the live instance serves is the truth; the stamp from the
    last upload, then FALLBACK_HOURS, only when its /api/health cannot be read."""
    import httpx

    served = T0 + timedelta(days=1)
    fp.mark_snapshot(f"{T0.isoformat()}  commit abc  schema x")
    monkeypatch.setattr(fp, "PUBLIC_API", "https://public.example")
    seen = []

    def fake_get(url, **k):
        seen.append(url)
        return httpx.Response(200, json={"snapshot": {"built_at": served.isoformat()}})

    monkeypatch.setattr(fp.httpx, "get", fake_get)
    assert fp.since() == served.astimezone(timezone.utc) - timedelta(hours=1)
    assert seen == ["https://public.example/api/health"]

    monkeypatch.setattr(fp.httpx, "get", lambda url, **k: httpx.Response(503))
    assert fp.since() == T0.astimezone(timezone.utc) - timedelta(hours=1)       # the stored stamp

    def down(url, **k):
        raise httpx.ConnectError("down")

    monkeypatch.setattr(fp.httpx, "get", down)
    assert fp.served_snapshot_at() is None
