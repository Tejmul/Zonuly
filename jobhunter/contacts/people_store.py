"""One save path for every people source of the P10.4 engine (2026-12-07, system docs/P10-PEOPLE-BRIEF-2026-12.md).

A source hands over ``Found`` people with the evidence that ties each one to the company. ``save`` then:

* finds the human already on record — by an identity key (GitHub login, LinkedIn URL, personal site, HF user,
  Bluesky DID, address), the login kept on the row, or the same name at the same company — and refreshes them: the
  evidence row's clock restarts, blanks are filled, an unconfirmed affiliation the new evidence settles is upgraded;
* or adds them through ``guardrails.vet_contact`` (real-name, address and affiliation checks), and only when the
  affiliation check says they are there now (``guardrails.READY``) — a person no source ties to the company is not
  added, whatever else is known about them;
* records each signal in ``contact_evidence`` and each identity key in ``contact_identity``.

Addresses: only one the person or the company *published* (a profile's public address, a page) is offered, with
where it was found (``email_source`` + ``email_proof_url``); the address hooks in ``db`` still decide, and refuse a
name-shaped one. A commit-log address is never an address here — it goes in ``identity_emails``, a key that merges
the same human and is never exported (P10.6, GitHub's acceptable-use terms).
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from datetime import datetime

from sqlmodel import col, select

from jobhunter import guardrails
from jobhunter.contacts import evidence
from jobhunter.db import Company, Contact, ContactIdentity, get_session, init_db, utcnow

log = logging.getLogger(__name__)


@dataclass
class Signal:
    """One piece of evidence: what it is (a ``people.evidence`` source type), where, a short quote, and for a commit
    the date of the commit."""
    source_type: str
    tos_basis: str
    url: str | None = None
    text: str | None = None
    activity_at: datetime | None = None


@dataclass
class Found:
    """A person one source found at one company."""
    name: str | None
    source: str                              # contact.source: github | ats | site | yc-page | hf | …
    channel: str | None = None
    url: str | None = None                   # where they were found (for refusals and the record)
    role: str | None = None
    bio: str | None = None
    login: str | None = None                 # GitHub login
    github: str | None = None
    linkedin: str | None = None
    x_handle: str | None = None
    site_url: str | None = None
    hf_user: str | None = None
    bsky_did: str | None = None
    email: str | None = None                 # a PUBLISHED address only (profile, page), never a commit's
    email_source: str | None = None          # page | github
    email_proof_url: str | None = None
    email_evidence: str | None = None
    identity_emails: list[str] = field(default_factory=list)   # commit-log addresses: keys only
    # what vet_contact / guardrails.affiliation weigh
    name_source: str | None = None
    org_member: bool = False
    employer_claim: str | None = None
    last_commit_at: datetime | None = None
    commit_repo: str | None = None
    team_page: str | None = None
    published_at: str | None = None
    public_mention: str | None = None
    profile_email: bool = False
    signals: list[Signal] = field(default_factory=list)

    def keys(self) -> list[tuple[str, str]]:
        out = []
        if self.login:
            out.append(("github_login", self.login))
        if self.linkedin and "linkedin.com/in/" in self.linkedin:
            out.append(("linkedin_url", self.linkedin))
        if self.site_url:
            out.append(("site_url", self.site_url))
        if self.hf_user:
            out.append(("hf_user", self.hf_user))
        if self.bsky_did:
            out.append(("bsky_did", self.bsky_did))
        for e in [self.email, *self.identity_emails]:
            if e:
                out.append(("email", e))
        return out


class Gap:
    """At most one request every ``seconds`` (per key: a host, an API)."""

    def __init__(self, seconds: float):
        self.seconds = seconds
        self._last: dict[str, float] = {}
        self.calls = 0

    def wait(self, key: str = "") -> None:
        import time

        delay = self._last.get(key, 0.0) + self.seconds - time.monotonic()
        if delay > 0:
            time.sleep(delay)
        self._last[key] = time.monotonic()
        self.calls += 1


UA = "ZoNuLy-people/1.0 (+https://github.com/Tejmul/Zonuly)"


def get_json(url: str, gap: Gap | None = None, key: str = "", **params) -> object | None:
    """GET → JSON, or None on any failure (a dead call must not end a pass)."""
    import httpx

    if gap is not None:
        gap.wait(key)
    try:
        r = httpx.get(url, params=params or None, headers={"User-Agent": UA, "Accept": "application/json"},
                      timeout=20, follow_redirects=True)
    except Exception as e:  # noqa: BLE001
        log.debug("people get %s: %s", url, e)
        return None
    if r.status_code != 200:
        return None
    try:
        return r.json()
    except ValueError:
        return None


def city_lock(company: Company) -> list[str] | None:
    """The location filter for this company's people (2026-10-19): an India company that is not a remote target
    keeps only people in its city. A source whose profiles carry no location cannot honour it and is skipped."""
    from jobhunter.actors.people import city_locations
    from jobhunter.db import is_remote_company

    return None if is_remote_company(company) else city_locations(company.city)


def _name_key(name: str | None) -> str:
    return " ".join((name or "").lower().split())


class _Index:
    """The company's people, findable by key, login and name."""

    def __init__(self, session, company_id: int):
        rows = session.exec(select(Contact).where(Contact.company_id == company_id)).all()
        self.by_id = {r.id: r for r in rows}
        self.by_key: dict[tuple[str, str], Contact] = {}
        self.by_name: dict[str, Contact] = {}
        ids = list(self.by_id)
        for i in range(0, len(ids), 5000):
            for kt, kv, cid in session.exec(select(ContactIdentity.key_type, ContactIdentity.key_value,
                                                   ContactIdentity.contact_id).where(
                    col(ContactIdentity.contact_id).in_(ids[i:i + 5000]))).all():
                self.by_key[(kt, kv)] = self.by_id[cid]
        for r in rows:
            self.remember(r)

    def remember(self, r: Contact, f: Found | None = None) -> None:
        if r.handle and (r.source == "github" or r.github):
            self.by_key.setdefault(("github_login", r.handle.lower()), r)
        if r.github:
            login = r.github.rstrip("/").split("/")[-1]
            if login:
                self.by_key.setdefault(("github_login", login.lower()), r)
        for addr in (r.email, r.email_unverified):
            if addr:
                self.by_key.setdefault(("email", addr.strip().lower()), r)
        if r.linkedin and "linkedin.com/in/" in r.linkedin:
            self.by_key.setdefault(("linkedin_url", evidence._norm_key("linkedin_url", r.linkedin)), r)
        if r.name:
            self.by_name.setdefault(_name_key(r.name), r)
        if f is not None:
            for kt, kv in f.keys():
                self.by_key.setdefault((kt, evidence._norm_key(kt, kv)), r)

    def match(self, f: Found, vetted_name: str | None) -> Contact | None:
        for kt, kv in f.keys():
            hit = self.by_key.get((kt, evidence._norm_key(kt, kv)))
            if hit is not None:
                return hit
        for n in (vetted_name, f.name):
            if n and _name_key(n) in self.by_name:
                return self.by_name[_name_key(n)]
        return None


def _vet(session, company: Company, f: Found) -> dict | None:
    """The guardrails' verdict. A shared inbox on a person's profile (hello@, team@) is dropped and the person
    vetted on the rest — the inbox is a company contact, the person may still be a referrer."""
    g = _vet_once(session, company, f)
    if g and g.get("email_kind") == "generic" and f.name:
        f.email = f.email_source = f.email_proof_url = f.email_evidence = None
        g = _vet_once(session, company, f)
    return g


def _vet_once(session, company: Company, f: Found) -> dict | None:
    return guardrails.vet_contact(
        session, company=company, name=f.name, email_addr=f.email, source=f.source, channel=f.channel or f.source,
        url=f.url, handle=f.login, name_source=f.name_source, org_member=f.org_member,
        employer_claim=f.employer_claim, last_commit_at=f.last_commit_at, commit_repo=f.commit_repo,
        team_page=f.team_page, published_at=f.published_at, public_mention=f.public_mention,
        profile_email=f.profile_email)


def _offer_address(row: Contact, f: Found) -> bool:
    """Put a published address on a person who has none; the db hooks prove or refuse it at flush."""
    if not f.email or row.email or row.email_unverified or not (f.email_source and f.email_proof_url):
        return False
    row.email = f.email.strip().lower()
    row.email_source, row.email_proof_url = f.email_source, f.email_proof_url
    row.email_evidence = (f.email_evidence or f"published at {f.email_proof_url}")[:500]
    return True


def _record(session, row: Contact, f: Found, stats: dict) -> None:
    for s in f.signals:
        evidence.add(session, row.id, s.source_type, tos_basis=s.tos_basis, source_url=s.url, evidence_text=s.text,
                     activity_at=s.activity_at, backfilled=False)
        stats["signals"] += 1
    for kt, kv in f.keys():
        if evidence.add_identity(session, row.id, kt, kv) is not None:
            stats["same_human_elsewhere"] += 1      # the key is on another row: a merge candidate


def save(company_id: int, people: list[Found]) -> dict:
    """Add or refresh these people at this company. Returns counts: added, refreshed, upgraded, skipped (not tied
    to the company, or no real name), addresses offered, signals recorded."""
    from jobhunter.contacts import roles

    init_db()
    stats = {"added": 0, "refreshed": 0, "upgraded": 0, "skipped": 0, "addresses": 0, "signals": 0,
             "same_human_elsewhere": 0}
    if not people:
        return stats
    now = utcnow()
    with get_session() as session:
        company = session.get(Company, company_id)
        if company is None:
            return stats | {"error": f"no company {company_id}"}
        idx = _Index(session, company_id)
        for f in people:
            g = _vet(session, company, f)
            old = idx.match(f, g.get("name") if g else None)
            if old is not None:
                if old.affiliation == "generic" or old.quarantined:
                    stats["skipped"] += 1
                    continue
                if g and g["affiliation"] in guardrails.READY and old.affiliation not in guardrails.READY:
                    old.affiliation, old.affiliation_source = g["affiliation"], g["affiliation_source"]
                    old.affiliation_evidence = g["affiliation_evidence"]
                    stats["upgraded"] += 1
                if g and g["affiliation"] in guardrails.READY:
                    old.affiliation_checked_at = now
                if f.last_commit_at and (not old.last_commit_at or f.last_commit_at > old.last_commit_at):
                    old.last_commit_at = f.last_commit_at
                old.role = old.role or f.role
                old.github = old.github or f.github
                old.handle = old.handle or f.login
                old.linkedin = old.linkedin or f.linkedin
                old.x_handle = old.x_handle or f.x_handle
                if not old.name and g and g.get("name"):
                    old.name, old.name_source = g["name"], g.get("name_source")
                stats["addresses"] += _offer_address(old, f)
                session.add(old)
                session.flush()
                if old.affiliation in guardrails.READY:
                    # evidence counts only for someone the affiliation check places there: a commit alone is
                    # not employment (2026-10-17, a cookbook's outside contributors)
                    _record(session, old, f, stats)
                idx.remember(old, f)
                stats["refreshed"] += 1
                continue
            if g is None or not g.get("name") or g["affiliation"] not in guardrails.READY:
                stats["skipped"] += 1
                continue
            v = roles.classify(f.role or f.bio, name=g.get("name"), email=f.email)
            if v.role_class == "other" and ((f.source == "github" and (f.org_member or f.last_commit_at))
                                            or f.source == "hf"):
                # no title, but they are in the company's GitHub org: an engineer, on that evidence
                v = roles.RoleVerdict("engineer", v.seniority, roles.RANKS.get("engineer", roles.DEFAULT_RANK),
                                      "in the company's GitHub / Hugging Face org", "source")
            row = Contact(
                company_id=company_id, name=g["name"], role=f.role, github=f.github, linkedin=f.linkedin,
                x_handle=f.x_handle, source=f.source, confidence="scraped", handle=g.get("handle") or f.login,
                name_source=g.get("name_source"), employer_claim=f.employer_claim,
                role_class=v.role_class, seniority=v.seniority, referral_rank=v.referral_rank,
                role_evidence=v.evidence, is_recruiter=v.role_class in ("recruiter", "tech_recruiter"),
                classified_at=now, research_notes=f"found by {f.source} at {f.url}"[:500] if f.url else None,
                affiliation=g["affiliation"], affiliation_source=g["affiliation_source"],
                affiliation_evidence=g["affiliation_evidence"], affiliation_checked_at=g["affiliation_checked_at"],
                last_commit_at=f.last_commit_at)
            stats["addresses"] += _offer_address(row, f)
            session.add(row)
            session.flush()
            _record(session, row, f, stats)
            idx.remember(row, f)
            stats["added"] += 1
        company.contacts_found_at = now
        session.add(company)
        session.commit()
    return stats


__all__ = ["Found", "Gap", "Signal", "UA", "city_lock", "get_json", "save"]
