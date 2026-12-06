"""The official X API (social brief P9.4 (4), 2026-12-06) — built, tested, and OFF (checkpoint A: it costs money).

* Auth: a developer-app bearer token in ``.env`` as ``X_API_BEARER``. Never cookies: this module never reads
  X_AUTH_TOKEN / X_CT0 (and `doctor` fails while they exist).
* ``GET https://api.x.com/2/tweets/search/recent`` (the last 7 days), ``max_results`` 10–100, with the author
  expansion (bio and url, for the resolver).
* Pay per use, about ``price_per_post_usd`` (0.005) a post returned — verify on docs.x.com before enabling.
* Hard caps in config ``social.x_api``: ``enabled: false``, ``daily_post_cap: 300``, ``monthly_usd_cap: 50``.
  The adapter stops at either and says so in its result (the scheduler writes it to scrape_run). Spend is kept
  in the settings table — ``social:x_api:posts:<YYYY-MM-DD>`` and ``social:x_api:usd:<YYYY-MM>`` — not in the
  OpenRouter ledger, whose caps it would otherwise eat into.
* At the default cap: 300 posts a day ≈ $1.50 a day ≈ $45 a month.
"""

from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Callable

import httpx

from jobhunter import CONFIG, secret

log = logging.getLogger(__name__)

_X = (CONFIG.get("social") or {}).get("x_api") or {}
ENABLED = bool(_X.get("enabled", False))
DAILY_POST_CAP = int(_X.get("daily_post_cap", 300))
MONTHLY_USD_CAP = float(_X.get("monthly_usd_cap", 50))
PRICE = float(_X.get("price_per_post_usd", 0.005))
QUERIES = list(_X.get("queries") or [
    '("founding engineer" OR "forward deployed engineer" OR "we\'re hiring") (ashbyhq OR greenhouse OR lever OR remote) '
    "-is:retweet -is:reply lang:en",
    '("hiring" OR "join us") ("AI engineer" OR "LLM" OR "agents") (remote OR worldwide OR anywhere) -is:retweet lang:en',
    '("raised" OR "seed round" OR "Series A") (hiring OR "growing the team") -is:retweet lang:en',
])
URL = "https://api.x.com/2/tweets/search/recent"
TOKEN_KEY = "X_API_BEARER"


def estimate(posts_per_day: int = DAILY_POST_CAP) -> dict:
    """What the cap would cost."""
    day = posts_per_day * PRICE
    return {"posts_per_day": posts_per_day, "usd_per_day": round(day, 2), "usd_per_month": round(day * 30, 2),
            "price_per_post_usd": PRICE, "monthly_cap_usd": MONTHLY_USD_CAP}


class Spend:
    """Today's posts and this month's dollars, kept in the settings table (or a dict in tests)."""

    def __init__(self, store: dict | None = None, now: datetime | None = None):
        self.now = now or datetime.now(timezone.utc)
        self.store = store
        self.day_key = f"social:x_api:posts:{self.now:%Y-%m-%d}"
        self.month_key = f"social:x_api:usd:{self.now:%Y-%m}"

    def _get(self, k: str) -> str:
        if self.store is not None:
            return self.store.get(k, "")
        from jobhunter.db import get_session, get_setting

        with get_session() as s:
            return get_setting(s, k)

    def _set(self, k: str, v: str) -> None:
        if self.store is not None:
            self.store[k] = v
            return
        from jobhunter.db import get_session, set_setting

        with get_session() as s:
            set_setting(s, k, v)

    @property
    def posts_today(self) -> int:
        return int(self._get(self.day_key) or 0)

    @property
    def usd_month(self) -> float:
        return float(self._get(self.month_key) or 0)

    def room(self) -> int:
        """Posts that may still be bought now (0 = a cap is reached)."""
        by_day = DAILY_POST_CAP - self.posts_today
        by_usd = int((MONTHLY_USD_CAP - self.usd_month) / PRICE) if PRICE > 0 else by_day
        return max(0, min(by_day, by_usd))

    def add(self, posts: int) -> None:
        self._set(self.day_key, str(self.posts_today + posts))
        self._set(self.month_key, f"{self.usd_month + posts * PRICE:.4f}")


def to_posts(data: dict) -> list:
    """One search response → social.Post (author bio and url from the user expansion)."""
    from jobhunter.scrapers.base import parse_ts
    from jobhunter.social import Post

    users = {u.get("id"): u for u in ((data or {}).get("includes") or {}).get("users") or []}
    out = []
    for tw in (data or {}).get("data") or []:
        u = users.get(tw.get("author_id")) or {}
        urls = [x.get("expanded_url") for x in ((tw.get("entities") or {}).get("urls") or []) if x.get("expanded_url")]
        bio_urls = [x.get("expanded_url") for x in (((u.get("entities") or {}).get("url") or {}).get("urls") or [])
                    if x.get("expanded_url")]
        when = parse_ts(tw.get("created_at"))
        if not tw.get("id") or not tw.get("text") or when is None:
            continue
        out.append(Post(platform="x_api", uri=f"https://x.com/i/status/{tw['id']}", text=tw["text"],
                        posted_at=when.replace(tzinfo=None) if when.tzinfo else when,
                        author_handle=u.get("username"), author_bio=u.get("description"), author_urls=bio_urls,
                        links=urls, lang=tw.get("lang")))
    return out


def fetch(*, enabled: bool | None = None, token: str | None = None, spend: Spend | None = None,
          get: Callable | None = None) -> dict:
    """Run the queries within the caps. Refuses when switched off or without a bearer token. `get` (an httpx-like
    callable) and `spend` are for tests. Returns {posts, read, stopped?, refused?, spend}."""
    enabled = ENABLED if enabled is None else enabled
    if not enabled:
        return {"refused": "social.x_api.enabled is false (checkpoint A: the X API is paid)", "posts": [], "read": 0}
    token = token if token is not None else secret(TOKEN_KEY)
    if not token:
        return {"refused": f"no {TOKEN_KEY} in .env (a developer-app bearer token; never cookies)", "posts": [],
                "read": 0}
    spend = spend or Spend()
    get = get or (lambda url, **kw: httpx.get(url, timeout=30, **kw))
    posts, read, stopped = [], 0, None
    for q in QUERIES:
        room = spend.room()
        if room < 10:
            stopped = (f"cap reached: {spend.posts_today}/{DAILY_POST_CAP} posts today, "
                       f"${spend.usd_month:.2f}/${MONTHLY_USD_CAP:.0f} this month")
            break
        r = get(URL, headers={"Authorization": f"Bearer {token}"},
                params={"query": q, "max_results": min(100, room), "tweet.fields": "created_at,lang,entities,author_id",
                        "expansions": "author_id", "user.fields": "description,url,entities,username"})
        if getattr(r, "status_code", 200) != 200:
            stopped = f"HTTP {getattr(r, 'status_code', '?')} on a search"
            break
        data = r.json()
        n = int(((data or {}).get("meta") or {}).get("result_count") or len((data or {}).get("data") or []))
        spend.add(n)
        read += n
        posts += to_posts(data)
    out = {"posts": posts, "read": read, "spend": {"posts_today": spend.posts_today, "usd_month": round(spend.usd_month, 2)}}
    if stopped:
        out["stopped"] = stopped
    return out


def run() -> dict:
    """schedule job social.x_api (08:00 and 20:00 IST, only when enabled)."""
    from jobhunter import social

    res = fetch()
    if res.get("refused"):
        return {"skipped": res["refused"], **estimate()}
    n = social.ingest("x_api", res["posts"])
    return {k: v for k, v in res.items() if k != "posts"} | n.as_dict() | {"fetched": n.seen, "new": n.stored}


__all__ = ["fetch", "run", "estimate", "Spend", "to_posts"]
