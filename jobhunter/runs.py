"""What ran, what it found, what broke — one row per run in `scrape_run` (2026-12-06, upgrade brief WP2).

Every scraper, enrichment step, scorer and CSV export reports through one context manager:

    with track_run("greenhouse", kind="scrape") as run:
        jobs = fetch(...)
        run.add(fetched=len(jobs))

The row is written when the run starts (status `running`, so a crash leaves a visible trace) and
finished when the block exits: duration, counts, status, the first few errors. A run that raised
is `failed` and the exception goes on up — deciding whether to carry on is the caller's job, not
this module's. Recording never breaks the work it records: a write that fails is logged and
dropped.

Statuses: ok · partial (errors, but something came back) · failed (errors and nothing came back,
or it raised) · skipped (run.skip(why): it had nothing to do or was switched off) · running.

`unique_admitted_companies` is the number every source is judged by: companies created during
the run that no source had found before. A writer that knows it sets it (pipeline.persist does,
per board); otherwise it is counted from `company.first_seen_run_id`, which the before_flush hook
stamps from `current_run_id()` (db._stamp_first_seen).

Log lines carry the run: `RunTagFilter` adds ` [run 812 greenhouse]` to every line logged inside
a run, and each `error_sample` starts with `run 812:` — grep one to find the other. That is the
whole of what structlog was proposed for here, done with the standard library (adoption rule 2:
one tool per job; nothing new to pin).

Tests: recording is off under pytest unless a test supplies its own session factory
(`use_session`), so no test can write a run into the live database.
"""

from __future__ import annotations

import json
import logging
import os
import time
from contextlib import contextmanager
from contextvars import ContextVar
from datetime import datetime
from typing import Any, Callable, Iterator

log = logging.getLogger(__name__)

KINDS = ("scrape", "enrich", "score", "export", "discover", "tick", "audit", "backup")
STATUSES = ("running", "ok", "partial", "failed", "skipped")
_SAMPLE_MAX = 3          # error messages kept per run
_SAMPLE_CHARS = 200      # …each cut to this
_DETAIL_CHARS = 2000

_RUN: ContextVar["Run | None"] = ContextVar("zonuly_run", default=None)
_TICK: ContextVar["str | None"] = ContextVar("zonuly_tick", default=None)

#: None = the live database (db.get_session); a test sets its own with use_session().
_factory: Callable[[], Any] | None = None


def use_session(factory: Callable[[], Any] | None) -> None:
    """Record into the database `factory()` opens (a test's temp file). None = the live one."""
    global _factory
    _factory = factory


def _session():
    """A session to record in, or None when recording is off (under pytest with no test factory)
    or the database cannot be opened (logged; the work goes on)."""
    try:
        if _factory is not None:
            return _factory()
        if os.environ.get("PYTEST_CURRENT_TEST"):
            return None          # never the live database from a test
        from jobhunter.db import get_session

        return get_session()
    except Exception as e:  # noqa: BLE001 — recording must never break the work
        log.warning("scrape_run: no session to record in: %s", e)
        return None


def _now() -> datetime:
    from jobhunter.db import utcnow

    return utcnow()


# ------------------------------------------------------------------ the run in progress

def current() -> "Run | None":
    """The innermost run in progress in this thread / task, if any."""
    return _RUN.get()


def current_run_id() -> int | None:
    """scrape_run.id of the run in progress (None outside a run, or when it was not recorded)."""
    r = _RUN.get()
    return r.id if r is not None else None


def current_source() -> str | None:
    """Source name of the run in progress, or None."""
    r = _RUN.get()
    return r.source if r is not None else None


def current_tick() -> str | None:
    """The tick this work belongs to (set by tick_scope), or None."""
    return _TICK.get()


@contextmanager
def tick_scope(tick_id: str) -> Iterator[str]:
    """Every run inside carries this tick_id. A thread started inside must copy the context
    (contextvars.copy_context().run) to keep it — tick.run_free does."""
    token = _TICK.set(tick_id)
    try:
        yield tick_id
    finally:
        _TICK.reset(token)


def new_tick_id(kind: str) -> str:
    """`free-20261206T031300` — readable, sortable, unique per start."""
    return f"{kind}-{datetime.now():%Y%m%dT%H%M%S}"


# ------------------------------------------------------------------ one run

#: keys a step's summary uses for its counts (the first one present wins). A step's own words
#: differ ("inserted", "admitted", "promoted"…); the whole summary is kept in `detail` too.
FETCHED_KEYS = ("fetched", "scraped", "read", "seen", "checked", "probed", "addresses", "companies", "found")
NEW_KEYS = ("new_items", "inserted", "new", "added", "admitted", "created", "saved")
UPDATED_KEYS = ("updated_items", "updated", "refreshed", "filled", "written", "promoted", "graded")
ERROR_KEYS = ("errors", "failed")


def _count(v: Any) -> int | None:
    if isinstance(v, bool):
        return None
    if isinstance(v, int):
        return v
    if isinstance(v, float) and v.is_integer():
        return int(v)
    return None


class Run:
    """The counters of one run. Use add() / error() / skip() / note(); the context manager writes it."""

    def __init__(self, source: str, kind: str, tick_id: str | None = None):
        if kind not in KINDS:
            raise ValueError(f"kind must be one of {KINDS}, not {kind!r}")
        self.id: int | None = None
        self.source = source
        self.kind = kind
        self.tick_id = tick_id
        self.started_at = _now()
        self._t0 = time.monotonic()
        self.fetched = self.new_items = self.updated_items = 0
        self.admitted_companies = 0
        self.unique_admitted_companies: int | None = None   # None = count from company.first_seen_run_id
        self.errors = 0
        self.samples: list[str] = []
        self.forced: str | None = None      # "failed" when it raised
        self.skipped: str | None = None
        self.detail: dict = {}

    # ---- counters
    def add(self, *, fetched: int = 0, new: int = 0, updated: int = 0, admitted: int = 0,
            unique: int | None = None, errors: int = 0) -> "Run":
        """Add to the counters (call as often as you like)."""
        self.fetched += int(fetched or 0)
        self.new_items += int(new or 0)
        self.updated_items += int(updated or 0)
        self.admitted_companies += int(admitted or 0)
        if unique is not None:
            self.unique_admitted_companies = (self.unique_admitted_companies or 0) + int(unique)
        self.errors += int(errors or 0)
        return self

    def error(self, msg: Any) -> "Run":
        """One error: counted, and the first few kept as samples."""
        self.errors += 1
        text = (f"{type(msg).__name__}: {msg}" if isinstance(msg, BaseException) else str(msg)).strip()
        if len(self.samples) < _SAMPLE_MAX and text:
            self.samples.append(" ".join(text.split())[:_SAMPLE_CHARS])
        return self

    def fail(self, msg: Any) -> "Run":
        """It did not work: status failed whatever the counters say."""
        self.error(msg)
        self.forced = "failed"
        return self

    def skip(self, why: str) -> "Run":
        """It had nothing to do, or is switched off: status skipped (never counted as a failure)."""
        self.skipped = str(why)[:300]
        return self

    def note(self, **kw: Any) -> "Run":
        """Extra facts kept in `detail` (a CSV's path, a limit hit)."""
        self.detail.update(kw)
        return self

    def absorb(self, out: Any) -> "Run":
        """Take the counts out of a step's summary dict, best effort, and keep the summary in detail.
        {"skipped": …} alone → skipped; {"error": "…"} → failed."""
        if not isinstance(out, dict):
            n = _count(out)
            if n is not None:
                self.add(new=n)
            return self
        for keys, field in ((FETCHED_KEYS, "fetched"), (NEW_KEYS, "new"), (UPDATED_KEYS, "updated")):
            for k in keys:
                n = _count(out.get(k))
                if n is not None:
                    self.add(**{field: n})
                    break
        for k in ERROR_KEYS:
            v = out.get(k)
            n = _count(v) if not isinstance(v, (dict, list)) else len(v)
            if n:
                self.errors += n
                if isinstance(v, dict):
                    for name, why in list(v.items())[:_SAMPLE_MAX - len(self.samples)]:
                        self.samples.append(f"{name}: {' '.join(str(why).split())}"[:_SAMPLE_CHARS])
                break
        if isinstance(out.get("error"), str) and out["error"]:
            self.fail(out["error"])
        if out.get("skipped") and not (self.fetched or self.new_items or self.updated_items):
            self.skip(str(out["skipped"]))
        self.detail.setdefault("summary", out)
        return self

    # ---- verdict
    def status(self) -> str:
        if self.forced:
            return self.forced
        if self.skipped and not self.errors:
            return "skipped"
        if self.errors:
            return "partial" if (self.fetched or self.new_items or self.updated_items) else "failed"
        return "ok"

    def error_sample(self) -> str | None:
        if not self.samples:
            return None
        head = f"run {self.id}: " if self.id else ""
        return (head + " | ".join(self.samples))[:800]

    def detail_json(self) -> str | None:
        d = dict(self.detail)
        if self.skipped:
            d["skipped"] = self.skipped
        if not d:
            return None
        raw = json.dumps(d, default=str)
        return raw if len(raw) <= _DETAIL_CHARS else raw[:_DETAIL_CHARS - 1] + "…"


# ------------------------------------------------------------------ writing

def _insert(run: Run) -> int | None:
    from jobhunter.db import ScrapeRun

    s = _session()
    if s is None:
        return None
    try:
        with s:
            row = ScrapeRun(source=run.source, kind=run.kind, started_at=run.started_at,
                            status="running", tick_id=run.tick_id)
            s.add(row)
            s.commit()
            return row.id
    except Exception as e:  # noqa: BLE001 — recording must never break the work
        log.warning("scrape_run: could not record the start of %s: %s", run.source, e)
        return None


def _count_unique(s, run: "Run") -> int:
    """Companies first seen inside this run — for a whole tick, inside any of its steps."""
    from sqlalchemy import func
    from sqlmodel import col, select

    from jobhunter.db import Company, ScrapeRun

    if run.kind == "tick" and run.tick_id:
        ids = select(ScrapeRun.id).where(ScrapeRun.tick_id == run.tick_id)
        cond = col(Company.first_seen_run_id).in_(ids)
    else:
        cond = Company.first_seen_run_id == run.id
    return int(s.exec(select(func.count()).select_from(Company).where(cond)).one())


def _finish(run: Run) -> None:
    from jobhunter.db import ScrapeRun

    s = _session()
    if s is None:
        return
    try:
        with s:
            row = s.get(ScrapeRun, run.id) if run.id else None
            if row is None:
                row = ScrapeRun(source=run.source, kind=run.kind, started_at=run.started_at, tick_id=run.tick_id)
            row.finished_at = _now()
            row.duration_s = round(time.monotonic() - run._t0, 2)
            row.status = run.status()
            row.fetched, row.new_items, row.updated_items = run.fetched, run.new_items, run.updated_items
            row.admitted_companies = run.admitted_companies
            if run.unique_admitted_companies is None:
                row.unique_admitted_companies = _count_unique(s, run) if run.id else 0
            else:
                row.unique_admitted_companies = run.unique_admitted_companies
            row.errors = run.errors
            row.error_sample = run.error_sample()
            row.detail = run.detail_json()
            s.add(row)
            s.commit()
    except Exception as e:  # noqa: BLE001
        log.warning("scrape_run: could not record the end of %s: %s", run.source, e)


@contextmanager
def track_run(source: str, kind: str = "scrape", *, tick_id: str | None = None) -> Iterator[Run]:
    """Record one run of `source` (see the module docstring). Re-raises whatever the block raised."""
    run = Run(source, kind, tick_id or current_tick())
    run.id = _insert(run)
    token = _RUN.set(run)
    try:
        yield run
    except BaseException as e:
        run.fail(e)
        if run.id:
            log.warning("run %s (%s) failed: %s", run.id, source, e)
        raise
    finally:
        _RUN.reset(token)
        _finish(run)


def record(source: str, kind: str, *, started_at: datetime, finished_at: datetime | None = None,
           duration_s: float | None = None, fetched: int = 0, new_items: int = 0, updated_items: int = 0,
           admitted_companies: int = 0, unique_admitted_companies: int = 0, errors: int = 0,
           error_sample: str | None = None, status: str | None = None, detail: dict | None = None,
           tick_id: str | None = None) -> int | None:
    """Write one finished run in one go — for work measured elsewhere (pipeline.persist writes one
    row per board after the batch is stored). Status, when not given, follows Run.status()."""
    from jobhunter.db import ScrapeRun

    if status is None:
        status = ("partial" if (fetched or new_items or updated_items) else "failed") if errors else "ok"
    s = _session()
    if s is None:
        return None
    try:
        with s:
            row = ScrapeRun(source=source, kind=kind, started_at=started_at, finished_at=finished_at or _now(),
                            duration_s=duration_s, status=status, fetched=fetched, new_items=new_items,
                            updated_items=updated_items, admitted_companies=admitted_companies,
                            unique_admitted_companies=unique_admitted_companies, errors=errors,
                            error_sample=(error_sample or None) and error_sample[:800],
                            tick_id=tick_id or current_tick(),
                            detail=json.dumps(detail, default=str)[:_DETAIL_CHARS] if detail else None)
            s.add(row)
            s.commit()
            return row.id
    except Exception as e:  # noqa: BLE001
        log.warning("scrape_run: could not record %s: %s", source, e)
        return None


# ------------------------------------------------------------------ logs carry the run

class RunTagFilter(logging.Filter):
    """Adds `run_tag` (" [run 812 greenhouse]" inside a run, "" outside) to every record, so a
    format string can carry it: "%(name)s:%(run_tag)s %(message)s"."""

    def filter(self, record: logging.LogRecord) -> bool:
        r = _RUN.get()
        record.run_tag = f" [run {r.id} {r.source}]" if r is not None and r.id else ""
        return True


def install_log_tags(fmt: str = "%(asctime)s %(levelname)-7s %(name)s:%(run_tag)s %(message)s",
                     datefmt: str = "%H:%M:%S") -> None:
    """Put the run tag on every root handler (call once, after logging.basicConfig)."""
    root = logging.getLogger()
    for h in root.handlers:
        if not any(isinstance(f, RunTagFilter) for f in h.filters):
            h.addFilter(RunTagFilter())
        h.setFormatter(logging.Formatter(fmt, datefmt=datefmt))


__all__ = ["KINDS", "STATUSES", "Run", "RunTagFilter", "current", "current_run_id", "current_source",
           "current_tick", "install_log_tags", "new_tick_id", "record", "tick_scope", "track_run", "use_session"]
