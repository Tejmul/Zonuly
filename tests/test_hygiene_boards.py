"""hygiene.plan: a company whose only data is a live ATS board is not "bare" (2026-12-06).

The board index admits a company before its first poll has put a role in the job table. The hourly pass
quarantined 4,032 such companies — 3,932 with live engineering boards — as "bare and unrescuable"."""

from sqlmodel import Session, SQLModel, create_engine

from jobhunter import hygiene
from jobhunter.db import AtsBoard, Company


def _plan(tmp_path, board_status):
    eng = create_engine(f"sqlite:///{tmp_path / 'h.db'}")
    SQLModel.metadata.create_all(eng)
    with Session(eng) as s:
        s.add(Company(id=1, name="Prefect"))
        s.add(Company(id=2, name="Hammerspace"))
        s.add(AtsBoard(company_id=1, ats="greenhouse", slug="prefect", status=board_status, eng_job_count=4))
        s.commit()
        return hygiene.plan(s)


def test_a_live_board_keeps_a_company_out_of_quarantine(tmp_path):
    p = _plan(tmp_path, "live")
    hidden = {cid for cid, _n, _why in p.quarantine}
    assert 1 not in hidden          # live board: data
    assert 2 in hidden              # nothing at all: still bare


def test_a_dead_board_is_not_data(tmp_path):
    p = _plan(tmp_path, "dead")
    assert 1 in {cid for cid, _n, _why in p.quarantine}


# ------------------------------------------------------------------ the release (2026-12-06)

import json  # noqa: E402

import pytest  # noqa: E402

from jobhunter.db import Job, Setting  # noqa: E402,F401


@pytest.mark.parametrize("co,held", [
    (dict(name="BambooHR"), "fake name"),
    (dict(name="India"), "fake name"),
    (dict(name="MENA Consultant"), "agency"),
    (dict(name="Agility Robotics"), "hardware / non-software"),
    (dict(name="Prefect"), None),
    (dict(name="Hammerspace"), None),
])
def test_what_the_release_keeps_quarantined(co, held):
    why = hygiene._hold_reason(Company(**co), set(), set())
    assert (why.split(":")[0] if why else None) == held


def test_a_duplicate_is_held(tmp_path):
    from jobhunter import admission

    assert hygiene._hold_reason(Company(name="Prefect"), {admission.name_key("Prefect")}, set()) == \
        "duplicate of a company already kept"


def _released_db(tmp_path, monkeypatch):
    eng = create_engine(f"sqlite:///{tmp_path / 'r.db'}")
    SQLModel.metadata.create_all(eng)
    monkeypatch.setattr(hygiene, "get_session", lambda: Session(eng))
    monkeypatch.setattr(hygiene, "init_db", lambda: None)
    with Session(eng) as s:
        for cid, name in ((1, "Prefect"), (2, "Langan Engineering"), (3, "Waiting Co")):
            s.add(Company(id=cid, name=name, status="quarantined",
                          status_reason="bare and unrescuable: no site, roles, people or anything to search with"))
            s.add(AtsBoard(company_id=cid, ats="greenhouse", slug=f"s{cid}", status="live", eng_job_count=2))
        s.add(Company(id=4, name="MENA Consultant", status="quarantined", status_reason="bare and unrescuable: x"))
        s.add(AtsBoard(company_id=4, ats="greenhouse", slug="s4", status="live", eng_job_count=2))
        s.commit()
    return eng


def test_release_then_regate(tmp_path, monkeypatch):
    eng = _released_db(tmp_path, monkeypatch)
    dry = hygiene.release_board_companies(dry_run=True)
    assert dry["release"] == 3 and dry["hold"] == {"agency": 1}
    out = hygiene.release_board_companies(dry_run=False, undo_dir=tmp_path / "undo")
    undo = json.loads(open(out["undo_file"]).read())
    assert {u["id"] for u in undo} == {1, 2, 3} and all(u["status"] == "quarantined" for u in undo)
    with Session(eng) as s:
        assert s.get(Company, 1).status is None and s.get(Company, 4).status == "quarantined"
        s.add(Job(company_id=1, company_name="Prefect", title="Software Engineer", url="u1", source="greenhouse"))
        s.add(Job(company_id=2, company_name="Langan Engineering", title="Civil Engineer", url="u2",
                  source="greenhouse"))
        s.commit()
    r = hygiene.regate_released()
    assert r["judged"] == 2 and r["still_waiting"] == 1 and r["requarantined"] == {"non-software": 1}
    with Session(eng) as s:
        assert s.get(Company, 1).status is None                           # software roles: stays
        assert s.get(Company, 2).status == "quarantined"                   # civil roles only: back
        assert "re-checked: non-software" in s.get(Company, 2).status_reason
        assert s.get(Company, 3).status is None                           # nothing to read yet: waits
