"""Today's 10 — the roles to apply to this morning, and what happens after Applied (2026-12-06, master brief P6).

Every day at 07:30 IST (launchd `com.zonuly.today10`, `run.py schedule run today10`) pick 10 roles:

    open           closed_at empty, and the company's board re-read this morning (poller.recheck)
    fresh          posted (else first seen) within 7 days; 14 if fewer than 10 qualify
    fresher        fresher-eligible software engineering, clean title (no title_issue)
    India          remote_policy india_explicit | worldwide (unknown only with allow_unknown_eligibility)
    pay            ≥ the floor, or not stated
    one a company  the best role of each company; never a company already on a live suggestion
    new            never a role that already has an application row (applied, skipped, rolled off …)
    the link       the apply URL answers this morning (a 4xx/5xx drops the role)

Ranked by apply_score (company_score's parts for one role) plus `today10.new_today_boost` points when
the role is new in the last 24 h. Written to the `application` table (status suggested) and to
data/reports/today10_<date>.md, so the list works without the dashboard.

WHAT WAS REUSED (the brief asked to check first):
    csvout.role_ok   the open / fresh / clean title / fresher / India-eligible / pay rules, with this
                     list's own age window and "no stated pay is fine"
    company_score    apply_score and the parts (P pay, R remote, C conversion, F freshness)
    poller.recheck   the morning re-read of the boards; pay / remote_policy for the card text
    referrals.people_for_company(linkedin=False)
                     the free people waterfall (GitHub + site, team pages, web emails, public
                     mentions) once he marks a role Applied
NOT reused: mixer, shortlist, decide and referrals.best_bets rank COMPANIES for the Bengaluru /
Hyderabad lane (pay power, city, the decision brain) — this list ranks ROLES across global remote, so
those orders would pull in the wrong companies. There is no `dailypick` module.

Status flow: suggested → applied | skipped | not_eligible; applied → referral_requested (an applied
CSV carried the ask) → replied | interview | offer | rejected; suggested for 3 days untouched → closed.
Every change is an ApplicationEvent.

REFRESH (2026-12-08, his ask: "in the apply page when ever some one press refresh change the jobs and also push
the new data to github"): `refresh()` closes every untouched suggestion as "refreshed away" (an event each, nothing
deleted), picks a full new COUNT from the roles still waiting, and `apply_publish.publish()` uploads the list to
GitHub. A refreshed-away role rests `today10.refresh_rest_days` and may then be offered again; one he marked, or
that rolled off, never is.

Layering: pipeline level (db, csvout, company_score, poller, pay, remote_policy, referrals); api, the
CLI and the schedule above.
"""

from __future__ import annotations

import asyncio
import logging
import re
import threading
import time
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

from sqlmodel import col, select

from jobhunter import CONFIG, ROOT
from jobhunter import pay as paymod
from jobhunter import remote_policy as rp
from jobhunter import visa_route as vr
from jobhunter.db import Application, ApplicationEvent, AtsBoard, Company, Job, get_session, init_db, utcnow

log = logging.getLogger(__name__)

_C = CONFIG.get("today10") or {}
COUNT = int(_C.get("count", 10))
DAYS = int(_C.get("days", 7))
WIDEN_DAYS = int(_C.get("widen_days", 14))
ROLL_OFF_DAYS = int(_C.get("roll_off_days", 3))
NEW_BOOST = float(_C.get("new_today_boost", 10))
POOL = int(_C.get("recheck_pool", 40))          # boards re-read: the companies of the best POOL candidates
LINK_CHECK = bool(_C.get("link_check", True))
#: 2026-12-08: global remote first ("we built a system of global us uk and germany … remote jobs"): the score's
#: remote part rates "hires in India" (1.0) above "hires worldwide" (0.85), which put India-remote roles on top
WORLD_BOOST = float(_C.get("worldwide_boost", 15))
REMOTE_ONLY = bool(_C.get("remote_only", True))  # 2026-12-08: remote roles only (worldwide or remote from India)
VISA_ROUTE = bool(_C.get("visa_route", True))    # 2026-12-09: roles abroad he could move for (jobhunter/visa_route.py)
VISA_SLOTS = int(_C.get("visa_slots", 3))         # at most this many of them lifted into a list they would miss
REST_DAYS = int(_C.get("refresh_rest_days", 3))  # a role refreshed away is not offered again for this long
REPORT_DIR = ROOT / "data" / "reports"
IST = ZoneInfo("Asia/Kolkata")

STATUSES = ("suggested", "applied", "skipped", "not_eligible", "referral_requested", "replied", "interview",
            "offer", "rejected", "closed")
#: what the Apply page's buttons may set; the rest come from imports and the CSV
BUTTONS = ("applied", "skipped", "not_eligible")
LIVE = ("suggested",)


def ist_day(now: datetime | None = None) -> str:
    """The IST calendar day of a naive-UTC time."""
    now = now or utcnow()
    return now.replace(tzinfo=ZoneInfo("UTC")).astimezone(IST).strftime("%Y-%m-%d")


@dataclass
class Pick:
    job: Job
    company: Company
    score: float
    new_today: bool
    policy: rp.Policy
    pay: paymod.Pay
    reason: str = ""


@dataclass
class Result:
    day: str
    picks: list[Pick] = field(default_factory=list)
    days_used: int = DAYS
    skipped: dict[str, int] = field(default_factory=dict)
    recheck: dict = field(default_factory=dict)
    links: dict = field(default_factory=dict)
    rolled_off: int = 0
    dropped: int = 0
    report: str | None = None

    def as_dict(self) -> dict:
        return {"day": self.day, "picked": len(self.picks), "days_used": self.days_used, "skipped": self.skipped,
                "recheck": self.recheck, "links": self.links, "rolled_off": self.rolled_off, "dropped": self.dropped,
                "report": self.report,
                "roles": [{"job_id": p.job.id, "company": p.company.name, "role": p.job.title,
                           "score": p.score, "reason": p.reason} for p in self.picks]}


def _when(job: Job) -> datetime | None:
    return job.posted_at or job.first_seen_at


def pay_text(p: paymod.Pay) -> str:
    """'$60k–$90k' / '$45k' / 'not stated' (+ 'inferred' for a company-level figure)."""
    if not p.known:
        return "not stated"
    lo, hi = p.min_usd or p.max_usd, p.max_usd or p.min_usd
    k = lambda v: f"${v / 1000:,.0f}k"  # noqa: E731
    text = k(lo) if round(lo or 0, -3) == round(hi or 0, -3) else f"{k(lo)}–{k(hi)}"
    return text + (" (inferred)" if p.source == "inferred" else "")


def reason_line(job: Job, company: Company, pol: rp.Policy, p: paymod.Pay, new_today: bool, now: datetime) -> str:
    when = _when(job)
    age = f"posted {(now - when).days}d ago" if when else "posting date not given"
    bits = ["new today" if new_today else age]
    bits.append({rp.INDIA_EXPLICIT: "hires in India", rp.WORLDWIDE: "hires worldwide",
                 rp.TIMEZONE_BAND: "IST time-zone band", rp.UNKNOWN: "location not stated"}.get(pol.label, pol.label))
    route = visa_route_of(job, pol)
    if route:
        bits[-1] = f"relocate: {route.why}"
    if p.known:
        v = paymod.verdict(p)
        bits.append(f"pay {pay_text(p)}" + (" ≥ $100k upside" if paymod.upside(p, pol.eligible) else "")
                    + ("" if v == "ok" else f" ({v})"))
    if company.company_score:
        bits.append(f"company score {company.company_score:g}")
    return " · ".join(bits)


def remote_problem(job: Job) -> str | None:
    """Why this role is not on a remote list (None = it is remote): his ask of 2026-12-08 — "i asked for remote
    jobs … but in apply most jobs which are getting pushed are Indian jobs". today10.remote_only switches it.
    A role abroad with a visa route (2026-12-09, "easy to migrate so show them") is on the list too."""
    if REMOTE_ONLY and not rp.is_remote(job.location, job.description) and not visa_route_of(job):
        return "not remote (an office or hybrid role)"
    return None


def visa_route_of(job: Job, pol: rp.Policy | None = None) -> vr.Route | None:
    """The visa route of a region-locked role (None for any other label, or when the posting rules a move out)."""
    if not VISA_ROUTE:
        return None
    pol = pol or rp.classify(job.location, job.description)
    return vr.route(job.location, job.description, job.title, job.company_name) if pol.label == rp.REGION_LOCKED else None


def _skip(out: dict, why: str) -> None:
    out[why] = out.get(why, 0) + 1


def candidates(session, now: datetime, days: int, skipped: dict | None = None) -> list[Pick]:
    """Every role that passes the rules, best first, at most one a company."""
    from jobhunter import company_score as cs
    from jobhunter import csvout, fresher

    skipped = skipped if skipped is not None else {}
    taken = {a.job_id for a in session.exec(select(Application)).all() if not _free(a, now)}
    live_companies = set(session.exec(select(Application.company_id).where(
        col(Application.status).in_(LIVE), col(Application.company_id).is_not(None))).all())
    since = now - timedelta(days=days)
    stmt = select(Job).where(col(Job.closed_at).is_(None), col(Job.company_id).is_not(None),
                             fresher.eligible_clause(Job))
    by_company: dict[int, list[Job]] = {}
    companies: dict[int, Company | None] = {}
    for j in session.exec(stmt).all():
        when = _when(j)
        if when is None or when < since:
            _skip(skipped, f"posted over {days} days ago")
            continue
        if j.id in taken:
            _skip(skipped, "already on a list (applied, skipped or rolled off)")
            continue
        if j.company_id in live_companies:
            _skip(skipped, "company already on a live suggestion")
            continue
        c = companies[j.company_id] = companies.get(j.company_id) or session.get(Company, j.company_id)
        if c is None or c.status is not None or c.do_not_contact:
            _skip(skipped, "company inactive or do-not-contact")
            continue
        why = csvout.role_ok(j, c, now, max_age_days=days, unknown_pay_min=0,
                                 visa_route=VISA_ROUTE) or remote_problem(j)
        if why:
            _skip(skipped, why.split(" (")[0].split(" ₹")[0])
            continue
        by_company.setdefault(j.company_id, []).append(j)
    picks: list[Pick] = []
    day_ago = now - timedelta(hours=24)
    for cid, roles in by_company.items():
        c = companies[cid]
        open_roles = list(session.exec(select(Job).where(Job.company_id == cid, col(Job.closed_at).is_(None))).all())
        parts = cs.score_company(c, open_roles, now)
        if str(parts.why.get("gate", "")).startswith("not an employer"):
            _skip(skipped, "not an employer (job board / staffing firm)")
            continue
        if c.company_score is None:
            c.company_score = parts.score()
        best = None
        for j in roles:
            score = j.apply_score if j.apply_score is not None else cs.apply_score(j, c, parts)
            new = (j.first_seen_at or datetime.min) >= day_ago or (j.posted_at or datetime.min) >= day_ago
            world = WORLD_BOOST if rp.classify(j.location, j.description).label == rp.WORLDWIDE else 0
            total = round(score + (NEW_BOOST if new else 0) + world, 1)
            key = (total, j.eligibility_level == fresher.FRESHER, _when(j) or datetime.min)
            if best is None or key > best[0]:
                best = (key, j, total, new)
        _, j, total, new = best
        pol = rp.classify(j.location, j.description)
        p = paymod.job_pay(j, c)
        picks.append(Pick(j, c, total, new, pol, p, reason_line(j, c, pol, p, new, now)))
    picks.sort(key=lambda x: (x.score, x.job.eligibility_level == fresher.FRESHER, _when(x.job) or datetime.min),
               reverse=True)          # P10.3: fresher before early career at an equal score
    return picks


def with_visa_slots(picks: list[Pick], want: int) -> list[Pick]:
    """A role abroad with a visa route ranks low (its region weighs 0.05 in apply_score), so it would never reach a
    list of ten. Up to VISA_SLOTS of the best ones take the places of the lowest remote roles in the first `want`
    (2026-12-09: "easy to migrate so show them"); the roles they displace follow, in their order."""
    def visa(p: Pick) -> bool:
        return visa_route_of(p.job, p.policy) is not None

    top, rest = picks[:want], picks[want:]
    lift = [p for p in rest if visa(p)][:max(0, VISA_SLOTS - sum(visa(p) for p in top))]
    out = [i for i in range(len(top) - 1, -1, -1) if not visa(top[i])][:len(lift)]   # the lowest remote roles
    lift = lift[:len(out)]
    gone = {id(top[i]) for i in out}
    lifted = {id(p) for p in lift}
    return ([p for p in top if id(p) not in gone] + lift + [p for p in top if id(p) in gone]
            + [p for p in rest if id(p) not in lifted])


_FREEHIRE = re.compile(r"^https?://(?:www\.)?freehire\.me/jobs/([\w-]+)")
_TRACKING = re.compile(r"([?&])utm_source=freehire\.me(&|$)")
#: only these say the posting is gone; 403 / 429 / 999 are how LinkedIn and others answer a script
DEAD = (404, 410)


async def _direct(http, url: str) -> str:
    """The employer's own posting behind an aggregator page: freehire.me's redirector names it."""
    m = _FREEHIRE.match(url or "")
    if not m:
        return url
    try:
        r = await http.get(f"https://freehire.me/api/v1/go/{m.group(1)}", params={"src": "web"},
                           follow_redirects=False)
        loc = r.headers.get("location") or ""
        host = loc.split("://", 1)[-1].split("/", 1)[0].lower()
        if r.status_code in (301, 302, 303, 307, 308) and loc.startswith("http") and not host.endswith("freehire.me"):
            return _TRACKING.sub(lambda x: x.group(1) if x.group(2) else "", loc).rstrip("?&")
    except Exception as e:  # noqa: BLE001 — keep the aggregator page when the redirector is down
        log.info("today10: freehire redirect for %s failed: %s", url, e)
    return url


async def _check_links(urls: list[str]) -> dict[str, tuple[str, int]]:
    from jobhunter.scrapers.base import make_client

    out: dict[str, tuple[str, int]] = {}
    async with make_client() as http:
        async def one(u: str) -> None:
            d = await _direct(http, u)
            try:
                r = await http.get(d)
                code = r.status_code
            except Exception as e:  # noqa: BLE001 — a network failure is not a dead link
                log.info("today10: link check %s failed: %s", d, e)
                code = 0
            out[u] = (d, code if code < 400 or code in DEAD else 0)
        await asyncio.gather(*(one(u) for u in urls))
    return out


def check_links(urls: list[str]) -> dict[str, tuple[str, int]]:
    """Per stored URL: (the direct apply URL, its HTTP status). 404/410 drops the role; any other refusal or
    a timeout is 0 — no answer, kept (not proof the posting is gone)."""
    urls = [u for u in dict.fromkeys(urls) if u]
    return asyncio.run(_check_links(urls)) if urls else {}


SUPERSEDED = "superseded by a same-day re-run"


REFRESHED = "refreshed away: he asked for other roles"


def _last_note(a: Application) -> str:
    return (a.notes or "").rsplit("\n", 1)[-1]


def _superseded(a: Application) -> bool:
    # the LAST note decides: a superseded role offered again and then rolled off is closed for good
    return a.status == "closed" and _last_note(a).startswith(SUPERSEDED)


def _refreshed(a: Application) -> bool:
    return a.status == "closed" and _last_note(a).startswith(REFRESHED)


DROPPED = "dropped: no longer passes the rules"


def _dropped(a: Application) -> bool:
    return a.status == "closed" and _last_note(a).startswith(DROPPED)


def _replaced(a: Application) -> bool:
    """Closed by a re-run, a Refresh or a rule, not by anything he did: left out of a day's list and its count."""
    return _superseded(a) or _refreshed(a) or _dropped(a)


def _free(a: Application, now: datetime) -> bool:
    """The role behind this row may be offered again: superseded, or refreshed away over REST_DAYS ago."""
    return _superseded(a) or (_refreshed(a) and (a.status_at or now) <= now - timedelta(days=REST_DAYS))


def redo_day(session, day: str, now: datetime) -> int:
    """`today10 run --redo`: close the day's untouched suggestions as superseded (an event each, nothing
    deleted) so a corrected run can choose again — their roles stay eligible."""
    n = 0
    for a in session.exec(select(Application).where(Application.day == day, Application.status == "suggested")).all():
        _set(session, a, "closed", by="system", note=SUPERSEDED, now=now)
        n += 1
    return n


def drop_failing(session, now: datetime) -> int:
    """Live suggestions that no longer pass the rules (closed on its board, a stipend read since, an office role
    now that the list is remote only) close with the reason; their roles are not offered again."""
    from jobhunter import csvout

    n = 0
    for a in session.exec(select(Application).where(col(Application.status).in_(list(LIVE)))).all():
        job = session.get(Job, a.job_id)
        company = session.get(Company, a.company_id) if a.company_id else None
        if job is None or company is None:
            why = "role or company gone"
        else:   # the age rule is the roll-off's business, not this one's
            why = csvout.role_ok(job, company, now, max_age_days=10_000, unknown_pay_min=0,
                                 visa_route=VISA_ROUTE) or remote_problem(job)
        if why:
            _set(session, a, "closed", by="system", note=f"{DROPPED} ({why})", now=now)
            n += 1
    return n


def roll_off(session, now: datetime) -> int:
    """Suggestions untouched for ROLL_OFF_DAYS close; their roles are never offered again."""
    cutoff = now - timedelta(days=ROLL_OFF_DAYS)
    n = 0
    for a in session.exec(select(Application).where(Application.status == "suggested",
                                                     Application.suggested_at < cutoff)).all():
        _set(session, a, "closed", by="system", note=f"rolled off: not applied within {ROLL_OFF_DAYS} days", now=now)
        n += 1
    return n


def _set(session, a: Application, status: str, *, by: str, note: str | None = None,
         now: datetime | None = None) -> Application:
    if status not in STATUSES:
        raise ValueError(f"unknown status {status!r}")
    now = now or utcnow()
    prev = a.status
    a.status, a.status_at = status, now
    if status == "applied" and a.applied_at is None:
        a.applied_at = now
        a.people_queued_at = now
    if note:
        a.notes = ((a.notes + "\n") if a.notes else "") + note
    session.add(a)
    session.flush()
    session.add(ApplicationEvent(application_id=a.id, at=now, status_from=prev, status_to=status, by=by, note=note))
    return a


def run(*, now: datetime | None = None, recheck: bool = True, link_check: bool | None = None,
        write_report: bool = True, budget_s: int = 600, redo: bool = False, full: bool = False) -> dict:
    """Make today's list. Idempotent for a day: a second run tops it up to COUNT, never replaces it —
    unless redo, which supersedes the day's untouched suggestions first. full (a Refresh): pick COUNT new
    roles whatever was already marked today."""
    from jobhunter import poller

    init_db()
    now = now or utcnow()
    link_check = LINK_CHECK if link_check is None else link_check
    t0 = time.monotonic()
    res = Result(day=ist_day(now))
    with get_session() as s:
        res.rolled_off = roll_off(s, now)
        res.dropped = drop_failing(s, now)
        superseded = redo_day(s, res.day, now) if redo else 0
        s.commit()
        have = sum(1 for a in s.exec(select(Application).where(Application.day == res.day)).all()
                   if not _replaced(a))
    want = COUNT if full else max(0, COUNT - have)
    if want == 0:
        res.skipped["list already full for today"] = have
        return res.as_dict() | {"already": have}
    for days in (DAYS, WIDEN_DAYS):
        res.days_used = days
        skipped: dict[str, int] = {}
        with get_session() as s:
            picks = candidates(s, now, days, skipped)
        if recheck and picks:
            ids = list({p.company.id for p in picks[:POOL]})
            with get_session() as s:
                boards = list(s.exec(select(AtsBoard.id).where(col(AtsBoard.company_id).in_(ids))).all())
            left = max(60, budget_s - int(time.monotonic() - t0) - 120)
            res.recheck = poller.recheck(boards, budget_s=left) if boards else {"boards": 0}
            skipped = {}
            with get_session() as s:
                picks = candidates(s, now, days, skipped)          # what is still open after the re-read
        res.skipped = skipped | ({"superseded (redo)": superseded} if superseded else {})
        if len(picks) >= want:
            break
    picks = with_visa_slots(picks, want)
    chosen: list[Pick] = []
    links: dict[str, tuple[str, int]] = {}
    pool = picks[: want * 3]
    if link_check and pool:
        links = check_links([p.job.url for p in pool])
    for p in pool:
        _, code = links.get(p.job.url, (p.job.url, None))
        if code in DEAD:
            _skip(res.skipped, f"apply link answered {code}")
            continue
        chosen.append(p)
        if len(chosen) >= want:
            break
    res.links = {"checked": len(links), "dead": sum(1 for _, c in links.values() if c in DEAD),
                 "no_answer": sum(1 for _, c in links.values() if c == 0),
                 "resolved_to_employer": sum(1 for u, (d, _) in links.items() if d != u)}
    with get_session() as s:
        for i, p in enumerate(chosen, have + 1):
            a = s.exec(select(Application).where(Application.job_id == p.job.id)).first()
            prev = a.status if a else None
            if a is None:                           # job_id is unique: a superseded row is reused, not doubled
                a = Application(job_id=p.job.id)
            direct, code = links.get(p.job.url, (p.job.url, None))
            a.company_id, a.status, a.apply_url = p.company.id, "suggested", direct
            a.apply_url_status, a.rank, a.day, a.reason = code, i, res.day, p.reason
            a.suggested_at = a.status_at = now
            s.add(a)
            s.flush()
            s.add(ApplicationEvent(application_id=a.id, at=now, status_from=prev, status_to="suggested",
                                   by="system", note=p.reason))
        s.commit()
    res.picks = chosen
    if write_report:
        res.report = str(write_md(res.day))
    log.info("today10: %s", res.as_dict())
    return res.as_dict()


_refresh_lock = threading.Lock()


def refresh(*, now: datetime | None = None, link_check: bool | None = None, budget_s: int = 240) -> dict:
    """The Apply page's Refresh: other roles in place of the untouched ones. Every live suggestion closes as
    REFRESHED, then a full COUNT is picked from what is still waiting (the boards are not re-read: the
    morning run and the poll ticks keep them current; the apply links are checked). When nothing new is
    waiting the shown list is left as it is."""
    if not _refresh_lock.acquire(blocking=False):
        return {"busy": True, "why": "a refresh is already running"}
    try:
        init_db()
        now = now or utcnow()
        with get_session() as s:
            waiting = len(candidates(s, now, WIDEN_DAYS))       # the shown roles still count as taken here
        if waiting == 0:
            return {"refreshed_away": 0, "picked": 0, "why": "no other role passes the rules right now"}
        n = 0
        with get_session() as s:
            for a in s.exec(select(Application).where(col(Application.status).in_(list(LIVE)))).all():
                _set(s, a, "closed", by="tejmul", note=REFRESHED, now=now)
                n += 1
            s.commit()
        out = run(now=now, recheck=False, link_check=link_check, budget_s=budget_s, full=True)
        return {"refreshed_away": n, "waiting": waiting, **out}
    finally:
        _refresh_lock.release()


def run_and_publish(**kw) -> dict:
    """The 07:30 job: make the list, then push it to GitHub (apply_publish) so the public page has it."""
    from jobhunter import apply_publish

    out = run(**kw)
    return out | {"publish": apply_publish.publish()}


def refresh_and_publish(**kw) -> dict:
    from jobhunter import apply_publish

    out = refresh(**kw)
    if out.get("busy"):
        return out
    return out | {"publish": apply_publish.publish()}


# ------------------------------------------------------------------ reading the list

def _eligibility(job: Job | None, pol: rp.Policy) -> dict:
    """The tag and its evidence line; a region-locked role with a visa route shows the route and the line it rests on."""
    route = visa_route_of(job, pol) if job else None
    if route:
        return {"eligibility": "visa_route", "eligibility_why": f"{route.why} — {route.quote}"}
    return {"eligibility": pol.label, "eligibility_why": pol.why}


def card(a: Application, job: Job | None, company: Company | None, now: datetime | None = None) -> dict:
    """One role as the Apply page shows it."""
    now = now or utcnow()
    pol = rp.classify(job.location, job.description) if job else rp.Policy(rp.UNKNOWN, 0.3, "role gone")
    p = paymod.job_pay(job, company) if job else paymod.Pay(None, None, None, 0)
    when = _when(job) if job else None
    return {
        "id": a.id, "job_id": a.job_id, "company_id": a.company_id, "status": a.status, "rank": a.rank, "day": a.day,
        "company": company.name if company else None,
        "role": job.title if job else None,
        "location": job.location if job else None,
        "pay": pay_text(p),
        "pay_min_usd": p.min_usd, "pay_max_usd": p.max_usd, "pay_source": p.source,
        "upside": paymod.upside(p, pol.eligible),
        **_eligibility(job, pol),
        "posted_at": when.isoformat() if when else None,
        "posted_days": (now - when).days if when else None,
        "reason": a.reason,
        "apply_url": a.apply_url or (job.url if job else None),
        "apply_url_status": a.apply_url_status,
        "closed": bool(job and job.closed_at),
        "suggested_at": a.suggested_at.isoformat() if a.suggested_at else None,
        "applied_at": a.applied_at.isoformat() if a.applied_at else None,
        "people_queued_at": a.people_queued_at.isoformat() if a.people_queued_at else None,
        "people_done_at": a.people_done_at.isoformat() if a.people_done_at else None,
        "notes": a.notes,
    }


def listing(session, *, day: str | None = None, statuses: tuple[str, ...] | None = None, limit: int = 50) -> list[dict]:
    """Today's list (day=None: every live suggestion, newest list first), or any status filter."""
    stmt = select(Application)
    if day:
        stmt = stmt.where(Application.day == day)
    if statuses:
        stmt = stmt.where(col(Application.status).in_(list(statuses)))
    elif not day:
        stmt = stmt.where(col(Application.status).in_(list(LIVE)))
    rows = session.exec(stmt.order_by(col(Application.day).desc(), col(Application.rank))).all()
    if day and not statuses:
        rows = [a for a in rows if not _replaced(a)]
    return [card(a, session.get(Job, a.job_id), session.get(Company, a.company_id) if a.company_id else None)
            for a in rows[:limit]]


def counts(session) -> dict[str, int]:
    out = {k: 0 for k in STATUSES}
    for st in session.exec(select(Application.status)).all():
        out[st] = out.get(st, 0) + 1
    return out


def write_md(day: str) -> Path:
    """data/reports/today10_<day>.md — the same rows and links as the Apply page."""
    REPORT_DIR.mkdir(parents=True, exist_ok=True)
    path = REPORT_DIR / f"today10_{day}.md"
    with get_session() as s:
        cards = listing(s, day=day, limit=COUNT * 2)
    lines = [f"# Today's 10 — {day}", "",
             "Open this morning, posted in the last week (two if the week was thin), fresher software, can hire "
             "from India, pay at or above the floor or not stated, one role a company. Mark each one on the "
             "Apply page (Applied / Skip / Not eligible) or with "
             "`python scripts/run.py today10 mark <id> applied`.", ""]
    if not cards:
        lines.append("_No role passed every rule today._")
    for c in cards:
        posted = f"posted {c['posted_days']}d ago" if c["posted_days"] is not None else "posting date not given"
        lines += [f"## {c['rank']}. {c['role']} — {c['company']}",
                  f"- **Pay:** {c['pay']}{' · ≥ $100k upside' if c['upside'] else ''}",
                  f"- **Eligibility:** {c['eligibility']} — “{(c['eligibility_why'] or '')[:160]}”",
                  f"- **Posted:** {posted} · **Location:** {c['location'] or 'not stated'}",
                  f"- **Why:** {c['reason']}",
                  f"- **Apply here:** {c['apply_url']}",
                  f"- id {c['id']} · status {c['status']}", ""]
    path.write_text("\n".join(lines))
    return path


# ------------------------------------------------------------------ what he did

def mark(app_id: int, status: str, *, by: str = "tejmul", note: str | None = None) -> dict:
    """Applied / Skip / Not eligible (or any later status from an import). Applied queues the company's
    free people search."""
    init_db()
    with get_session() as s:
        a = s.get(Application, app_id)
        if a is None:
            return {"error": f"no application {app_id}"}
        _set(s, a, status, by=by, note=note)
        s.commit()
        out = card(a, s.get(Job, a.job_id), s.get(Company, a.company_id) if a.company_id else None)
    return out


def people_step(limit: int = 2, *, budget_s: int = 300) -> dict:
    """Free people search for companies he applied to (queued, not yet done), oldest first:
    referrals.people_for_company without LinkedIn — GitHub, the site, team pages, web emails, public
    mentions. Paid sources stay behind checkpoint A (backends.paid_allowed)."""
    from jobhunter import referrals

    init_db()
    t0 = time.monotonic()
    with get_session() as s:
        todo = list(s.exec(select(Application).where(col(Application.people_queued_at).is_not(None),
                                                      col(Application.people_done_at).is_(None))
                           .order_by(col(Application.people_queued_at)).limit(limit)).all())
        todo = [(a.id, a.company_id) for a in todo]
    out: dict = {"queued": len(todo), "done": 0, "results": []}
    for app_id, cid in todo:
        if time.monotonic() - t0 > budget_s:
            out["out_of_time"] = True
            break
        r: dict = {"error": "no company"}
        if cid:
            try:
                r = referrals.people_for_company(cid, linkedin=False)
            except Exception as e:  # noqa: BLE001 — one company must not end the step
                r = {"error": f"{type(e).__name__}: {str(e)[:120]}"}
        with get_session() as s:
            a = s.get(Application, app_id)
            a.people_done_at = utcnow()
            s.add(a)
            s.add(ApplicationEvent(application_id=app_id, status_from=a.status, status_to=a.status, by="system",
                                   note=f"people search: before {r.get('before')} after {r.get('after')}"
                                        + (f" error {r['error']}" if r.get("error") else "")))
            s.commit()
        out["done"] += 1
        out["results"].append({"application": app_id, "company_id": cid,
                               **{k: r.get(k) for k in ("before", "after", "channels", "error")}})
    return out


__all__ = ["BUTTONS", "STATUSES", "card", "candidates", "check_links", "counts", "ist_day", "listing", "mark",
           "pay_text", "people_step", "refresh", "refresh_and_publish", "roll_off", "run", "run_and_publish",
           "write_md"]
