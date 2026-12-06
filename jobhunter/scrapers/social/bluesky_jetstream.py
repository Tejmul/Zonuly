"""Bluesky through Jetstream (social brief P9.4 (1), 2026-12-06) — free, public, no login, no key.

One long-lived process (launchd KeepAlive, schedule job ``social.bluesky``), not a tick:

    wss://<host>/subscribe?wantedCollections=app.bsky.feed.post[&cursor=<time_us>]

Checked live on 2026-12-06 on jetstream2.us-east and jetstream1.us-west (v1): ``wantedCollections`` filters
to posts, ~50 messages a second; each is ``{did, time_us, kind, commit: {operation, collection, rkey, record:
{text, langs, facets, embed, createdAt}}}``. ``cursor`` (a time_us) resumes the live tail.

* Each message is filtered **as it arrives** (the free prefilter) and never buffered unread; only kept posts
  wait, at most 100 of them or 60 seconds, then ``social.ingest`` stores them.
* The cursor (the last message's time_us) is saved with every batch (setting ``social:bluesky:cursor``) and
  resumed after a restart — live tail only: a cursor older than ``max_replay_hours`` is dropped (v2 hosts
  meter historical replay behind a key; this never asks for it).
* Memory guard: past ``max_rss_mb`` (300) the process flushes, reports and exits 0; launchd restarts it.
* A dropped connection reconnects with backoff (1 s → 60 s), rotating hosts.
* Every 15 minutes one ``scrape_run`` row (source ``social.bluesky``): messages seen, kept by the prefilter,
  signals stored. No message for 10 minutes while connected → the row says so and the status is failed,
  which turns health red.
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import time
from datetime import datetime, timedelta, timezone
from typing import Any, Awaitable, Callable

from jobhunter import CONFIG

log = logging.getLogger(__name__)

_B = (CONFIG.get("social") or {}).get("bluesky") or {}
HOSTS = list(_B.get("hosts") or ["jetstream2.us-east.bsky.network", "jetstream1.us-west.bsky.network",
                                 "jetstream1.us-east.bsky.network", "jetstream2.us-west.bsky.network"])
BATCH_MAX = int(_B.get("batch_max", 100))
BATCH_SECONDS = float(_B.get("batch_seconds", 60))
REPORT_SECONDS = float(_B.get("report_seconds", 900))
SILENT_SECONDS = float(_B.get("silent_seconds", 600))
MAX_RSS_MB = float(_B.get("max_rss_mb", 300))
MAX_REPLAY_HOURS = float(_B.get("max_replay_hours", 6))
CURSOR_KEY = "social:bluesky:cursor"
SOURCE = "social.bluesky"


def links_of(record: dict) -> list[str]:
    """Links a post carries outside its text: link facets and an external embed (a card)."""
    out = []
    for f in record.get("facets") or []:
        for feat in f.get("features") or []:
            if str(feat.get("$type", "")).endswith("#link") and feat.get("uri"):
                out.append(feat["uri"])
    emb = record.get("embed") or {}
    ext = emb.get("external") or (emb.get("media") or {}).get("external") or {}
    if ext.get("uri"):
        out.append(ext["uri"])
    return out


def parse(msg: dict):
    """One Jetstream message → a social.Post, or None (not a new post, no text)."""
    from jobhunter.scrapers.base import parse_ts
    from jobhunter.social import Post

    c = msg.get("commit") or {}
    if msg.get("kind") != "commit" or c.get("operation") != "create" or c.get("collection") != "app.bsky.feed.post":
        return None
    rec = c.get("record") or {}
    text = (rec.get("text") or "").strip()
    if not text or not msg.get("did") or not c.get("rkey"):
        return None
    when = parse_ts(rec.get("createdAt")) or datetime.now(timezone.utc).replace(tzinfo=None)
    langs = rec.get("langs") or []
    return Post(platform="bluesky", uri=f"at://{msg['did']}/app.bsky.feed.post/{c['rkey']}", text=text,
                posted_at=when.replace(tzinfo=None) if when.tzinfo else when, author_handle=msg["did"],
                links=links_of(rec), lang=langs[0] if len(langs) == 1 else None)


def rss_mb() -> float:
    try:
        import psutil

        return psutil.Process(os.getpid()).memory_info().rss / 1e6
    except Exception:  # noqa: BLE001 — psutil is not a declared dependency: fall back to the peak RSS
        import resource
        import sys

        peak = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss       # bytes on macOS, KiB on Linux
        return peak / 1e6 if sys.platform == "darwin" else peak / 1e3


class Consumer:
    """The stream reader. Every outside effect is injectable for tests: `connect(url)` (an async context
    manager yielding an async iterator of str), `ingest(posts)`, `save_cursor` / `load_cursor`, `report(row)`,
    `rss()`, `clock()`."""

    def __init__(self, *, connect: Callable[[str], Any] | None = None, ingest: Callable[[list], Any] | None = None,
                 load_cursor: Callable[[], int | None] | None = None, save_cursor: Callable[[int], None] | None = None,
                 report: Callable[[dict], None] | None = None, rss: Callable[[], float] = rss_mb,
                 clock: Callable[[], float] = time.monotonic, sleep: Callable[[float], Awaitable] = asyncio.sleep,
                 hosts: list[str] | None = None):
        self.connect = connect or _ws_connect
        self.ingest = ingest or _ingest
        self.load_cursor = load_cursor or _load_cursor
        self.save_cursor = save_cursor or _save_cursor
        self.report = report or _report
        self.rss, self.clock, self.sleep = rss, clock, sleep
        self.hosts = hosts or HOSTS
        self.buffer: list = []
        self.cursor: int | None = None
        self.window = self._zero()
        self.window_start = self.clock()
        self.window_started_at = datetime.now(timezone.utc).replace(tzinfo=None)
        self.last_flush = self.clock()
        self.last_msg = self.clock()
        self.connects = 0

    @staticmethod
    def _zero() -> dict:
        return {"seen": 0, "kept": 0, "stored": 0, "rejected": 0, "duplicate": 0, "reconnects": 0, "errors": 0}

    def url(self, host: str) -> str:
        u = f"wss://{host}/subscribe?wantedCollections=app.bsky.feed.post"
        return f"{u}&cursor={self.cursor}" if self.cursor else u

    def flush(self) -> None:
        if self.buffer:
            n = self.ingest(self.buffer)
            for k in ("stored", "rejected", "duplicate"):
                self.window[k] += getattr(n, k, 0) if not isinstance(n, dict) else n.get(k, 0)
            self.buffer = []
        if self.cursor:
            self.save_cursor(self.cursor)
        self.last_flush = self.clock()

    def write_report(self, *, final: str | None = None) -> None:
        now = self.clock()
        silent = now - self.last_msg >= SILENT_SECONDS
        row = {**self.window, "started_at": self.window_started_at, "seconds": round(now - self.window_start),
               "cursor": self.cursor, "rss_mb": round(self.rss(), 1), "silent": silent, "final": final}
        self.report(row)
        self.window, self.window_start = self._zero(), now
        self.window_started_at = datetime.now(timezone.utc).replace(tzinfo=None)

    def handle(self, raw: str) -> None:
        """One message: parse, prefilter, maybe buffer. Never keeps an unread message."""
        from jobhunter.classifiers import social_rules as rules
        from jobhunter.research import company_resolver as resolver

        self.last_msg = self.clock()
        self.window["seen"] += 1
        try:
            msg = json.loads(raw)
        except (TypeError, ValueError):
            return
        if msg.get("time_us"):
            self.cursor = int(msg["time_us"])
        post = parse(msg)
        if post is None:
            return
        if rules.prefilter(post.text, resolver.links_in(post.text, post.links), post.lang).keep:
            self.window["kept"] += 1
            self.buffer.append(post)

    def due(self) -> bool:
        return len(self.buffer) >= BATCH_MAX or (self.clock() - self.last_flush) >= BATCH_SECONDS

    async def run(self, *, max_seconds: float | None = None) -> str:
        """Read until the memory guard, `max_seconds`, or cancellation. Returns why it stopped."""
        start = self.clock()
        self.cursor = self._fresh_cursor(self.load_cursor())
        backoff, i = 1.0, 0
        while True:
            host = self.hosts[i % len(self.hosts)]
            try:
                async with self.connect(self.url(host)) as ws:
                    self.connects += 1
                    if self.connects > 1:
                        self.window["reconnects"] += 1
                    backoff = 1.0
                    self.last_msg = self.clock()
                    it = ws.__aiter__()
                    while True:
                        try:
                            raw = await asyncio.wait_for(it.__anext__(), timeout=BATCH_SECONDS)
                        except asyncio.TimeoutError:
                            raw = None                 # quiet: still flush, report and watch for silence
                        except StopAsyncIteration:
                            break
                        if raw is not None:
                            self.handle(raw)
                        if self.clock() - self.last_msg >= SILENT_SECONDS:
                            self.flush()
                            self.write_report(final="silent: reconnecting")
                            raise ConnectionError(f"no message for {SILENT_SECONDS:.0f}s")
                        if self.due():
                            self.flush()
                        if self.clock() - self.window_start >= REPORT_SECONDS:
                            self.write_report()
                        if self.rss() > MAX_RSS_MB:
                            self.flush()
                            self.write_report(final=f"memory guard: RSS over {MAX_RSS_MB:.0f} MB, exiting for launchd")
                            return "memory"
                        if max_seconds and self.clock() - start >= max_seconds:
                            self.flush()
                            self.write_report(final="time box reached")
                            return "time"
            except asyncio.CancelledError:
                self.flush()
                raise
            except Exception as e:  # noqa: BLE001 — a dropped stream is normal: reconnect
                self.window["errors"] += 1
                log.warning("jetstream %s: %s: %s — reconnecting in %.0fs", host, type(e).__name__, e, backoff)
            self.flush()
            if max_seconds and self.clock() - start >= max_seconds:
                self.write_report(final="time box reached")
                return "time"
            await self.sleep(backoff)
            backoff, i = min(backoff * 2, 60.0), i + 1

    @staticmethod
    def _fresh_cursor(cursor: int | None) -> int | None:
        """Resume only a recent cursor: live tail, never a long replay."""
        if not cursor:
            return None
        age = datetime.now(timezone.utc) - datetime.fromtimestamp(cursor / 1e6, tz=timezone.utc)
        return cursor if age <= timedelta(hours=MAX_REPLAY_HOURS) else None


# ------------------------------------------------------------------ the real effects

def _ws_connect(url: str):
    import websockets

    return websockets.connect(url, open_timeout=20, ping_interval=20, ping_timeout=30, max_size=2 ** 20)


def _ingest(posts: list):
    from jobhunter import social

    return social.ingest("bluesky", posts)


def _load_cursor() -> int | None:
    from jobhunter.db import get_session, get_setting

    try:
        with get_session() as s:
            v = get_setting(s, CURSOR_KEY)
        return int(v) if v else None
    except Exception:  # noqa: BLE001
        return None


def _save_cursor(cursor: int) -> None:
    from jobhunter.db import get_session, set_setting

    try:
        with get_session() as s:
            set_setting(s, CURSOR_KEY, str(cursor))
    except Exception as e:  # noqa: BLE001
        log.warning("jetstream: could not save the cursor: %s", e)


def _report(row: dict) -> None:
    from jobhunter import runs

    silent = row.get("silent")
    runs.record(SOURCE, "scrape", started_at=row["started_at"], duration_s=row.get("seconds"),
                fetched=row.get("seen", 0), new_items=row.get("stored", 0), errors=row.get("errors", 0),
                status="failed" if silent else None,
                error_sample=f"no message for {SILENT_SECONDS / 60:.0f} minutes while connected" if silent else None,
                detail={k: row.get(k) for k in ("seen", "kept", "stored", "rejected", "duplicate", "reconnects",
                                                "cursor", "rss_mb", "final")})


def main(max_seconds: float | None = None) -> str:
    """`run.py social bluesky`: what launchd keeps alive."""
    from jobhunter.db import init_db

    init_db()
    return asyncio.run(Consumer().run(max_seconds=max_seconds))


__all__ = ["Consumer", "parse", "links_of", "main", "HOSTS"]
