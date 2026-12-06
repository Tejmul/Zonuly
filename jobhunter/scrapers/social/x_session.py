"""X through the logged-in read-only session (2026-12-06 evening, Tejmul: *"use cooking for x"*) — free, capped.

schedule job ``social.x`` (twice a day): each query in ``social.x_session.queries`` through
``research.x_search.search`` (cookies X_AUTH_TOKEN + X_CT0, headless browser, read-only, latest posts), turned
into ``social.Post`` and handed to ``social.ingest``. The searches share ``research.x_daily_searches`` (10 a
day) with harvest and the X-handle lookup, so this job takes at most ``social.x_session.searches_per_run``
and always leaves ``social.x_session.reserve`` for them. A logged-out or restricted session stops the run —
never retried with another account. A post is a lead, never a job.
"""

from __future__ import annotations

import logging
from datetime import datetime, timezone

from jobhunter import CONFIG

log = logging.getLogger(__name__)

_X = (CONFIG.get("social") or {}).get("x_session") or {}
QUERIES = list(_X.get("queries") or [
    '"we are hiring" ("founding engineer" OR "software engineer" OR "AI engineer") remote',
    '"we\'re hiring" (ashbyhq OR greenhouse OR lever OR "workable") engineer',
    '("hiring" OR "join us") ("AI engineer" OR "LLM engineer" OR "forward deployed") (remote OR worldwide)',
])
PER_RUN = int(_X.get("searches_per_run", 3))
RESERVE = int(_X.get("reserve", 4))
LIMIT = int(_X.get("posts_per_search", 20))
_CURSOR = "social:x_session:next_query"


def _when(raw: str | None) -> datetime:
    """X's created_at ('Wed Oct 10 20:19:24 +0000 2018') → naive UTC; now when missing."""
    try:
        return datetime.strptime(raw or "", "%a %b %d %H:%M:%S %z %Y").astimezone(timezone.utc).replace(tzinfo=None)
    except ValueError:
        return datetime.now(timezone.utc).replace(tzinfo=None)


def to_post(rec: dict):
    """One x_search record → a social.Post (None without text)."""
    from jobhunter.social import Post

    if not rec.get("text") or not rec.get("url"):
        return None
    return Post(platform="x", uri=rec["url"], text=rec["text"], posted_at=_when(rec.get("published")),
                author_handle=rec.get("handle"), author_bio=rec.get("bio"), author_urls=list(rec.get("bio_urls") or []),
                links=list(rec.get("links") or []), lang=rec.get("lang"))


def run(*, search=None, budget=None, state: dict | None = None) -> dict:
    """The schedule job. `search`, `budget` and `state` are for tests."""
    from jobhunter import social
    from jobhunter.research import x_search

    search = search or x_search.search
    budget = budget or x_search.budget
    if search is x_search.search and not x_search.session_present():
        return {"skipped": "no X session (research.x_session_enabled + X_AUTH_TOKEN / X_CT0 in .env)"}
    own = state is None
    if own:
        from jobhunter.db import get_session, get_setting

        with get_session() as s:
            state = {_CURSOR: get_setting(s, _CURSOR, "0")}
    i = int(state.get(_CURSOR) or 0)
    posts, out = [], {"searches": 0, "read": 0, "errors": []}
    for _ in range(min(PER_RUN, len(QUERIES))):
        if budget()["left"] <= RESERVE:
            out["stopped"] = f"leaving {RESERVE} of today's X searches for harvest and handles"
            break
        q = QUERIES[i % len(QUERIES)]
        i += 1
        res = search(q, limit=LIMIT, fresh=True)
        out["searches"] += 1
        got = res.get("posts") or []
        out["read"] += len(got)
        posts += [p for p in (to_post(r) for r in got) if p]
        if res.get("error"):
            out["errors"].append(res["error"][:160])
            if "logged out" in res["error"] or "restricted" in res["error"]:
                out["stopped"] = "X session logged out or restricted — not retried"
                break
    state[_CURSOR] = str(i)
    if own:
        from jobhunter.db import get_session, set_setting

        with get_session() as s:
            set_setting(s, _CURSOR, state[_CURSOR])
    n = social.ingest("x", posts)
    return {**out, **n.as_dict(), "fetched": n.seen, "new": n.stored}


__all__ = ["run", "to_post", "QUERIES"]
