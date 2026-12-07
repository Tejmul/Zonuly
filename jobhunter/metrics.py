"""One definition per number the dashboard shows (2026-12-05).

Before this, "people with an address" was 52,377 on the Dashboard (proved + unproved), 6,659 on
Leads (ready referrers, proved + unproved) and 1.5% of companies on Scraping health (proved only).
Every page now calls these functions; none counts with its own SQL.

THE definition: a person HAS AN ADDRESS when `contact.email` is set. That column holds only an
address proved deliverable (db._only_verified_addresses) and found somewhere real
(db._no_unproved_source, jobhunter/email_proof.py). `contact.email_unverified` is a hint waiting
for a check: it is never mailed, never shown and never counted as an address.

2026-12-05, review issue 9 — every number a page shows, named and defined here:

  people_total          every person found (quarantined headings are not people)
  referrals             people with an email in the database, proved or found — the Dashboard's
                        "Referrals" (Tejmul, 2026-12-05); only people_with_address are ever mailed
  ready_referrers       people confirmed at the company now who could refer (guardrails.is_ready),
                        at a tracked or active company — the Leads page's "Ready referrers"
  people_with_address   people with a proved, mailable address
  verified_addresses    the same number: every stored address is proved, there is no other kind
  companies_scraped_all every company row ever written — duplicates, junk and merged rows included
  companies_tracked     companies the app follows: active, not a reject or overrated (unless on a
                        hand-picked list) — the Companies page's "tracked"
  companies_complete    tracked AND complete (website, description, hiring proof, a ready referrer
                        with an address) — the Dashboard's companies and the Companies list
  companies_being_filled tracked AND not complete yet
  companies_with_address companies with a person who has a proved address

Pages label them by these names: "55,049 people found · 21,197 ready to ask" is people_total ·
ready_referrers, never one number under the other's name.
"""

from __future__ import annotations

from sqlalchemy import func
from sqlmodel import col, select

from jobhunter.db import Company, Contact

#: A row that is a person: not a page heading or format example quarantined by
#: guardrails.lead_name (issue 3, 2026-12-05). Every count of people starts here.
IS_PERSON = col(Contact.quarantined).is_not(True)
#: SQL form of the definition, for queries.
HAS_ADDRESS = IS_PERSON & col(Contact.email).is_not(None) & (func.trim(Contact.email) != "")


def has_address(contact: Contact) -> bool:
    """A proved, mailable address on `contact.email` — the only kind shown or counted."""
    return bool((contact.email or "").strip()) and not contact.quarantined


def shown_address(contact: Contact) -> str | None:
    """The address a page may show for this person: the proved one, else nothing."""
    return (contact.email or "").strip() or None


def people_total(session) -> int:
    """Every person found, at any company, with or without an address (quarantined rows are not people)."""
    return session.exec(select(func.count()).select_from(Contact).where(IS_PERSON)).one()


def people_with_address(session) -> int:
    """People with a proved, mailable address (`contact.email` set)."""
    return session.exec(select(func.count()).select_from(Contact).where(HAS_ADDRESS)).one()


def companies_with_address(session) -> int:
    """Companies with at least one person who has a proved, mailable address."""
    return session.exec(select(func.count(func.distinct(Contact.company_id))).where(HAS_ADDRESS)).one()


def address_counts_by_company(session) -> dict[int, int]:
    """company_id -> people there with a proved, mailable address."""
    return dict(session.exec(select(Contact.company_id, func.count()).where(HAS_ADDRESS)
                             .group_by(Contact.company_id)).all())


def referrals(session) -> int:
    """People with an email in the database: a proved one (contact.email) or one found but not
    proved yet (contact.email_unverified). The Dashboard's "Referrals" — Tejmul, 2026-12-05:
    "these are the total emails we have right now, so these are all kind of referrals". Only the
    proved ones (people_with_address) are ever sent to."""
    return session.exec(select(func.count()).select_from(Contact).where(
        IS_PERSON, col(Contact.email).is_not(None) | col(Contact.email_unverified).is_not(None))).one()


def verified_addresses(session) -> int:
    """Proved addresses. Equal to people_with_address by construction: contact.email holds only a
    proved address (db._only_verified_addresses), so "verified" is not a second category."""
    return people_with_address(session)


def ready_referrers(session) -> int:
    """People who could be asked for a referral now: confirmed at the company (affiliation
    verified- or likely-current), a person not an inbox, not do-not-contact (guardrails.is_ready),
    at an active company. An address is NOT required — that is people_with_address."""
    from jobhunter import guardrails

    active = set(session.exec(select(Company.id).where(col(Company.status).is_(None))).all())
    rows = session.exec(select(Contact).where(IS_PERSON, col(Contact.affiliation).in_(guardrails.READY))).all()
    return sum(1 for p in rows if p.company_id in active and guardrails.is_ready(p))


#: SQL form of is_tracked.
TRACKED = col(Company.status).is_(None) & (
    col(Company.list_key).is_not(None)
    | ((col(Company.overrated).is_(None) | (Company.overrated == False))  # noqa: E712
       & (col(Company.tier).is_(None) | (Company.tier != "reject"))))


def is_tracked(c: Company) -> bool:
    """A company the app follows: active (no merged / quarantined / below-pay-bar status), and not a
    reject or overrated — unless a hand-picked list names it."""
    if c.status is not None:
        return False
    return bool(c.list_key) or (not c.overrated and (c.tier or "unknown") != "reject")


def companies_scraped_all(session) -> int:
    """Every company row ever written, duplicates, junk names and merged rows included."""
    return session.exec(select(func.count()).select_from(Company)).one()


def companies_tracked(session) -> int:
    """Companies the app follows (is_tracked): complete + being filled."""
    return session.exec(select(func.count()).select_from(Company).where(TRACKED)).one()


def companies_held_back(session) -> int:
    """Company rows the app does not track (2026-12-07): merged, quarantined, below the pay bar, rejected,
    overrated — listed on the Companies page's Held back tab. scraped_all = tracked + held_back."""
    return session.exec(select(func.count()).select_from(Company).where(~TRACKED)).one()


def companies_complete(session) -> int:
    """Tracked companies that pass the complete bar (guardrails.complete_bar): website, a
    description that passes, hiring proof, a ready referrer with an address."""
    return session.exec(select(func.count()).select_from(Company).where(TRACKED, Company.complete == True)).one()  # noqa: E712


def companies_being_filled(session) -> int:
    """Tracked companies not complete yet."""
    return session.exec(select(func.count()).select_from(Company).where(
        TRACKED, (col(Company.complete).is_(None)) | (Company.complete == False))).one()  # noqa: E712


def all_metrics(session) -> dict[str, int]:
    """Every named metric at once — what /api/metrics returns and the cross-page test compares."""
    return {
        "people_total": people_total(session),
        "referrals": referrals(session),
        "ready_referrers": ready_referrers(session),
        "people_with_address": people_with_address(session),
        "verified_addresses": verified_addresses(session),
        "companies_scraped_all": companies_scraped_all(session),
        "companies_tracked": companies_tracked(session),
        "companies_held_back": companies_held_back(session),
        "companies_complete": companies_complete(session),
        "companies_being_filled": companies_being_filled(session),
        "companies_with_address": companies_with_address(session),
    }


# ------------------------------------------------------------------ runs and the funnel (2026-12-06, WP2)
#
# Monitoring reads these, never its own SQL: what each source did (scrape_run), what it found
# first (company.first_seen_*), and how far companies get down the pipeline.

def new_companies_since(session, since) -> int:
    """Company rows first seen at or after `since` (a backfilled first-seen date is old, so it never counts)."""
    from jobhunter.db import Company

    return session.exec(select(func.count()).select_from(Company).where(
        col(Company.first_seen_at) >= since, col(Company.first_seen_backfilled).is_not(True))).one()


# ---------------------------------------------------------------- freshness (2026-12-06, master brief P1)

def _job_is_open():
    from jobhunter.db import Job

    return col(Job.closed_at).is_(None)


def roles_open(session) -> int:
    """Roles not closed by the freshness poll (a role no board ever confirmed counts as open)."""
    from jobhunter.db import Job

    return session.exec(select(func.count()).select_from(Job).where(_job_is_open())).one()


def roles_closed(session) -> int:
    from jobhunter.db import Job

    return session.exec(select(func.count()).select_from(Job).where(col(Job.closed_at).is_not(None))).one()


def roles_new_today(session, now, hours: int | None = None) -> int:
    """'New today': open roles whose posted_at (else first_seen_at) is within the last 24 h."""
    from datetime import timedelta

    from jobhunter import CONFIG
    from jobhunter.db import Job

    hours = hours or int((CONFIG.get("freshness") or {}).get("new_today_hours", 24))
    since = now - timedelta(hours=hours)
    when = func.coalesce(Job.posted_at, Job.first_seen_at)
    return session.exec(select(func.count()).select_from(Job).where(_job_is_open(), when >= since,
                                                                     col(Job.first_seen_backfilled).is_not(True))).one()


def boards_by_ats(session) -> dict[str, dict[str, int]]:
    """ats -> status -> boards (ats_board)."""
    from jobhunter.db import AtsBoard

    out: dict[str, dict[str, int]] = {}
    for ats, status, n in session.exec(select(AtsBoard.ats, AtsBoard.status, func.count())
                                       .group_by(AtsBoard.ats, AtsBoard.status)).all():
        out.setdefault(ats, {})[status] = n
    return out


def unique_companies_by_source(session, since) -> dict[str, int]:
    """first_seen_source -> companies it found first since `since`. Each company counts for exactly
    one source, so the shares add up to 100% — the number every source is judged by."""
    from jobhunter.db import Company

    rows = session.exec(select(Company.first_seen_source, func.count()).where(
        col(Company.first_seen_at) >= since, col(Company.first_seen_backfilled).is_not(True))
        .group_by(Company.first_seen_source)).all()
    return {(src or "unknown"): n for src, n in rows}


def run_stats(session, since, *, source: str | None = None) -> dict[str, dict]:
    """source -> its runs since `since`: counts by status, items fetched / new / updated, companies
    admitted / first found, errors, average duration, and the newest run (scrape_run)."""
    from jobhunter.db import ScrapeRun

    q = select(ScrapeRun).where(col(ScrapeRun.started_at) >= since)
    if source:
        q = q.where(ScrapeRun.source == source)
    out: dict[str, dict] = {}
    for r in session.exec(q.order_by(ScrapeRun.started_at)).all():
        d = out.setdefault(r.source, {"kind": r.kind, "runs": 0, "ok": 0, "partial": 0, "failed": 0, "skipped": 0,
                                      "running": 0, "fetched": 0, "new_items": 0, "updated_items": 0,
                                      "admitted_companies": 0, "unique_admitted_companies": 0, "errors": 0,
                                      "_dur": [], "last_started_at": None, "last_status": None})
        d["runs"] += 1
        d[r.status] = d.get(r.status, 0) + 1
        for k in ("fetched", "new_items", "updated_items", "admitted_companies", "unique_admitted_companies", "errors"):
            d[k] += int(getattr(r, k) or 0)
        if r.duration_s is not None and r.status != "skipped":
            d["_dur"].append(r.duration_s)
        d["last_started_at"], d["last_status"], d["kind"] = r.started_at, r.status, r.kind
    for d in out.values():
        dur = d.pop("_dur")
        d["avg_duration_s"] = round(sum(dur) / len(dur), 1) if dur else None
    return out


def new_items_by_day(session, since, *, source: str | None = None) -> dict[str, dict[str, int]]:
    """source -> {YYYY-MM-DD (UTC): new items that day} — the sparklines."""
    from jobhunter.db import ScrapeRun

    day = func.substr(ScrapeRun.started_at, 1, 10)
    q = select(ScrapeRun.source, day, func.sum(ScrapeRun.new_items)).where(col(ScrapeRun.started_at) >= since)
    if source:
        q = q.where(ScrapeRun.source == source)
    out: dict[str, dict[str, int]] = {}
    for src, d, n in session.exec(q.group_by(ScrapeRun.source, day)).all():
        out.setdefault(src, {})[str(d)] = int(n or 0)
    return out


def last_export(session, since=None):
    """The newest export run that wrote a file (scrape_run kind=export, not skipped), or None."""
    from jobhunter.db import ScrapeRun

    q = select(ScrapeRun).where(ScrapeRun.kind == "export", col(ScrapeRun.status).in_(("ok", "partial")),
                                ScrapeRun.source != "csv.import_results")      # reading results writes no file
    if since is not None:
        q = q.where(col(ScrapeRun.started_at) >= since)
    return session.exec(q.order_by(col(ScrapeRun.started_at).desc()).limit(1)).first()


def _pay_floor_lpa() -> float:
    """The global pay floor (USD a year, brief §0: ~$24K) in ₹ LPA, for postings stored in LPA."""
    from jobhunter import CONFIG

    t = CONFIG.get("targeting") or {}
    floor_usd = float(((t.get("pay_usd") or {}).get("floor")) or 24000)
    usd_inr = float((CONFIG.get("search") or {}).get("usd_to_inr") or 88)
    return floor_usd * usd_inr / 100000


def new_high_pay_companies(session, since, limit: int = 20) -> list[dict]:
    """Companies first seen since `since` whose best stated pay reaches the target (~$50K a year,
    targeting.pay_usd.target), or, in Bengaluru / Hyderabad, the ₹20 LPA proof — best pay first.
    Provisional until WP4 stores pay in USD: postings are read from their ₹ LPA figure."""
    from jobhunter import CONFIG, india
    from jobhunter.db import Company, Job

    t = CONFIG.get("targeting") or {}
    usd_inr = float((CONFIG.get("search") or {}).get("usd_to_inr") or 88)
    target_lpa = float(((t.get("pay_usd") or {}).get("target")) or 50000) * usd_inr / 100000
    cos = session.exec(select(Company).where(col(Company.first_seen_at) >= since,
                                             col(Company.first_seen_backfilled).is_not(True))).all()
    if not cos:
        return []
    ids = [c.id for c in cos]
    best = dict(session.exec(select(Job.company_id, func.max(Job.salary_max_lpa))
                             .where(col(Job.company_id).in_(ids)).group_by(Job.company_id)).all())
    out = []
    for c in cos:
        lpa = float(best.get(c.id) or 0)
        india_ok = (c.city or "").strip().lower() in ("bengaluru", "bangalore", "hyderabad") and india.pay_proved(c)[0]
        if lpa >= target_lpa or india_ok:
            out.append({"id": c.id, "name": c.name, "best_pay_lpa": lpa or c.ppo_lpa,
                        "best_pay_usd": round(lpa * 100000 / usd_inr) if lpa else None,
                        "first_seen_source": c.first_seen_source, "first_seen_at": c.first_seen_at})
    out.sort(key=lambda r: -(r["best_pay_lpa"] or 0))
    return out[:limit]


#: (key, label, provisional note) — provisional steps change definition when WP4 / WP6 land.
FUNNEL_STEPS = (
    ("discovered", "Discovered", None),
    ("live_board", "Live board", "a board the freshness poll read complete (ats_board live), or open roles from a feed"),
    ("eng_role", "Open engineering role", None),
    ("fresher_role", "Fresher role open", None),
    ("india_eligible", "Can hire from India", "remote_policy india_explicit or worldwide"),
    ("pay_ok", "Pay ok", "a fresher India-eligible role whose pay is at or above the floor, or not stated"),
    ("proved_contact", "Has a contact", "a person with a proved address"),
    ("in_csv", "In a CSV", None),
    ("applied", "Applied", "Today's 10 → Applied (application table)"),
    ("referral_asked", "Referral asked", "an applied CSV row he sent, or anyone there mailed"),
)


def funnel(session) -> list[dict]:
    """The pipeline as nested company sets, each step a subset of the one before (master brief P8):
    discovered → live board → open engineering role → fresher → India-eligible → pay ok → has contact →
    in a CSV → applied → referral asked. Each step: count and the drop-off from the step before."""
    from jobhunter import fresher
    from jobhunter import pay as paymod
    from jobhunter import remote_policy as rp
    from jobhunter.db import Application, AtsBoard, Company, CsvBatchContact, Email, Job

    cos = {c.id: c for c in session.exec(select(Company)).all()}
    steps: dict[str, set[int]] = {"discovered": set(cos)}
    open_jobs = session.exec(select(Job).where(_job_is_open(), col(Job.company_id).is_not(None))).all()
    live = set(session.exec(select(AtsBoard.company_id).where(AtsBoard.status == "live")).all())
    steps["live_board"] = steps["discovered"] & (live | {j.company_id for j in open_jobs})
    eng = [j for j in open_jobs if j.company_id in steps["live_board"] and fresher.engineering_title(j.title)
           and not j.title_issue]
    steps["eng_role"] = {j.company_id for j in eng}
    fr = [j for j in eng if fresher.eligible(j)]
    steps["fresher_role"] = {j.company_id for j in fr}
    elig = [j for j in fr if (j.remote_policy or rp.classify(j.location, j.description).label) in rp.ELIGIBLE]
    steps["india_eligible"] = {j.company_id for j in elig}
    steps["pay_ok"] = {j.company_id for j in elig
                       if paymod.verdict(paymod.job_pay(j, cos.get(j.company_id))) != "below"}
    steps["proved_contact"] = steps["pay_ok"] & set(address_counts_by_company(session))
    batched = set(session.exec(select(CsvBatchContact.company_id).where(
        col(CsvBatchContact.company_id).is_not(None))).all())
    batched |= set(session.exec(select(Contact.company_id).join(
        CsvBatchContact, CsvBatchContact.contact_id == Contact.id)).all())
    steps["in_csv"] = steps["proved_contact"] & batched
    applied_rows = session.exec(select(Application).where(col(Application.applied_at).is_not(None))).all()
    steps["applied"] = steps["in_csv"] & {a.company_id for a in applied_rows}
    asked = {a.company_id for a in applied_rows if a.status not in ("applied", "suggested", "skipped")}
    asked |= set(session.exec(select(Contact.company_id).where(col(Contact.mailed_by_tejmul_at).is_not(None))).all())
    asked |= set(session.exec(select(Email.company_id).where(col(Email.status).in_(("sent", "replied")))).all())
    steps["referral_asked"] = steps["applied"] & asked
    out, prev = [], None
    for key, label, note in FUNNEL_STEPS:
        n = len(steps[key])
        out.append({"key": key, "label": label, "count": n, "provisional": note,
                    "drop_pct": (round(100 * (1 - n / prev), 1) if prev else None)})
        prev = n
    return out


__all__ = ["HAS_ADDRESS", "people_evidence", "companies_held_back", "IS_PERSON", "TRACKED", "address_counts_by_company", "all_metrics",
           "companies_being_filled", "companies_complete", "companies_scraped_all", "companies_tracked",
           "companies_with_address", "has_address", "is_tracked", "people_total", "people_with_address", "referrals",
           "ready_referrers", "shown_address", "verified_addresses",
           "FUNNEL_STEPS", "funnel", "last_export", "new_companies_since", "new_high_pay_companies", "new_items_by_day", "run_stats",
           "unique_companies_by_source"]


def bounce_level(rate: float | None) -> str | None:
    """P5: amber above 3 %, red above 5 % (config csv.bounce_amber / bounce_red)."""
    from jobhunter import CONFIG

    if rate is None:
        return None
    c = CONFIG.get("csv") or {}
    return ("red" if rate > float(c.get("bounce_red", 0.05)) else
            "amber" if rate > float(c.get("bounce_amber", 0.03)) else "ok")


def last_reported_batch(session) -> int | None:
    """The newest CSV batch his n8n results were imported for."""
    from jobhunter.db import CsvBatchContact

    return session.exec(select(func.max(CsvBatchContact.batch_n))
                        .where(col(CsvBatchContact.result).is_not(None))).first()


def bounce_rate_by_status(session, batch_n: int | None = None) -> dict[str, dict]:
    """P5: of the CSV rows his n8n flow reported on (scripts/import_send_results.py), how many bounced —
    verified addresses apart from found ones; one batch when `batch_n` is given. rate is None until a row of
    that kind has a result; level is ok | amber | red."""
    from jobhunter.db import CsvBatchContact

    out: dict[str, dict] = {}
    q = (select(CsvBatchContact.email_status, CsvBatchContact.result, func.count())
         .where(col(CsvBatchContact.result).is_not(None)))
    if batch_n is not None:
        q = q.where(CsvBatchContact.batch_n == batch_n)
    rows = session.exec(q.group_by(CsvBatchContact.email_status, CsvBatchContact.result)).all()
    for status, result, n in rows:
        d = out.setdefault(status or "unknown", {"reported": 0, "bounced": 0, "rate": None})
        d["reported"] += n
        d["bounced"] += n if result == "bounced" else 0
    for d in out.values():
        d["rate"] = round(d["bounced"] / d["reported"], 3) if d["reported"] else None
        d["level"] = bounce_level(d["rate"])
    for k in ("verified", "found"):
        out.setdefault(k, {"reported": 0, "bounced": 0, "rate": None, "level": None})
    return out


def people_evidence(session) -> dict:
    """P10.5 / P10.12: evidence rows by source type, contacts at or over people.ready_at, companies at or over
    people.coverage_stop, and companies with any coverage."""
    from jobhunter.contacts import evidence as ev
    from jobhunter.db import ContactEvidence

    by_type = dict(session.exec(select(ContactEvidence.source_type, func.count())
                                .group_by(ContactEvidence.source_type)).all())
    ready = session.exec(select(func.count()).select_from(Contact)
                         .where(col(Contact.employment_confidence) >= ev.READY_AT)).one()
    covered = session.exec(select(func.count()).select_from(Company)
                           .where(col(Company.people_coverage) >= ev.COVERAGE_STOP)).one()
    some = session.exec(select(func.count()).select_from(Company).where(col(Company.people_coverage) > 0)).one()
    return {"evidence_by_type": by_type, "contacts_ready": ready, "companies_covered": covered,
            "companies_with_some_coverage": some}
