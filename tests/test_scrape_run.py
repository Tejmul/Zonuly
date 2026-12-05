"""scrape_run — one row per run of every source and step (2026-12-06, upgrade brief WP2).

The recorder (jobhunter/runs.py), the first-seen stamp on new companies and roles (db hook), the
per-board rows pipeline.persist writes, and the tick's steps as runs. Temp SQLite only: recording
goes through runs.use_session, never the live file.
"""

from __future__ import annotations

import logging

import pytest
from sqlmodel import Session, SQLModel, create_engine, select

from jobhunter import pipeline, runs, tick
from jobhunter.db import Company, Job, ScrapeRun
from jobhunter.scrapers.base import RawJob


@pytest.fixture()
def engine(tmp_path):
    eng = create_engine(f"sqlite:///{tmp_path / 'runs.db'}")
    SQLModel.metadata.create_all(eng)
    runs.use_session(lambda: Session(eng))
    return eng


def _rows(engine) -> list[ScrapeRun]:
    with Session(engine) as s:
        return list(s.exec(select(ScrapeRun).order_by(ScrapeRun.id)).all())


# ------------------------------------------------------------------ the recorder

def test_a_run_is_written_at_start_and_finished_on_exit(engine):
    with runs.track_run("greenhouse", kind="scrape") as run:
        mid = _rows(engine)
        assert len(mid) == 1 and mid[0].status == "running" and mid[0].finished_at is None   # a crash leaves a trace
        run.add(fetched=40, new=3, updated=5)
    (row,) = _rows(engine)
    assert (row.source, row.kind, row.status) == ("greenhouse", "scrape", "ok")
    assert (row.fetched, row.new_items, row.updated_items, row.errors) == (40, 3, 5, 0)
    assert row.finished_at is not None and row.duration_s is not None and row.duration_s >= 0


def test_a_run_that_raises_is_failed_and_the_error_goes_on_up(engine):
    with pytest.raises(RuntimeError, match="board moved"):
        with runs.track_run("lever", kind="scrape"):
            raise RuntimeError("board moved")
    (row,) = _rows(engine)
    assert row.status == "failed" and row.errors == 1
    assert row.error_sample.startswith(f"run {row.id}: RuntimeError: board moved")   # grep-able in the logs


@pytest.mark.parametrize("fetched,errors,expected", [(10, 2, "partial"), (0, 2, "failed"), (10, 0, "ok")])
def test_errors_with_results_are_partial_without_results_failed(engine, fetched, errors, expected):
    with runs.track_run("ashby") as run:
        run.add(fetched=fetched)
        for i in range(errors):
            run.error(f"timeout {i}")
    assert _rows(engine)[0].status == expected


def test_skipped_is_its_own_status_and_keeps_why(engine):
    with runs.track_run("tick.prove_addresses", kind="enrich") as run:
        run.skip("switched off")
    row = _rows(engine)[0]
    assert row.status == "skipped" and "switched off" in row.detail


def test_only_known_kinds():
    with pytest.raises(ValueError):
        runs.Run("x", "scraping")


def test_a_step_summary_gives_its_counts(engine):
    with runs.track_run("tick.full_scrape") as run:
        run.absorb({"scraped": 120, "inserted": 7, "updated": 30, "errors": {"wwr": "HTTP 503"}})
    row = _rows(engine)[0]
    assert (row.fetched, row.new_items, row.updated_items, row.errors) == (120, 7, 30, 1)
    assert row.status == "partial" and "wwr: HTTP 503" in row.error_sample


def test_a_step_that_says_error_or_skipped(engine):
    with runs.track_run("tick.a") as run:
        run.absorb({"error": "check-if-email-exists not installed"})
    with runs.track_run("tick.b") as run:
        run.absorb({"skipped": "not due"})
    a, b = _rows(engine)
    assert a.status == "failed" and "not installed" in a.error_sample
    assert b.status == "skipped"


def test_recording_never_breaks_the_work():
    def broken():
        raise OSError("disk full")

    runs.use_session(broken)
    done = []
    with runs.track_run("greenhouse") as run:
        done.append(1)
    assert done == [1] and run.id is None


def test_no_factory_under_pytest_records_nothing():
    runs.use_session(None)
    with runs.track_run("greenhouse") as run:
        pass
    assert run.id is None   # the live database is never touched from a test


def test_log_lines_inside_a_run_carry_its_number(engine, caplog):
    flt = runs.RunTagFilter()
    with runs.track_run("greenhouse") as run:
        rec = logging.LogRecord("x", logging.INFO, __file__, 1, "hello", None, None)
        flt.filter(rec)
    assert rec.run_tag == f" [run {run.id} greenhouse]"
    rec2 = logging.LogRecord("x", logging.INFO, __file__, 1, "hello", None, None)
    flt.filter(rec2)
    assert rec2.run_tag == ""


# ------------------------------------------------------------------ first seen

def test_a_new_company_is_stamped_with_the_run_that_found_it(engine):
    with Session(engine) as s:
        s.add(Company(name="Before"))
        s.commit()
    with runs.track_run("tick.india_discovery", kind="discover") as run:
        with Session(engine) as s:
            s.add(Company(name="Found"))
            s.commit()
    with Session(engine) as s:
        found = s.exec(select(Company).where(Company.name == "Found")).one()
        before = s.exec(select(Company).where(Company.name == "Before")).one()
    assert found.first_seen_run_id == run.id and found.first_seen_source == "tick.india_discovery"
    assert found.first_seen_at is not None
    assert before.first_seen_run_id is None and before.first_seen_source is None
    assert _rows(engine)[0].unique_admitted_companies == 1


def test_first_seen_is_never_overwritten_and_a_role_keeps_its_board(engine):
    with Session(engine) as s:
        c = Company(name="Acme", first_seen_source="greenhouse")
        s.add(c)
        s.commit()
        stamped = c.first_seen_at
        c.website = "https://acme.dev"
        s.add(c)
        s.add(Job(company_id=c.id, company_name="Acme", title="SDE I", url="https://x/1", source="lever"))
        s.commit()
        assert c.first_seen_at == stamped and c.first_seen_source == "greenhouse"
        job = s.exec(select(Job)).one()
        assert job.first_seen_source == "lever" and job.first_seen_at is not None


def test_a_whole_tick_counts_the_companies_its_steps_found(engine):
    with runs.tick_scope("free-test"), runs.track_run("tick:free", kind="tick"):
        with runs.track_run("tick.discover", kind="discover"):
            with Session(engine) as s:
                s.add(Company(name="New One"))
                s.commit()
    step, whole = sorted(_rows(engine), key=lambda r: r.kind)
    assert {step.tick_id, whole.tick_id} == {"free-test"}
    assert whole.kind == "tick" and whole.unique_admitted_companies == 1


# ------------------------------------------------------------------ persist: one row per board

def test_persist_writes_one_row_per_board(engine, monkeypatch):
    monkeypatch.setattr(pipeline, "get_session", lambda: Session(engine))
    monkeypatch.setattr(pipeline, "init_db", lambda: None)
    with Session(engine) as s:
        s.add(Company(name="Oldco", website="https://oldco.dev", domain="oldco.dev"))
        s.commit()
        old_job = Job(company_name="Oldco", title="Backend Engineer", url="https://jobs.lever.co/oldco/1", source="lever")
        s.add(old_job)
        s.commit()
    jobs = [
        RawJob(company_name="Newco", title="Software Engineer I", url="https://boards.greenhouse.io/newco/1",
               source="greenhouse", ats="greenhouse", ats_slug="newco", location="Remote", remote=True),
        RawJob(company_name="Newco", title="Backend Engineer", url="https://boards.greenhouse.io/newco/2",
               source="greenhouse", ats="greenhouse", ats_slug="newco", location="Remote", remote=True),
        RawJob(company_name="Oldco", title="Backend Engineer", url="https://jobs.lever.co/oldco/1",
               source="lever", ats="lever", ats_slug="oldco", location="Remote", remote=True),
    ]
    stats = pipeline.ScrapeStats(per_source={"greenhouse": 2, "lever": 1}, errors={"ashby": "HTTP 500"})
    pipeline.persist(jobs, stats)
    rows = {r.source: r for r in _rows(engine)}
    assert set(rows) == {"greenhouse", "lever", "ashby"}
    gh, lv, ab = rows["greenhouse"], rows["lever"], rows["ashby"]
    assert (gh.fetched, gh.new_items, gh.admitted_companies, gh.unique_admitted_companies) == (2, 2, 1, 1)
    assert (lv.fetched, lv.new_items, lv.updated_items, lv.unique_admitted_companies) == (1, 0, 1, 0)
    assert ab.status == "failed" and "HTTP 500" in ab.error_sample
    with Session(engine) as s:
        newco = s.exec(select(Company).where(Company.name == "Newco")).one()
    assert newco.first_seen_source == "greenhouse"
    assert stats.by_source["greenhouse"]["unique"] == 1


# ------------------------------------------------------------------ the tick's steps

def test_every_tick_step_is_a_run_and_a_failing_one_does_not_stop_the_tick(engine):
    summary: dict = {}
    tick._step(summary, "grade", lambda: {"graded": 12})

    def boom():
        raise ValueError("bad row")

    tick._step(summary, "careers", boom)
    grade, careers = _rows(engine)
    assert (grade.source, grade.kind, grade.status, grade.updated_items) == ("tick.grade", "score", "ok", 12)
    assert (careers.source, careers.kind, careers.status) == ("tick.careers", "scrape", "failed")
    assert summary["careers"] == {"error": "bad row"} and set(summary["_seconds"]) == {"grade", "careers"}


def test_the_reacher_check_is_switched_off_in_the_tick():
    from jobhunter import CONFIG

    assert (CONFIG.get("tick") or {}).get("prove_addresses") is False
    assert tick.PROVE_ADDRESSES is False
