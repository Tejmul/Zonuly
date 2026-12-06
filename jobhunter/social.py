"""The social discovery layer's own pipeline (social brief P9, 2026-12-06): ingest → classify → resolve → hand-off.

**A social post is a lead, never a job.** A post only suggests a company. Nothing here reaches Today's 10 or
the CSV: a signal can at most admit a company and put its board in the hot / warm tier; the poll and the
classifiers decide whether there is a live, open, fresher, software, India-eligible role.

* ``ingest(platform, posts)`` — what every source calls with its posts: the free prefilter (most of a stream
  never gets stored), link parsing (resolver steps 1–2: an ATS link or a company domain, no lookups), the
  rules reading, the confidence score, then one ``social_signal`` row per new post_uri. Below 0.40 the row is
  stored as ``rejected`` with its reason — never deleted.
* ``classify_pending()`` — schedule job ``social.classify``: the rows the model has not read, in batches,
  within ``social.llm_daily_calls``; when the budget is spent they are marked ``llm_model = "rules"``.
* Dedupe: unique on post_uri (a Mastodon federated copy carries the original's uri). Signals are collapsed
  per (company_domain, 14 days) at hand-off: ``same_company(...)`` counts the independent ones.
"""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass, field
from datetime import datetime, timedelta

from sqlmodel import col, select

from jobhunter import CONFIG
from jobhunter.classifiers import social_rules as rules
from jobhunter.db import SocialSignal, get_session, init_db, utcnow
from jobhunter.research import company_resolver as resolver

log = logging.getLogger(__name__)

_S = CONFIG.get("social") or {}
MIN_CONFIDENCE = float(_S.get("min_confidence", rules.MIN_CONFIDENCE))
WINDOW_DAYS = int(_S.get("collapse_days", 14))


@dataclass
class Post:
    """One post as a source hands it over."""
    platform: str                         # bluesky | mastodon | hn | x_api | manual
    uri: str                              # the canonical id: at://…, the toot's `uri`, hn item id, x status id
    text: str
    posted_at: datetime
    author_handle: str | None = None
    author_bio: str | None = None         # the profile text, when the source has it for free
    author_urls: list[str] = field(default_factory=list)    # bio / website field / pinned links
    links: list[str] = field(default_factory=list)          # facet, card and anchor links
    lang: str | None = None
    intent: bool = False                  # the context already says hiring (HN "Who is hiring?" comments)


@dataclass
class Counts:
    seen: int = 0
    kept: int = 0
    stored: int = 0
    rejected: int = 0
    duplicate: int = 0
    dropped: dict = field(default_factory=dict)

    def as_dict(self) -> dict:
        return {"seen": self.seen, "kept": self.kept, "stored": self.stored, "rejected": self.rejected,
                "duplicate": self.duplicate, "dropped": dict(sorted(self.dropped.items(), key=lambda x: -x[1]))}


def read(post: Post) -> SocialSignal | None:
    """A post → an unsaved signal, or None when the prefilter drops it. Pure: no network, no database."""
    links = resolver.links_in(post.text, post.links)
    kept = rules.prefilter(post.text, links, post.lang, intent=post.intent)
    if not kept.keep:
        return None
    res = resolver.resolve(post.text, links=links, bio_urls=post.author_urls)
    reading = rules.classify(post.text, links, intent=post.intent)
    score, why = rules.confidence(post.text, ats_link=res.path == "ats_link", domain=bool(res.domain),
                                  bio=post.author_bio, reading=reading)
    sig = SocialSignal(
        platform=post.platform, post_uri=post.uri, author_handle=post.author_handle,
        author_bio_url=next((u for u in post.author_urls if resolver.company_domain(u)), None),
        posted_at=post.posted_at.replace(tzinfo=None) if post.posted_at.tzinfo else post.posted_at,
        text=post.text[:5000], links_json=json.dumps(links[:20]) if links else None,
        signal_type=reading.signal_type, roles_json=json.dumps(reading.roles) if reading.roles else None,
        remote_scope=reading.remote_scope, job_url=res.job_url, ats_type=res.ats_type, ats_slug=res.ats_slug,
        company_domain=res.domain, resolution_path=res.path, confidence=score, contact_mode=reading.contact_mode,
        company_name=rules.company_from_text(post.text, hn=post.platform == "hn"))
    if score < MIN_CONFIDENCE:
        sig.status, sig.reject_reason = "rejected", f"confidence {score:.2f} < {MIN_CONFIDENCE:.2f} ({'; '.join(why) or 'no evidence'})"
    elif reading.signal_type == "other":
        sig.status, sig.reject_reason = "rejected", "neither hiring, funding nor a launch"
    return sig


def ingest(platform: str, posts: list[Post], *, session=None) -> Counts:
    """Store the posts worth keeping. Idempotent on post_uri."""
    n = Counts()
    sigs: list[SocialSignal] = []
    for p in posts:
        n.seen += 1
        links = resolver.links_in(p.text, p.links)
        k = rules.prefilter(p.text, links, p.lang, intent=p.intent)
        if not k.keep:
            n.dropped[k.reason] = n.dropped.get(k.reason, 0) + 1
            continue
        n.kept += 1
        s = read(p)
        if s is not None:
            sigs.append(s)
    if not sigs:
        return n
    own = session is None
    if own:
        init_db()
        session = get_session()
    try:
        uris = [s.post_uri for s in sigs]
        have = set(session.exec(select(SocialSignal.post_uri).where(col(SocialSignal.post_uri).in_(uris))).all())
        for s in sigs:
            if s.post_uri in have:
                n.duplicate += 1
                continue
            have.add(s.post_uri)
            session.add(s)
            n.stored += 1
            n.rejected += s.status == "rejected"
        session.commit()
    finally:
        if own:
            session.close()
    return n


def same_company(session, domain: str | None, *, now: datetime | None = None, exclude_id: int | None = None) -> list:
    """Other signals about this company domain inside the collapse window (independent = other authors)."""
    if not domain:
        return []
    since = (now or utcnow()) - timedelta(days=WINDOW_DAYS)
    q = select(SocialSignal).where(SocialSignal.company_domain == domain, SocialSignal.posted_at >= since,
                                   SocialSignal.status != "rejected")
    return [s for s in session.exec(q).all() if s.id != exclude_id]


def _apply_label(s: SocialSignal, lab, model: str) -> None:
    """Fold a model label into the signal: only facts the post itself shows (a domain or URL the text carries)."""
    text = (s.text or "").lower()
    if lab.is_hiring:
        s.signal_type = "hiring"
    elif lab.is_funding:
        s.signal_type = "funding"
    elif s.signal_type == "hiring":
        s.signal_type = "other"
    if lab.company_name and not s.company_name:
        s.company_name = lab.company_name.strip()[:120]
    if lab.company_domain and not s.company_domain and lab.company_domain in text \
            and resolver.company_domain("https://" + lab.company_domain):
        s.company_domain = resolver.company_domain("https://" + lab.company_domain)
        s.resolution_path = s.resolution_path or "bio"
    if lab.job_url and not s.job_url and lab.job_url.lower() in text:
        s.job_url = lab.job_url
    if lab.roles:
        s.roles_json = json.dumps(sorted({r.strip().lower() for r in lab.roles if r.strip()})[:8])
    s.remote_scope = lab.remote_scope or s.remote_scope
    s.contact_mode = lab.contact_mode or s.contact_mode
    s.llm_model = model
    reading = rules.Reading(signal_type=s.signal_type, roles=json.loads(s.roles_json or "[]"),
                            funding=lab.is_funding)
    score, why = rules.confidence(s.text, ats_link=s.resolution_path == "ats_link", domain=bool(s.company_domain),
                                  reading=reading)
    s.confidence = score
    if s.status == "new" and (score < MIN_CONFIDENCE or s.signal_type == "other"):
        s.status = "rejected"
        s.reject_reason = ("model: neither hiring, funding nor a launch" if s.signal_type == "other"
                           else f"confidence {score:.2f} < {MIN_CONFIDENCE:.2f} after the model ({'; '.join(why)})")


def classify_pending(limit: int = 200, *, label=None) -> dict:
    """schedule job social.classify: model labels for unread signals, within the daily budget; the rest
    keep their rules reading and are marked llm_model='rules'. `label` is for tests."""
    from jobhunter.classifiers import social_post_llm as llm

    init_db()
    label = label or llm.label
    out = {"read": 0, "labelled": 0, "rules": 0, "calls": 0, "rejected": 0}
    with get_session() as s:
        rows = s.exec(select(SocialSignal).where(col(SocialSignal.llm_model).is_(None), SocialSignal.status == "new")
                      .order_by(col(SocialSignal.confidence).desc(), col(SocialSignal.id)).limit(limit)).all()
        out["read"] = len(rows)
        for i in range(0, len(rows), llm.BATCH):
            batch = rows[i:i + llm.BATCH]
            labels, model = label([r.text for r in batch])
            out["calls"] += labels is not None
            for r, lab in zip(batch, labels or [None] * len(batch)):
                if lab is None:
                    r.llm_model = "rules"
                    out["rules"] += 1
                else:
                    _apply_label(r, lab, model)
                    out["labelled"] += 1
                    out["rejected"] += r.status == "rejected"
                s.add(r)
            s.commit()
            if labels is None:
                out["fallback"] = model
                for r in rows[i + llm.BATCH:]:            # budget spent: the rest are rules-only
                    r.llm_model = "rules"
                    s.add(r)
                    out["rules"] += 1
                s.commit()
                break
    return out


__all__ = ["Post", "Counts", "read", "ingest", "classify_pending", "same_company"]
