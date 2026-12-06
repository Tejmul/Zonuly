"""Which company is a social post about? (social brief P9.2, 2026-12-06) — shared by every social source.

In this order, the step that worked recorded as `path`:

1. ``ats_link`` — a hosted job board in the post's links: Ashby, Greenhouse, Lever, Workable, Rippling, Gem,
   Pinpoint, Teamtailor, Personio, Breezy, BambooHR careers (careers_ats.detect_ats, the one parser every
   seed uses), plus ``ycombinator.com/companies/<slug>/jobs`` and ``wellfound.com/company/<slug>``. Gives
   the ATS and slug directly, with no model.
2. ``bio`` — a company domain from a link in the post, else from the author's bio / website field.
3. ``mention`` — an ``@company`` in the post, through that account's bio or website (a lookup the source
   provides; Bluesky and Mastodon profiles are public).
4. ``search`` — last resort: one keyless search for ``"<name>" careers`` (research.web, KEYLESS only; a paid
   backend only after checkpoint A).

A domain is the registered domain (admission.registrable). Link shorteners, link-in-bio pages, social
networks, code hosts, job boards and news sites are never a company's domain.

Records only: this reads text and, for step 3/4, one lookup. It writes nothing.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Callable

from jobhunter import admission

URL_RX = re.compile(r"https?://[^\s<>\"'()\[\]{}]+", re.I)
YC_RX = re.compile(r"(?:www\.)?ycombinator\.com/companies/([A-Za-z0-9_-]+)(?:/jobs)?", re.I)
MENTION_RX = re.compile(r"(?<![\w@])@([A-Za-z0-9_.-]{2,60}(?:@[A-Za-z0-9.-]+)?)")

#: never a company's own domain
NOT_COMPANY = {
    # shorteners and link-in-bio pages
    "bit.ly", "t.co", "tinyurl.com", "buff.ly", "ow.ly", "lnkd.in", "goo.gl", "rebrand.ly", "cutt.ly", "is.gd",
    "shorturl.at", "linktr.ee", "linktree.com", "beacons.ai", "bio.link", "lnk.bio", "carrd.co", "about.me",
    "msha.ke", "taplink.cc", "solo.to", "hoo.be", "campsite.bio", "linkin.bio", "bento.me", "withkoji.com",
    # social networks and chat
    "bsky.app", "bsky.social", "x.com", "twitter.com", "threads.net", "instagram.com", "facebook.com",
    "linkedin.com", "mastodon.social", "hachyderm.io", "fosstodon.org", "mas.to", "tiktok.com",
    "youtube.com", "youtu.be", "reddit.com", "discord.gg", "discord.com", "t.me", "telegram.me", "whatsapp.com",
    "substack.com", "medium.com", "threads.com", "joinmastodon.org", "fediverse.to",
    # code hosts, docs, forms and big platforms
    "github.com", "github.io", "gitlab.com", "notion.so", "notion.site", "google.com", "docs.google.com",
    "forms.gle", "typeform.com", "airtable.com", "calendly.com", "cal.com", "huggingface.co", "arxiv.org",
    "producthunt.com", "apple.com", "play.google.com", "wikipedia.org", "archive.org",
    # job boards and aggregators (a post linking one says nothing about who is hiring)
    "ycombinator.com", "news.ycombinator.com", "wellfound.com", "angel.co", "indeed.com", "glassdoor.com",
    "workatastartup.com", "remoteok.com", "weworkremotely.com", "himalayas.app", "otta.com", "welcometothejungle.com",
    "greenhouse.io", "lever.co", "ashbyhq.com", "workable.com", "rippling.com", "gem.com", "pinpointhq.com",
    "teamtailor.com", "personio.de", "personio.com", "breezy.hr", "bamboohr.com", "smartrecruiters.com",
    "recruitee.com", "jobs.ashbyhq.com", "hnhiring.com", "builtin.com",
    # job-board bots on Mastodon / Bluesky: their card links point at the board, not the company (2026-12-06)
    "jobsfordevelopers.com", "jobrxiv.org", "remotive.com", "jobicy.com", "arbeitnow.com", "jooble.org",
    "linkedin.com", "lnkd.in", "dice.com", "monster.com", "ziprecruiter.com", "simplyhired.com",
    "careerbuilder.com", "naukri.com", "instahyre.com", "cutshort.io", "foundit.in", "hirist.tech",
    # ATS and HR-suite hosts the resolver cannot turn into a board slug (a shortener or a tenant host)
    "grnh.se", "myworkdayjobs.com", "workday.com", "icims.com", "jobvite.com", "applytojob.com", "jazzhr.com",
    "paylocity.com", "ultipro.com", "adp.com", "taleo.net", "successfactors.com", "oraclecloud.com",
    "dover.com", "jobs.dover.com", "trinethire.com", "paycomonline.net", "recruiting.paylocity.com",
    "join.com", "homerun.co", "factorialhr.com", "zohorecruit.com", "keka.com", "darwinbox.in",
    # news
    "techcrunch.com", "bloomberg.com", "reuters.com", "theverge.com", "forbes.com", "businessinsider.com",
    "economictimes.indiatimes.com", "indiatimes.com", "yourstory.com", "inc42.com", "crunchbase.com",
}


@dataclass
class Resolution:
    path: str | None = None                  # ats_link | bio | mention | search
    ats_type: str | None = None
    ats_slug: str | None = None
    job_url: str | None = None
    domain: str | None = None
    name: str | None = None
    links: list[str] = field(default_factory=list)

    @property
    def resolved(self) -> bool:
        return bool(self.path)


def links_in(text: str | None, extra: list[str] | None = None) -> list[str]:
    """Every http(s) link in the text plus `extra` (facet / card links), trailing punctuation trimmed, deduped."""
    out: list[str] = []
    for u in [*(URL_RX.findall(text or "")), *(extra or [])]:
        u = (u or "").strip().rstrip(".,;:!?…)")
        if u and u not in out:
            out.append(u)
    return out


def ats_of(url: str) -> tuple[str, str] | None:
    """(ats, slug) for a hosted job board, a YC company page or a Wellfound company page."""
    m = YC_RX.search(url or "")
    if m and m.group(1).lower() not in ("jobs", "founders", "industry", "location", "batch"):
        return "yc", m.group(1)
    from jobhunter.scrapers.careers_ats import detect_ats

    hit = detect_ats(url)
    if hit and hit[0] == "bamboohr" and "/careers" not in url.lower():
        return None                           # a BambooHR host that is not a careers page
    return hit


def company_domain(url: str | None) -> str | None:
    """The registered domain of a link when it can be a company's own site, else None."""
    host = admission.host_of(url or "")
    if not host:
        return None
    reg = admission.registrable(host) or host
    reg = reg.lower()
    if reg in NOT_COMPANY or host.lower() in NOT_COMPANY or any(host.lower().endswith("." + d) for d in NOT_COMPANY):
        return None
    if ats_of(url or ""):
        return None
    return reg


def resolve(text: str, *, links: list[str] | None = None, bio_urls: list[str] | None = None,
            name: str | None = None, lookup_handle: Callable[[str], list[str]] | None = None,
            search: Callable[[str], list[str]] | None = None) -> Resolution:
    """Steps 1–4. `lookup_handle(handle)` returns the URLs on that account's profile (bio, website field);
    `search(query)` returns result URLs. Both are optional — without them steps 3 and 4 are skipped."""
    found = links_in(text, links)
    r = Resolution(links=found, name=name)
    for u in found:                                            # 1. an ATS / YC / Wellfound link
        hit = ats_of(u)
        if hit:
            r.path, (r.ats_type, r.ats_slug), r.job_url = "ats_link", hit, u
            r.domain = next((d for d in (company_domain(x) for x in found) if d), None)
            return r
    for u in found + list(bio_urls or []):                     # 2. a company domain: post links, then bio
        d = company_domain(u)
        if d:
            r.path, r.domain = "bio", d
            r.job_url = u if u in found and re.search(r"career|jobs?|join|hiring|work-with-us", u, re.I) else None
            return r
    if lookup_handle:                                          # 3. an @company mention
        for handle in MENTION_RX.findall(text or "")[:3]:
            try:
                urls = lookup_handle(handle) or []
            except Exception:  # noqa: BLE001 — a profile that will not load is a miss
                urls = []
            for u in urls:
                hit = ats_of(u)
                if hit:
                    r.path, (r.ats_type, r.ats_slug), r.job_url = "mention", hit, u
                    return r
                d = company_domain(u)
                if d:
                    r.path, r.domain = "mention", d
                    return r
    if search and name:                                        # 4. one search, last resort
        try:
            urls = search(f'"{name}" careers') or []
        except Exception:  # noqa: BLE001
            urls = []
        for u in urls[:5]:
            hit = ats_of(u)
            if hit:
                r.path, (r.ats_type, r.ats_slug), r.job_url = "search", hit, u
                return r
            d = company_domain(u)
            if d and admission.host_fits_name(name, d):
                r.path, r.domain = "search", d
                return r
    return r


__all__ = ["Resolution", "resolve", "links_in", "ats_of", "company_domain", "NOT_COMPANY"]
