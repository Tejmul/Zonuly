"""The fast feeds and the funding feeds as schedule jobs of their own (master brief P3, 2026-12-06).

* ``feeds.fast`` (every 2 h at :15, 10 min): Himalayas, Jobicy, Remote OK, WWR, Arbeitnow, Remotive (which
  throttles itself to once a day), Workable search; the HN "Who is hiring" thread on the 1st-3rd of the month
  (launchd fires the job every 2 h, so on those days the thread is read every 2 h, not hourly). Every source
  is still switched by ``sources.<name>`` and writes its own scrape_run row through ``pipeline.persist``.
* ``funding.rss`` (hourly at :25, 5 min): the funding-news feeds → admission, with amount and date.
* ``funding.formd`` (daily 06:00, 15 min): SEC Form D technology raises (scrapers/sec_formd.py) → admission.
  Switched off until Tejmul puts a contact email in ``sources.sec_formd.user_agent``.

``poll.warm`` no longer reads the fast feeds once this job is on (``tick.board_refresh`` drops them), and the
tick drops its ``funding_rss`` step once ``funding.rss`` is on, so nothing is read twice.
"""

from __future__ import annotations

import logging
from datetime import datetime

from jobhunter import CONFIG

log = logging.getLogger(__name__)

_OPTS = CONFIG.get("feeds_fast") or {}
FAST: list[str] = list(_OPTS.get("sources") or
                       ["himalayas", "jobicy", "remoteok", "wwr", "arbeitnow", "remotive", "workable_search"])
HN_DAYS = tuple(_OPTS.get("hn_days") or (1, 2, 3))


def job_on(name: str) -> bool:
    """Is schedule job `name` enabled in config (whether or not launchd has it loaded)?"""
    return bool(((CONFIG.get("schedule") or {}).get("jobs") or {}).get(name, {}).get("enabled"))


def fast_sources(now: datetime | None = None) -> list[str]:
    """The feeds this firing reads: FAST that config switches on, plus hn_hiring on the thread's first days."""
    src = CONFIG.get("sources") or {}
    names = [n for n in FAST if src.get(n) is True]
    if (now or datetime.now()).day in HN_DAYS and src.get("hn_hiring") is True:
        names.append("hn_hiring")
    return names


def slow_sources() -> list[str] | None:
    """What poll.warm's full read keeps: every enabled source but the fast feeds (when feeds.fast is on).
    None means "every enabled source" (feeds.fast is off, so the night still reads them)."""
    if not job_on("feeds.fast"):
        return None
    from jobhunter import pipeline

    fast = set(FAST) | {"hn_hiring"}
    return [n for n in pipeline.enabled_sources() if n not in fast]


def run_fast() -> dict:
    """schedule job feeds.fast."""
    from jobhunter import pipeline
    from jobhunter.db import init_db

    init_db()
    names = fast_sources()
    if not names:
        return {"sources": [], "skipped": "every fast feed is switched off"}
    out = pipeline.scrape(names).as_dict()
    out["sources"] = names
    return out


def run_funding() -> dict:
    """schedule job funding.rss."""
    from jobhunter import harvest

    return harvest.admit_funding_rss().as_dict()


def run_formd() -> dict:
    """schedule job funding.formd (daily 06:00 IST; off until sources.sec_formd.user_agent has an email)."""
    from jobhunter import harvest
    from jobhunter.scrapers import sec_formd

    if not sec_formd.user_agent():
        return {"skipped": "sources.sec_formd.user_agent has no contact email (SEC fair access)"}
    return harvest.admit_formd(days=int(((CONFIG.get("sources") or {}).get("sec_formd") or {}).get("days", 1))).as_dict()
