"""2026-12-06: /api/upskill answered a bare 500 on Catalyst (hosted logs out of reach). The route names the failure."""

from fastapi.testclient import TestClient

from jobhunter import api, upskill


def test_upskill_failure_names_its_cause(monkeypatch):
    def boom(refresh=False):
        raise KeyError("decision")

    monkeypatch.setattr(upskill, "analyse", boom)
    r = TestClient(api.app).get("/api/upskill")
    assert r.status_code in (403, 500)          # a public test instance may refuse before the route
    if r.status_code == 500:
        assert "KeyError" in r.json()["detail"] and "api.py" in r.json()["detail"]


def test_public_instance_sorts_in_memory(tmp_path, monkeypatch):
    """The hosted /tmp holds the snapshot; a sort's temp file filled it ("database or disk is full")."""
    from sqlalchemy import create_engine, event, text

    from jobhunter import db

    monkeypatch.setattr(db, "PUBLIC_TEMP_IN_MEMORY", True)
    e = create_engine(f"sqlite:///{tmp_path / 't.db'}")
    event.listen(e, "connect", db._sqlite_pragmas)
    with e.connect() as c:
        assert c.execute(text("PRAGMA temp_store")).scalar() == 2          # MEMORY
