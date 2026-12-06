"""Mastodon hashtag poller (social brief P9.4 (2), 2026-12-06) — free, public, no login.

``GET https://<server>/api/v1/timelines/tag/<tag>?limit=40&since_id=<last>`` on each server in
``social.mastodon.servers`` for each tag in ``social.mastodon.tags``. Checked live on 2026-12-06: hachyderm.io,
fosstodon.org, mastodon.social and mas.to all serve public tag timelines without a token.

* One request in flight per server (a semaphore of 1), a short gap between requests: far under Mastodon's
  300 requests / 5 min.
* ``since_id`` is kept per (server, tag) in the settings table, so each run reads only what is new.
* A server answering 401 / 422 for a public timeline is marked gated (setting ``social:mastodon:<server>:gated``)
  and skipped from then on — not retried in a loop.
* The canonical id is the status's ``uri`` (the same toot federated to four servers is one post); a boost is
  read as the post it boosts.

Each status becomes a `social.Post`: the text, the card and anchor links, the author's bio and the links in
their profile fields (where a company website usually sits), and the language Mastodon reports.
"""

from __future__ import annotations

import asyncio
import logging
import re
from datetime import datetime, timezone

import httpx

from jobhunter import CONFIG
from jobhunter.scrapers.base import html_to_text, parse_ts

log = logging.getLogger(__name__)

_M = (CONFIG.get("social") or {}).get("mastodon") or {}
SERVERS = list(_M.get("servers") or ["hachyderm.io", "fosstodon.org", "mastodon.social", "mas.to"])
TAGS = list(_M.get("tags") or ["hiring", "getfedihired", "FediHire", "remotejobs", "techjobs", "fedihired"])
LIMIT = 40
GAP_S = float(_M.get("gap_seconds", 1.0))
_HREF = re.compile(r'href="([^"]+)"', re.I)


def _hrefs(html: str | None) -> list[str]:
    """Links in a status or profile field, without hashtag and mention links."""
    out = []
    for u in _HREF.findall(html or ""):
        if "/tags/" in u or re.search(r"/@[^/]+/?$", u):
            continue
        out.append(u)
    return out


def to_post(status: dict, server: str):
    """One status → a social.Post (a boost is read as the post it boosts), or None when it has no text."""
    from jobhunter.social import Post

    st = status.get("reblog") or status
    text = html_to_text(st.get("content") or "", limit=5000).strip()
    if not text:
        return None
    acct = st.get("account") or {}
    links = _hrefs(st.get("content"))
    card = (st.get("card") or {}).get("url")
    if card:
        links.append(card)
    author_urls = [u for f in acct.get("fields") or [] for u in _hrefs(f.get("value"))]
    when = parse_ts(st.get("created_at")) or datetime.now(timezone.utc).replace(tzinfo=None)
    handle = acct.get("acct") or acct.get("username")
    if handle and "@" not in handle:
        handle = f"{handle}@{server}"
    return Post(platform="mastodon", uri=st.get("uri") or st.get("url") or f"{server}:{st.get('id')}", text=text,
                posted_at=when, author_handle=handle, author_bio=html_to_text(acct.get("note") or "", limit=600),
                author_urls=author_urls, links=links, lang=st.get("language"))


def _key(server: str, tag: str) -> str:
    return f"social:mastodon:{server}:{tag.lower()}:since_id"


async def _server(http: httpx.AsyncClient, server: str, tags: list[str], state: dict, out: dict) -> list:
    """Every tag on one server, one request at a time."""
    posts = []
    for tag in tags:
        since = state.get(_key(server, tag))
        params = {"limit": LIMIT, **({"since_id": since} if since else {})}
        try:
            r = await http.get(f"https://{server}/api/v1/timelines/tag/{tag}", params=params, timeout=20)
        except httpx.HTTPError as e:
            out["errors"].append(f"{server}/{tag}: {type(e).__name__}")
            continue
        if r.status_code in (401, 403, 422):
            out["gated"].append(server)
            state[f"social:mastodon:{server}:gated"] = f"HTTP {r.status_code} on a public timeline"
            return posts
        if r.status_code != 200:
            out["errors"].append(f"{server}/{tag}: HTTP {r.status_code}")
            continue
        rows = r.json() or []
        out["read"] += len(rows)
        if rows:
            state[_key(server, tag)] = max(rows, key=lambda x: int(x.get("id") or 0)).get("id")
        posts += [p for p in (to_post(st, server) for st in rows) if p]
        await asyncio.sleep(GAP_S)
    return posts


async def fetch(state: dict, *, client: httpx.AsyncClient | None = None) -> tuple[list, dict]:
    """(posts, stats) from every server that is not gated. `state` holds the since_ids and gated marks; it is
    updated in place for the caller to save. Network call."""
    out = {"servers": 0, "read": 0, "gated": [], "errors": [], "skipped_gated": []}
    servers = []
    for s in SERVERS:
        if state.get(f"social:mastodon:{s}:gated"):
            out["skipped_gated"].append(s)
        else:
            servers.append(s)
    own = client is None
    http = client or httpx.AsyncClient(headers={"User-Agent": "ZoNuLy/1.0 (job discovery; public timelines only)"},
                                       follow_redirects=True)
    try:
        results = await asyncio.gather(*(_server(http, s, TAGS, state, out) for s in servers))
    finally:
        if own:
            await http.aclose()
    out["servers"] = len(servers)
    posts = [p for rs in results for p in rs]
    return posts, out


def run() -> dict:
    """schedule job social.mastodon: read new posts, ingest them, save the since_ids."""
    from sqlmodel import select

    from jobhunter import social
    from jobhunter.db import Setting, get_session, init_db, set_setting

    init_db()
    with get_session() as s:
        state = {r.key: r.value for r in s.exec(select(Setting).where(Setting.key.like("social:mastodon:%"))).all()}
    posts, stats = asyncio.run(fetch(state))
    n = social.ingest("mastodon", posts)
    with get_session() as s:
        for k, v in state.items():
            if v is not None:
                set_setting(s, k, str(v))
    return {**stats, "posts": len(posts), **n.as_dict(), "fetched": n.seen, "new": n.stored}


__all__ = ["fetch", "run", "to_post", "SERVERS", "TAGS"]
