"""The schedule: every timed job, when it runs, how long it may take — and the checks that keep them
aligned (2026-12-06, master brief P0.3 / P0.5).

The timetable is config.yaml `schedule:`, written in IST and converted to the machine's zone when the
LaunchAgents are written. One job spec:

    minutes: [5, 35]              every hour at :05 and :35
    every_hours: 2, minute: 15    every 2 h at :15 (00:15, 02:15, …)
    at: "06:00"                   daily
    at: "03:00", weekday: 0       weekly (0 = Sunday … 6 = Saturday, launchd's numbering)

plus budget_seconds, lock, enabled, and the `run.py` command it runs.

check() is the alignment report: a budget over 0.8 × the interval (most firings would find the lock
held), two jobs starting on the same minute, the API's in-process scheduler switched on next to
launchd, a LaunchAgent loaded that the schedule does not name (a paid job, say). plan() adds each
job's typical duration from scrape_run.

install(names) writes and loads LaunchAgents for the named, enabled jobs only — never "everything".
launchd is macOS; on any other host the same jobs are run by whatever scheduler the hosting task
picks, through `run.py schedule run <job>` — nothing here assumes the Mac beyond install().
"""

from __future__ import annotations

import logging
import plistlib
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from statistics import median

from jobhunter import CONFIG, ROOT

log = logging.getLogger(__name__)

_S = CONFIG.get("schedule") or {}
TZ_NAME = str(_S.get("timezone", "Asia/Kolkata"))
JOBS: dict[str, dict] = dict(_S.get("jobs") or {})
MAX_BUDGET_SHARE = 0.8
PYTHON = str(ROOT / ".venv" / "bin" / "python")
LOGS = ROOT / "logs"

#: job name -> the scrape_run source that records it
RUN_SOURCE = {"tick.free": "tick:free", "tick.paid": "tick:paid", "audit": "audit", "backup": "backup",
              "poll.warm": "poll.warm", "poll.hot": "poll.hot", "poll.cold": "poll.cold"}


def interval_seconds(name: str, spec: dict | None = None) -> int | None:
    """How often a job fires, from its spec (None for an unknown job)."""
    spec = spec if spec is not None else JOBS.get(name)
    if not spec:
        return None
    if spec.get("keep_alive"):
        return None                                   # always on (launchd KeepAlive): no interval
    if spec.get("every_minutes"):
        return int(spec["every_minutes"]) * 60
    if spec.get("minutes"):
        return 3600 // max(1, len(spec["minutes"]))
    if spec.get("every_hours"):
        return int(float(spec["every_hours"]) * 3600)
    if spec.get("at"):
        return 7 * 86400 if spec.get("weekday") is not None else 86400
    return None


def _ist_offset_minutes(local_tz=None) -> int:
    """Minutes to ADD to an IST wall time to get the machine's wall time (0 on a machine in IST)."""
    from zoneinfo import ZoneInfo

    now = datetime.now(timezone.utc)
    ist = now.astimezone(ZoneInfo(TZ_NAME)).utcoffset()
    local = now.astimezone(local_tz).utcoffset() if local_tz is not None else now.astimezone().utcoffset()
    return int((local - ist).total_seconds() // 60)


def calendar(spec: dict, shift_min: int = 0) -> list[dict]:
    """launchd StartCalendarInterval entries for a spec, shifted from IST by shift_min minutes."""
    def at(h: int | None, m: int, weekday=None) -> dict:
        if h is None:                                         # hourly: only the minute moves
            return {"Minute": (m + shift_min) % 60}
        base = datetime(2026, 1, 4, h, m) + timedelta(minutes=shift_min)    # 2026-01-04 is a Sunday
        d = {"Hour": base.hour, "Minute": base.minute}
        if weekday is not None:
            d["Weekday"] = (int(weekday) + (base.date() - datetime(2026, 1, 4).date()).days) % 7
        return d

    if spec.get("keep_alive"):
        return []
    if spec.get("every_minutes"):
        # launchd has no "every N minutes" that is not a divisor of 60: spell out the day (P9.6, 45 min)
        step, first = int(spec["every_minutes"]), int(spec.get("minute", 0))
        return [at(m // 60, m % 60) for m in range(first, 1440, step)]
    if spec.get("minutes"):
        return [at(None, int(m)) for m in spec["minutes"]]
    if spec.get("every_hours"):
        step = int(spec["every_hours"])
        return [at(h, int(spec.get("minute", 0))) for h in range(int(spec.get("start_hour", 0)) % step, 24, step)]
    if spec.get("at"):
        h, m = (int(x) for x in str(spec["at"]).split(":"))
        return [at(h, m, spec.get("weekday"))]
    return []


def _start_minutes(spec: dict) -> set[int]:
    """The minutes of the day (IST) a job starts at — for the clash check."""
    out = set()
    for c in calendar(spec):
        hours = [c["Hour"]] if "Hour" in c else range(24)
        out |= {h * 60 + c["Minute"] for h in hours}
    return out


def _typical_seconds(source: str) -> float | None:
    try:
        from sqlmodel import col, select

        from jobhunter.db import ScrapeRun, get_session

        with get_session() as s:
            ds = [d for d in s.exec(select(ScrapeRun.duration_s).where(
                ScrapeRun.source == source, col(ScrapeRun.status).in_(("ok", "partial", "failed")))
                .order_by(col(ScrapeRun.started_at).desc()).limit(20)).all() if d is not None]
        return round(median(ds), 1) if ds else None
    except Exception:  # noqa: BLE001
        return None


def loaded_agents() -> dict[str, str]:
    """label -> pid ('-' when loaded and idle) for every com.zonuly LaunchAgent; {} off macOS."""
    if sys.platform != "darwin":
        return {}
    r = subprocess.run(["launchctl", "list"], capture_output=True, text=True)
    return {ln.split("\t")[-1]: ln.split("\t")[0] for ln in r.stdout.splitlines() if "com.zonuly" in ln}


def plan() -> list[dict]:
    """Every job: when, interval, budget, lock, enabled, loaded, typical duration (scrape_run)."""
    loaded = loaded_agents()
    out = []
    for name, spec in JOBS.items():
        every = interval_seconds(name, spec)
        out.append({"job": name, "label": spec.get("label"), "enabled": bool(spec.get("enabled", False)),
                    "loaded": spec.get("label") in loaded, "when_ist": _describe(spec), "interval_s": every,
                    "budget_s": spec.get("budget_seconds"), "lock": spec.get("lock"),
                    "typical_s": _typical_seconds(RUN_SOURCE.get(name, name))})
    return out


def _describe(spec: dict) -> str:
    if spec.get("keep_alive"):
        return "always on (KeepAlive)"
    if spec.get("every_minutes"):
        return f"every {spec['every_minutes']} min from :{int(spec.get('minute', 0)):02d}"
    if spec.get("minutes"):
        return "hourly at " + "/".join(f":{int(m):02d}" for m in spec["minutes"])
    if spec.get("every_hours"):
        return f"every {spec['every_hours']} h at :{int(spec.get('minute', 0)):02d}"
    if spec.get("at"):
        day = ["Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat"][int(spec["weekday"])] + " " \
            if spec.get("weekday") is not None else "daily "
        return f"{day}{spec['at']}"
    return "?"


def check(*, loaded: dict | None = None) -> list[dict]:
    """The alignment problems, each {job, problem, fix}. Empty = aligned."""
    from jobhunter import tick

    problems: list[dict] = []
    for name, spec in JOBS.items():
        every, budget = interval_seconds(name, spec), spec.get("budget_seconds")
        if every and budget and budget > MAX_BUDGET_SHARE * every:
            problems.append({"job": name, "problem": f"budget {budget}s is over 0.8 × its {every}s interval",
                             "fix": "lower budget_seconds or space the runs out"})
    tf = JOBS.get("tick.free") or {}
    if tf.get("budget_seconds") and int(tf["budget_seconds"]) != tick.BUDGET_S:
        problems.append({"job": "tick.free", "problem": f"schedule budget {tf['budget_seconds']}s but the tick "
                         f"runs on tick.budget_seconds {tick.BUDGET_S}s", "fix": "make them the same"})
    seen: dict[int, str] = {}
    for name, spec in JOBS.items():
        if not spec.get("enabled"):
            continue
        for m in _start_minutes(spec):
            if m in seen and seen[m] != name:
                problems.append({"job": name, "problem": f"starts on the same minute as {seen[m]} "
                                 f"({m // 60:02d}:{m % 60:02d} IST)", "fix": "stagger the start minute"})
                break
            seen[m] = name
    problems += _lock_overlaps()
    if (CONFIG.get("api") or {}).get("scheduler", True):
        problems.append({"job": "api.scheduler", "problem": "the API's in-process scheduler is on beside launchd",
                         "fix": "api.scheduler: false — launchd is the only scheduler"})
    loaded = loaded_agents() if loaded is None else loaded
    named = {spec.get("label") for spec in JOBS.values() if spec.get("enabled")}
    keep = set(_S.get("always_loaded") or [])
    for label in loaded:
        if label not in named and label not in keep:
            problems.append({"job": label, "problem": "loaded but not an enabled job in the schedule",
                             "fix": f"launchctl unload ~/Library/LaunchAgents/{label}.plist"})
    return problems


def _windows(spec: dict) -> list[tuple[int, int]]:
    """(start, end) minutes of the week (IST) a job may hold its lock: each start + its budget."""
    budget_min = int(spec.get("budget_seconds", 0)) // 60
    out = []
    for c in calendar(spec):
        days = [c["Weekday"]] if "Weekday" in c else range(7)
        hours = [c["Hour"]] if "Hour" in c else range(24)
        for d in days:
            for h in hours:
                start = d * 1440 + h * 60 + c["Minute"]
                out.append((start, start + budget_min))
    return out


def _lock_overlaps() -> list[dict]:
    """Two enabled jobs on one lock whose windows overlap: the later firing would find it held and skip."""
    probs = []
    jobs = [(n, s) for n, s in JOBS.items() if s.get("enabled") and s.get("lock") not in (None, "none")]
    for i, (a, sa) in enumerate(jobs):
        for b, sb in jobs[i + 1:]:
            if sa["lock"] != sb["lock"]:
                continue
            wa, wb = _windows(sa), _windows(sb)
            hit = next(((x, y) for x in wa for y in wb if x[0] < y[1] and y[0] < x[1]), None)
            if hit:
                m = hit[1][0] % 1440
                probs.append({"job": b, "problem": f"shares lock {sa['lock']} with {a} and their runs overlap "
                              f"(e.g. {m // 60:02d}:{m % 60:02d} IST) — one would be skipped",
                              "fix": "move one start time, or shorten a budget"})
    return probs


def _plist(name: str, spec: dict, shift_min: int) -> dict:
    args = [PYTHON, str(ROOT / "scripts" / "run.py"), *[str(a) for a in spec["command"]]]
    if sys.platform == "darwin" and spec.get("caffeinate", True):
        # P0.3: keep the Mac from idle-sleeping while the job runs, on mains power only (-s)
        args = ["/usr/bin/caffeinate", "-i", "-s", *args]
    logfile = str(LOGS / f"{spec.get('log', name.replace('.', '-'))}.log")
    return {
        "Label": spec["label"],
        "ProgramArguments": args,
        "WorkingDirectory": str(ROOT),
        "EnvironmentVariables": {"PATH": f"{Path.home()}/.local/bin:/usr/local/bin:/opt/homebrew/bin:/usr/bin:/bin",
                                 "HOME": str(Path.home())},
        "StandardOutPath": logfile,
        "StandardErrorPath": logfile,
        "StartCalendarInterval": calendar(spec, shift_min),
        "RunAtLoad": False,
        "ProcessType": "Background",
        "Nice": 5,
    } if not spec.get("keep_alive") else {
        # P9.4: one long-lived process (the Bluesky Jetstream consumer). launchd restarts it when it exits —
        # after its memory guard, a crash or a reboot — at most once a ThrottleInterval.
        "Label": spec["label"],
        "ProgramArguments": [a for a in args if a not in ("/usr/bin/caffeinate", "-i", "-s")],
        "WorkingDirectory": str(ROOT),
        "EnvironmentVariables": {"PATH": f"{Path.home()}/.local/bin:/usr/local/bin:/opt/homebrew/bin:/usr/bin:/bin",
                                 "HOME": str(Path.home())},
        "StandardOutPath": logfile,
        "StandardErrorPath": logfile,
        "KeepAlive": True,
        "RunAtLoad": True,
        "ThrottleInterval": int(spec.get("throttle_seconds", 60)),
        "ProcessType": "Background",
        "Nice": 10,
    }


def install(names: list[str], *, dry_run: bool = False) -> dict:
    """Write and (re)load the LaunchAgents of the named, enabled jobs. Nothing else is touched."""
    if sys.platform != "darwin":
        return {"error": "launchd is macOS-only — run `run.py schedule run <job>` from the host's scheduler"}
    shift = _ist_offset_minutes()
    agents = Path.home() / "Library" / "LaunchAgents"
    out = {}
    for name in names:
        spec = JOBS.get(name)
        if not spec:
            out[name] = {"error": "no such job in schedule.jobs"}
            continue
        if not spec.get("enabled"):
            out[name] = {"skipped": "enabled: false in schedule.jobs"}
            continue
        plist = _plist(name, spec, shift)
        path = agents / f"{spec['label']}.plist"
        if dry_run:
            out[name] = {"plist": str(path), "calendar": plist.get("StartCalendarInterval", "KeepAlive"),
                         "args": plist["ProgramArguments"]}
            continue
        LOGS.mkdir(exist_ok=True)
        subprocess.run(["launchctl", "unload", str(path)], capture_output=True)
        path.write_bytes(plistlib.dumps(plist))
        r = subprocess.run(["launchctl", "load", str(path)], capture_output=True, text=True)
        out[name] = {"plist": str(path), "loaded": r.returncode == 0, "stderr": r.stderr.strip()[:200],
                     "calendar": plist.get("StartCalendarInterval", "KeepAlive")}
    return out


#: job -> "module:function" that runs it (a later phase adds its job here when it is built). The tick,
#: the audit and the backup have commands of their own.
RUNNERS: dict[str, str] = {
    "poll.hot": "jobhunter.poller:poll_hot",          # P1
    "poll.warm": "jobhunter.tick:nightly_refresh",    # P1: the feeds' full read, then the warm-tier boards
    "poll.cold": "jobhunter.poller:poll_cold",        # P1
    "today10": "jobhunter.today10:run_and_publish",   # P6; the list is then pushed to GitHub (apply_publish)
    "snapshot.publish": "jobhunter.snapshot_publish:run",  # 2026-12-08: the public instance's daily snapshot
    "visa.registers": "jobhunter.visa_registers:refresh",  # 2026-12-09: public visa-sponsor lists, weekly
    "index.discover": "jobhunter.index_discover:run",  # P2
    "feeds.fast": "jobhunter.feeds:run_fast",          # P3
    "funding.rss": "jobhunter.feeds:run_funding",      # P3
    "funding.formd": "jobhunter.feeds:run_formd",      # P3 (off until the SEC User-Agent email is set)
    "social.mastodon": "jobhunter.scrapers.social.mastodon_tags:run",    # P9.4
    "social.hn": "jobhunter.scrapers.hn_hiring:run_social",              # P9.4
    "social.classify": "jobhunter.social:classify_pending",              # P9.3
    "social.x_api": "jobhunter.scrapers.social.x_api_official:run",      # P9.4, off (checkpoint A)
    "social.x": "jobhunter.scrapers.social.x_session:run",               # 2026-12-06: the logged-in session, capped
    "people.recompute": "jobhunter.contacts.evidence:recompute_all",     # P10.5: confidence, coverage, expiry
    "people.ats": "jobhunter.contacts.engine:run_ats",                # P10.4: names on the company's own postings
    "people.github": "jobhunter.contacts.engine:run_github",          # P10.4: org members, committers, profiles
    "people.team_pages": "jobhunter.contacts.engine:run_team_pages",  # P10.4: team / about pages, then personal sites
    "people.socialbios": "jobhunter.contacts.engine:run_socialbios",  # P10.4: YC, HF, Bluesky, OpenAlex, Form D, HN
}

#: job -> scrape_run kind
RUN_KIND = {"poll.hot": "scrape", "poll.warm": "scrape", "poll.cold": "scrape", "feeds.fast": "scrape",
            "funding.rss": "discover", "funding.formd": "discover", "index.discover": "discover",
            "today10": "export", "snapshot.publish": "export", "visa.registers": "enrich", "social.mastodon": "scrape", "social.hn": "scrape", "social.x_api": "scrape", "social.x": "scrape",
            "social.classify": "enrich", "people.recompute": "enrich",
            "people.ats": "enrich", "people.github": "enrich", "people.team_pages": "enrich",
            "people.socialbios": "enrich"}


def run_job(name: str) -> dict:
    """Run one scheduled job by name (what `run.py schedule run <job>` and any non-launchd scheduler call).

    Takes the job's lock (schedule.jobs.<name>.lock); a firing that finds it held writes a `skipped`
    scrape_run row and exits — skipped never turns health red (P0.3)."""
    import fcntl
    import importlib

    from jobhunter import runs

    target = RUNNERS.get(name)
    if not target:
        return {"error": f"no runner for {name!r} yet — its phase has not been built"}
    spec = JOBS.get(name) or {}
    lock = spec.get("lock")
    lock_path = ROOT / lock if lock and lock != "none" else None
    mod, fn = target.split(":")
    with runs.track_run(name, kind=RUN_KIND.get(name, "scrape")) as rec:
        fh = None
        if lock_path:
            lock_path.parent.mkdir(parents=True, exist_ok=True)
            fh = open(lock_path, "a")
            try:
                fcntl.flock(fh, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                fh.close()
                rec.skip(f"lock {lock} held")
                return {"skipped": f"lock {lock} held"}
        try:
            out = getattr(importlib.import_module(mod), fn)()
            rec.absorb(out)
            return out
        finally:
            if fh:
                fh.close()


__all__ = ["JOBS", "RUNNERS", "run_job", "calendar", "check", "install", "interval_seconds", "loaded_agents", "plan"]
