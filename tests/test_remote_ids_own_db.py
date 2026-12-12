"""db.remote_company_ids reads the database the company came from (2026-12-12).

It used to read the module's own engine: under pytest that is the live jobhunter.db on the Mac, so tests matched
their companies against live rows by id and passed by coincidence — and on a fresh CI checkout (no jobhunter.db)
they failed with "no such table: job". On the VM the same bug would read whatever the default path held.
"""
from sqlmodel import Session, SQLModel, create_engine

from jobhunter import db
from jobhunter.db import Company, Job


def _engine(path):
    e = create_engine(f"sqlite:///{path}")
    SQLModel.metadata.create_all(e)
    return e


def test_a_company_is_judged_by_its_own_database_not_the_default_one(tmp_path, monkeypatch):
    other = _engine(tmp_path / "other.db")                    # the "default" database: empty
    monkeypatch.setattr(db, "engine", other)
    monkeypatch.setattr(db, "_REMOTE_IDS", {"at": 0.0, "ids": frozenset(), "db": ""})
    mine = _engine(tmp_path / "mine.db")
    with Session(mine) as s:
        c = Company(name="Remote Co")
        s.add(c)
        s.commit()
        s.add(Job(company_id=c.id, company_name="Remote Co", title="Software Engineer", location="Remote - India", url="https://x.test/1", source="greenhouse", fingerprint="fp1"))
        s.commit()
        s.refresh(c)
        assert db.is_remote_company(c)
    assert c.id not in db.remote_company_ids(bind=other)       # the empty database has no such company


def test_the_cache_never_answers_for_another_database(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "_REMOTE_IDS", {"at": 0.0, "ids": frozenset(), "db": ""})
    a, b = _engine(tmp_path / "a.db"), _engine(tmp_path / "b.db")
    with Session(a) as s:
        c = Company(name="Remote Co")
        s.add(c)
        s.commit()
        s.add(Job(company_id=c.id, company_name="Remote Co", title="Software Engineer", location="Anywhere", url="https://x.test/2", source="greenhouse", fingerprint="fp2"))
        s.commit()
        cid = c.id
    assert cid in db.remote_company_ids(bind=a)
    assert db.remote_company_ids(bind=b) == frozenset()        # cached for a; b is read afresh
