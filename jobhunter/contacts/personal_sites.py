"""Personal sites of people already tied to the company (P10.4 source 4, 2026-12-07).

The sites come from the people themselves: the blog link on their GitHub profile, a custom-domain Bluesky handle
(``contact_identity`` key ``site_url``, written by the GitHub and Bluesky sources). Up to three pages a site — the
home page, then its /about and /contact — read politely: robots.txt honoured, one request per host every 5 seconds.

What it keeps:
* an address the person publishes on their own site (a ``mailto:`` or a printed address) — the best quality there
  is; offered as found on a page, with the page as proof. The address hooks still refuse a name-shaped one.
* a sentence on the site that places them at the company now ("I'm an engineer at Acme") — evidence
  ``personal_site`` (0.6); a past job ("previously at Acme") is not.
Nobody new is created here: the site is matched to its owner by the identity key.
"""

from __future__ import annotations

import html as _html
import re
import time
from urllib.parse import urljoin, urlparse
from urllib.robotparser import RobotFileParser

import httpx
from sqlmodel import col, select

from jobhunter import guardrails
from jobhunter.contacts import github_miner as gm
from jobhunter.contacts.people_store import UA, Found, Gap, Signal, save
from jobhunter.db import Company, Contact, ContactIdentity, get_session, init_db

PAGES = ("", "/about", "/contact")
HOST_GAP_S = 5.0
_EMAIL = re.compile(r"(?:mailto:)?([A-Za-z0-9._%+\-]+@[A-Za-z0-9\-]+(?:\.[A-Za-z0-9\-]+)*\.[A-Za-z]{2,})")
_TAGS = re.compile(r"<(script|style)\b.*?</\1>|<[^>]+>", re.S | re.I)
_SKIP_HOSTS = ("github.com", "linkedin.com", "twitter.com", "x.com", "medium.com", "bsky.app", "youtube.com",
               "instagram.com", "facebook.com", "huggingface.co", "substack.com", "dev.to", "hashnode.com")
_robots: dict[str, tuple[float, RobotFileParser | None]] = {}


def site_ok(url: str | None) -> bool:
    """A personal site, not a profile on a platform."""
    host = gm._host(url).lower()
    return bool(host) and "." in host and not any(host == h or host.endswith("." + h) for h in _SKIP_HOSTS)


def allowed(url: str) -> bool:
    """robots.txt says this URL may be read (cached 24 h; an unreadable robots.txt allows)."""
    p = urlparse(url)
    base = f"{p.scheme}://{p.netloc}"
    at, rp = _robots.get(base, (0.0, None))
    if time.time() - at > 86400:
        rp = RobotFileParser()
        try:
            r = httpx.get(base + "/robots.txt", headers={"User-Agent": UA}, timeout=10, follow_redirects=True)
            rp.parse(r.text.splitlines() if r.status_code == 200 else [])
        except Exception:  # noqa: BLE001
            rp.parse([])
        _robots[base] = (time.time(), rp)
    return rp.can_fetch(UA, url) if rp else True


def text_of(raw: str) -> str:
    return " ".join(_html.unescape(_TAGS.sub(" ", raw or "")).split())


def read(site: str, gap: Gap) -> list[tuple[str, str]]:
    """[(url, html)] for the pages of one site that answered."""
    base = site if site.startswith("http") else f"https://{site}"
    host = gm._host(base)
    out = []
    for path in PAGES:
        url = urljoin(base.rstrip("/") + "/", path.lstrip("/")) if path else base
        if not allowed(url):
            continue
        gap.wait(host)
        try:
            r = httpx.get(url, headers={"User-Agent": UA}, timeout=15, follow_redirects=True)
        except Exception:  # noqa: BLE001
            continue
        if r.status_code == 200 and "html" in r.headers.get("content-type", ""):
            out.append((str(r.url), r.text[:400_000]))
    return out


def evidence_on(pages: list[tuple[str, str]], *, site: str, company_name: str, domain: str | None) -> dict:
    """{email, email_url, mention, mention_url} from a site's pages (pure). The address must be on the site's own
    domain or the company's; the mention must name the company and not as a past job."""
    site_sld = gm._sld(gm._host(site).lower())
    co_sld = gm._sld((domain or "").lower()) if domain else None
    out: dict = {}
    for url, raw in pages:
        if "email" not in out:
            for m in _EMAIL.finditer(raw):
                addr = m.group(1).lower().rstrip(".")
                d = gm._sld(addr.split("@")[1])
                if d in {site_sld, co_sld} - {None} and not addr.endswith((".png", ".jpg", ".svg", ".webp")):
                    out.update(email=addr, email_url=url)
                    break
        if "mention" not in out:
            for sent in re.split(r"(?<=[.!?])\s+", text_of(raw)):
                if len(sent) < 400 and re.search(r"\b(at|@|work|working|join(?:ed)?|building)\b", sent, re.I) \
                        and guardrails.names_company(sent, company_name, domain) and not guardrails._EX.search(sent):
                    out.update(mention=sent.strip()[:300], mention_url=url)
                    break
    return out


def find(company_id: int, gap: Gap | None = None, max_sites: int = 15) -> dict:
    init_db()
    gap = gap or Gap(HOST_GAP_S)
    with get_session() as s:
        c = s.get(Company, company_id)
        if c is None:
            return {"error": f"no company {company_id}"}
        name, domain = c.name, c.domain
        rows = s.exec(select(Contact.id, Contact.name, ContactIdentity.key_value)
                      .join(ContactIdentity, ContactIdentity.contact_id == Contact.id)
                      .where(Contact.company_id == company_id, ContactIdentity.key_type == "site_url",
                             col(Contact.affiliation).in_(guardrails.READY),
                             col(Contact.quarantined).is_not(True))).all()
    sites = [(cid, who, site) for cid, who, site in rows if site_ok(site)][:max_sites]
    found: list[Found] = []
    for _cid, who, site in sites:
        ev = evidence_on(read(site, gap), site=site, company_name=name, domain=domain)
        if not ev:
            continue
        sig = [Signal("personal_site", "first_party_page", ev["mention_url"], ev["mention"])] if ev.get("mention") \
            else []
        found.append(Found(name=who, source="personal-site", channel="personal-site", url=f"https://{site}",
                           site_url=site, email=ev.get("email"), email_source="page" if ev.get("email") else None,
                           email_proof_url=ev.get("email_url"),
                           email_evidence=f"published on their own site {ev.get('email_url')}" if ev.get("email")
                           else None, public_mention=ev.get("mention"), signals=sig))
    res = save(company_id, found) if found else {"added": 0, "refreshed": 0, "addresses": 0}
    return {"company": name, "kind": "site", "sites": len(sites), "found": len(found), "calls": gap.calls, **res}


__all__ = ["allowed", "evidence_on", "find", "read", "site_ok"]
