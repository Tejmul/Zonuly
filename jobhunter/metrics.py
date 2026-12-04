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
        "companies_complete": companies_complete(session),
        "companies_being_filled": companies_being_filled(session),
        "companies_with_address": companies_with_address(session),
    }


__all__ = ["HAS_ADDRESS", "IS_PERSON", "TRACKED", "address_counts_by_company", "all_metrics",
           "companies_being_filled", "companies_complete", "companies_scraped_all", "companies_tracked",
           "companies_with_address", "has_address", "is_tracked", "people_total", "people_with_address", "referrals",
           "ready_referrers", "shown_address", "verified_addresses"]
