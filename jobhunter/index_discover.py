"""The ATS board index (2026-12-06, master brief P2) — find every company board we can poll, for free.

Aggregators get their freshness by reading company boards directly; this grows the list of boards the
freshness poll (poller.py) reads. Seeds, each a scrape_run row:

  1. commoncrawl   the latest 3 crawls' URL index for the hosted boards (greenhouse, ashby, workable,
                   teamtailor, personio, rippling, gem, pinpoint, bamboohr, breezy; workday tenants are
                   only listed for hand curation). The CDX server answers 504 most of the time, so the
                   static cluster.idx is read instead: one streamed pass finds the index blocks whose key
                   range covers each host's SURT prefix, and only those blocks are fetched (HTTP Range).
                   Every block is read — a `limit` on a sorted index silently drops the later slugs.
  2. workable      jobs.workable.com cross-employer search (undocumented: one request at a time): company
                   name + website → admitted → name-probed
  3. yc            yc-oss hiring.json, diffed against the last run: a newly hiring company → name-probed,
                   hot tier
  4. hn            the latest "Who is hiring?" thread via Algolia, whole thread in one request: every board
                   link in it
  5. names         companies with no board yet: the name as a slug on Greenhouse, Ashby, Lever (every
                   form) and Workable, Gem, Rippling (likeliest forms); the busiest board wins
  (6. funding events reach this through 5: a funded company is admitted by the funding feeds, then probed;
      poller.tier_for keeps a recently funded company's board hot for 90 days.)

A board found by 1, 2, 4 enters ats_board as status `candidate` — the poll never reads a candidate.
verify() then reads it once (poller.read): a complete answer → its REAL name from the board's own
metadata (never the slug) → admission.admit() → linked to its company, status unknown, polled at once.
404 / a redirect to the vendor → dead. No name → stays a candidate, retried, refused after 3 tries.

`run.py schedule run index.discover` (launchd Sat 02:00 IST) and `python -c "from jobhunter import
index_discover as d; d.run()"`. Open slug datasets: scripts/import_slug_datasets.py (licence checked).

Layering: pipeline level — db, admission, scrapers, poller below; schedule and CLI above.
"""

from __future__ import annotations

import asyncio
import gzip
import json
import logging
import re
import time
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import urlparse

import httpx
from sqlmodel import col, select

from jobhunter import CONFIG, ROOT, admission, runs
from jobhunter.db import AtsBoard, Company, get_session, get_setting, init_db, set_setting, utcnow
from jobhunter.scrapers.base import make_client

log = logging.getLogger(__name__)

_C = CONFIG.get("index_discover") or {}
CRAWLS = int(_C.get("crawls", 3))
CC_BASE = "https://data.commoncrawl.org/cc-index/collections"
CC_CACHE = ROOT / "data" / "cache" / "cc"
VERIFY_TRIES = int(_C.get("verify_tries", 3))
WORKABLE_QUERIES = list(_C.get("workable_queries") or ["software engineer", "backend engineer", "frontend engineer",
                                                       "full stack developer", "machine learning engineer",
                                                       "devops engineer", "data engineer", "graduate engineer"])
WORKABLE_PAGES = int(_C.get("workable_pages", 10))
WORKDAY_FOUND = ROOT / "data" / "reports" / "workday_tenants_found.txt"

#: host SURT prefix -> the ATS whose slugs it lists ("" = workday: listed for curation, never polled)
SURTS: dict[str, str] = {
    "io,greenhouse,boards)/": "greenhouse",
    "io,greenhouse,job-boards)/": "greenhouse",
    "com,ashbyhq,jobs)/": "ashby",
    "com,workable,apply)/": "workable",
    "com,teamtailor,": "teamtailor",
    "de,personio,jobs,": "personio",
    "com,personio,jobs,": "personio",
    "com,rippling,ats)/": "rippling",
    "com,gem,jobs)/": "gem",
    "com,pinpointhq,": "pinpoint",
    "com,bamboohr,": "bamboohr",
    "hr,breezy,": "breezy",
    "com,myworkdayjobs,": "",
}
_VENDOR_SUBDOMAINS = {"www", "api", "app", "help", "support", "status", "blog", "docs", "careers", "jobs", "cdn",
                      "static", "assets", "login", "go", "info", "career", "developers", "partners", "marketplace"}


@dataclass
class Found:
    boards: dict[tuple[str, str], str] = field(default_factory=dict)     # (ats, slug) -> via
    companies: list[tuple[str, str | None, str]] = field(default_factory=list)   # (name, website, via)
    stats: dict = field(default_factory=dict)

    def board(self, ats: str, slug: str, via: str) -> None:
        slug = (slug or "").strip().strip("/")
        if ats and slug and slug.lower() not in _VENDOR_SUBDOMAINS and len(slug) > 1:
            self.boards.setdefault((ats, slug), via)


# ------------------------------------------------------------------ 1. Common Crawl (cluster.idx)

def slug_from_url(url: str) -> tuple[str, str] | None:
    """(ats, slug) for a hosted-board URL — the one parser every seed uses (careers_ats.detect_ats)."""
    from jobhunter.scrapers.careers_ats import detect_ats

    hit = detect_ats(url)
    if hit and hit[0] == "bamboohr" and "/careers" not in url:
        return None                                   # a BambooHR host that is not a careers page
    return hit


def _crawls(http: httpx.Client) -> list[str]:
    r = http.get("https://index.commoncrawl.org/collinfo.json")
    r.raise_for_status()
    return [x["id"] for x in r.json()[:CRAWLS]]


def _cluster_idx(http: httpx.Client, crawl: str) -> Path:
    CC_CACHE.mkdir(parents=True, exist_ok=True)
    path = CC_CACHE / f"{crawl}-cluster.idx"
    if path.exists() and path.stat().st_size > 1_000_000:
        return path
    tmp = path.with_suffix(".part")
    with http.stream("GET", f"{CC_BASE}/{crawl}/indexes/cluster.idx") as r:
        r.raise_for_status()
        with open(tmp, "wb") as fh:
            for chunk in r.iter_bytes(1 << 20):
                fh.write(chunk)
    tmp.rename(path)
    return path


def blocks_for(lines, prefixes: list[str]) -> dict[str, list[tuple[str, int, int]]]:
    """prefix -> [(cdx file, offset, length)] for every index block whose key range overlaps the prefix.
    `lines` is cluster.idx, sorted by SURT key: block i covers [key_i, key_{i+1})."""
    out: dict[str, list[tuple[str, int, int]]] = {p: [] for p in prefixes}
    prev = None
    for line in lines:
        parts = line.rstrip("\n").split("\t")
        if len(parts) < 4:
            continue
        key = parts[0].split(" ", 1)[0]
        if prev is not None:
            pkey, pfile, poff, plen = prev
            for p in prefixes:
                if pkey <= p + "￿" and key >= p:
                    out[p].append((pfile, poff, plen))
        prev = (key, parts[1], int(parts[2]), int(parts[3]))
    if prev is not None:
        for p in prefixes:
            if prev[0] <= p + "￿":
                out[p].append(prev[1:])
    return out


def _read_block(http: httpx.Client, crawl: str, file: str, off: int, length: int, tries: int = 20) -> list[str]:
    url = f"{CC_BASE}/{crawl}/indexes/{file}"
    for i in range(tries):
        try:
            r = http.get(url, headers={"Range": f"bytes={off}-{off + length - 1}"})
            if r.status_code in (200, 206):
                return gzip.decompress(r.content).decode("utf-8", "replace").splitlines()
            if r.status_code not in (429, 500, 502, 503, 504):
                return []
        except (httpx.HTTPError, OSError, EOFError) as e:
            log.info("cc block %s@%s try %s: %s", file, off, i, e)
        time.sleep(min(60, 2 ** min(i, 6)))
    return []


def seed_commoncrawl(found: Found, *, budget_s: int = 3600) -> dict:
    """Every hosted-board slug in the latest crawls' URL index."""
    t0 = time.monotonic()
    out = {"crawls": [], "blocks": 0, "urls": 0, "boards": 0, "workday_tenants": 0, "out_of_time": False}
    workday: set[str] = set()
    before = len(found.boards)
    with httpx.Client(timeout=120, follow_redirects=True,
                      headers={"User-Agent": "ZoNuLy/1.0 (job-search research by one person; +https://zonuly.tejmul.in)"}) as http:
        for crawl in _crawls(http):
            out["crawls"].append(crawl)
            path = _cluster_idx(http, crawl)
            with open(path, encoding="utf-8", errors="replace") as fh:
                todo = blocks_for(fh, list(SURTS))
            for prefix, blocks in todo.items():
                ats = SURTS[prefix]
                for file, off, length in blocks:
                    if time.monotonic() - t0 > budget_s:
                        out["out_of_time"] = True
                        break
                    out["blocks"] += 1
                    for line in _read_block(http, crawl, file, off, length):
                        key, _, rest = line.partition(" ")
                        if not key.startswith(prefix):
                            continue
                        try:
                            url = json.loads(rest.split(" ", 1)[1]).get("url", "")
                        except (IndexError, ValueError):
                            continue
                        out["urls"] += 1
                        if not ats:
                            m = re.match(r"https?://([\w-]+)\.(wd\d+)\.myworkdayjobs\.com/(?:[a-z]{2}-[A-Z]{2}/)?([\w-]+)", url)
                            if m:
                                workday.add(f"https://{m[1]}.{m[2]}.myworkdayjobs.com/{m[3]}")
                            continue
                        hit = slug_from_url(url)
                        if hit and hit[0] == ats:
                            found.board(hit[0], hit[1], f"commoncrawl:{crawl}")
    if workday:
        WORKDAY_FOUND.parent.mkdir(parents=True, exist_ok=True)
        WORKDAY_FOUND.write_text("# Workday careers sites seen in Common Crawl — copy the ones to poll into config\n"
                                 "# sources.workday_tenants (curated only, master brief P3)\n" + "\n".join(sorted(workday)))
    out["workday_tenants"] = len(workday)
    out["boards"] = len(found.boards) - before
    return out


# ------------------------------------------------------------------ 2-4. Workable search, YC, HN

async def _workable(http, found: Found) -> dict:
    out = {"queries": 0, "jobs": 0, "companies": 0}
    seen: set[str] = set()
    for q in WORKABLE_QUERIES:
        token = None
        for _ in range(WORKABLE_PAGES):
            params = {"query": q, **({"pageToken": token} if token else {})}
            try:
                r = await http.get("https://jobs.workable.com/api/v1/jobs", params=params)
                d = r.json() if r.status_code == 200 else {}
            except Exception as e:  # noqa: BLE001
                log.info("workable search %r: %s", q, e)
                break
            out["queries"] += 1
            for j in d.get("jobs") or []:
                out["jobs"] += 1
                co = j.get("company") or {}
                name = (co.get("title") or "").strip()
                if name and name.lower() not in seen:
                    seen.add(name.lower())
                    found.companies.append((name, co.get("website"), "workable_search"))
                    out["companies"] += 1
            token = d.get("nextPageToken")
            if not token:
                break
    return out


YC_KEY = "index_discover.yc_hiring"


async def _yc(http, found: Found) -> dict:
    r = await http.get("https://yc-oss.github.io/api/companies/hiring.json")
    if r.status_code != 200:
        return {"error": f"HTTP {r.status_code}"}
    rows = [c for c in r.json() if c.get("isHiring")]
    now = {c.get("slug") or c.get("name") for c in rows}
    with get_session() as s:
        before = set(json.loads(get_setting(s, YC_KEY, "[]") or "[]"))
        set_setting(s, YC_KEY, json.dumps(sorted(x for x in now if x)))
    new = [c for c in rows if (c.get("slug") or c.get("name")) not in before]
    for c in new:
        found.companies.append((c.get("name") or "", c.get("website"), "yc_hiring_new"))
    return {"hiring": len(rows), "new_since_last_run": len(new), "first_run": not before}


async def _hn(http, found: Found) -> dict:
    r = await http.get("https://hn.algolia.com/api/v1/search_by_date",
                       params={"tags": "story,author_whoishiring", "hitsPerPage": 10})
    hits = [h for h in (r.json().get("hits") or []) if "who is hiring" in (h.get("title") or "").lower()]
    if not hits:
        return {"error": "no Who is hiring thread"}
    story = hits[0]
    r = await http.get(f"https://hn.algolia.com/api/v1/items/{story['objectID']}")
    item = r.json()
    out = {"thread": story.get("title"), "comments": 0, "boards": 0, "email_invites": 0}
    before = len(found.boards)
    for c in item.get("children") or []:
        text = c.get("text") or ""
        out["comments"] += 1
        for url in re.findall(r'href="([^"]+)"', text) + re.findall(r"https?://[^\s<\"']+", text):
            hit = slug_from_url(url.replace("&#x2F;", "/"))
            if hit:
                found.board(hit[0], hit[1], "hn_whoishiring")
        if re.search(r"\bemail (?:me|us)\b|\bsend (?:me|us) an email\b|\breach out to\b[^<]{0,40}@", text, re.I):
            out["email_invites"] += 1           # channel=hn_invite: scrapers/hn_hiring.py keeps the post itself
    out["boards"] = len(found.boards) - before
    return out


# ------------------------------------------------------------------ admission and names

def _admit(session, name: str, website: str | None, via: str) -> Company | None:
    v = admission.admit(admission.Candidate(name=name, source=f"index:{via}", website=website,
                                            website_is_link=False), session)
    if not v.ok:
        return None
    c = v.existing
    if c is None:
        c = Company(name=v.name)
        admission.stamp(c, v)
        c.website = v.website
        c.domain = v.domain
        session.add(c)
        session.flush()
        admission.remember(session, c)
    return c


_TITLE_RX = (r"(?i)^jobs?\s+at\s+(.+)$", r"(?i)^careers?\s+at\s+(.+)$", r"(?i)^(.+?)\s+(?:jobs|careers|job board)\b",
             r"(?i)^(.+?)\s*[-|–—:]\s*(?:job board|careers?|jobs|current openings|open positions)\b",
             r"(?i)^(?:current openings|open positions|careers?)\s*[-|–—:]\s*(.+)$")
_PAGE = {"lever": "https://jobs.lever.co/{slug}", "ashby": "https://jobs.ashbyhq.com/{slug}",
         "gem": "https://jobs.gem.com/{slug}", "pinpoint": "https://{slug}.pinpointhq.com/",
         "breezy": "https://{slug}.breezy.hr/", "bamboohr": "https://{slug}.bamboohr.com/careers",
         "recruitee": "https://{slug}.recruitee.com/", "personio": "https://{slug}.jobs.personio.de/",
         "rippling": "https://ats.rippling.com/{slug}/jobs", "workable": "https://apply.workable.com/{slug}/"}


def clean_title(t: str) -> str | None:
    t = re.sub(r"\s+", " ", t or "").strip()
    for rx in _TITLE_RX:
        m = re.match(rx, t)
        if m:
            t = m.group(1)
            break
    t = t.strip(" .,|-–—:")
    if not t or len(t) < 2 or len(t) > 80 or "." in t[-4:] or t.lower() in ("jobs", "careers", "job board", "home"):
        return None
    return t


async def board_name(http, ats: str, slug: str) -> str | None:
    """The company's REAL name from the board's own metadata (india_boards.board_name's rule, wider) —
    None when it cannot be established: a slug is an account handle, never a name."""
    try:
        if ats == "greenhouse":
            r = await http.get(f"https://boards-api.greenhouse.io/v1/boards/{slug}")
            n = (r.json() or {}).get("name") if r.status_code == 200 else None
            return n.strip()[:120] if n and n.strip() else None
        if ats == "workable":
            r = await http.get(f"https://apply.workable.com/api/v1/widget/accounts/{slug}")
            n = (r.json() or {}).get("name") if r.status_code == 200 else None
            if n and n.strip():
                return n.strip()[:120]
        if ats == "teamtailor":
            r = await http.get(f"https://{slug}.teamtailor.com/jobs.rss")
            m = re.search(r"<channel>\s*<title>([^<]+)</title>", r.text or "")
            return clean_title(m.group(1)) if m and r.status_code == 200 else None
        if ats == "rippling":
            r = await http.get(f"https://api.rippling.com/platform/api/ats/v2/board/{slug}/jobs?page=0&pageSize=1")
            items = (r.json() or {}).get("items") or [] if r.status_code == 200 else []
            if items:
                d = await http.get(f"https://api.rippling.com/platform/api/ats/v2/board/{slug}/jobs/{items[0]['id']}")
                n = (d.json() or {}).get("companyName") if d.status_code == 200 else None
                if n:
                    return n.strip()[:120]
        page = _PAGE.get(ats)
        if not page:
            return None
        r = await http.get(page.format(slug=slug))
        if r.status_code != 200:
            return None
        m = re.search(r"(?is)<title[^>]*>(.*?)</title>", r.text)
        return clean_title(m.group(1)) if m else None
    except Exception as e:  # noqa: BLE001 — no name is a refusal, never a guess
        log.debug("board name %s/%s: %s", ats, slug, e)
        return None


def store_candidates(found: Found) -> dict:
    """New (ats, slug) pairs as candidate boards. Idempotent: a known board is left as it is."""
    from jobhunter import poller

    init_db()
    added: dict[str, int] = {}
    with get_session() as s:
        have = {(a, sl.lower()) for a, sl in s.exec(select(AtsBoard.ats, AtsBoard.slug)).all()}
        for (ats, slug), via in found.boards.items():
            if ats not in poller.POLL or (ats, slug.lower()) in have:
                continue
            have.add((ats, slug.lower()))
            s.add(AtsBoard(ats=ats, slug=slug, host=poller.host_of(ats, slug), discovered_via=via,
                           status=poller.CANDIDATE, tier="warm"))
            added[ats] = added.get(ats, 0) + 1
        s.commit()
    return added


# ------------------------------------------------------------------ verify: one live read, a name, admission

async def _verify(ids: list[int], deadline: float) -> dict:
    from jobhunter import poller

    out = {"checked": 0, "live": 0, "dead": 0, "no_name": 0, "refused": 0, "retry": 0}
    ok_ids: list[int] = []
    async with make_client() as http:
        async def one(bid: int):
            # 2026-12-06: the first run held a session across these awaits — 40 at once against a pool of
            # 15, and the run died on "QueuePool limit reached". Read the row, close, then go to the network.
            with get_session() as s:
                b = s.get(AtsBoard, bid)
                if b is None or b.status != poller.CANDIDATE:
                    return None
                s.expunge(b)
            snap = await poller.read(http, b, b.slug, conditional=False)
            name = await board_name(http, b.ats, b.slug) if snap.state == poller.COMPLETE else None
            return bid, snap, name

        for i in range(0, len(ids), 40):
            if time.monotonic() > deadline:
                out["out_of_time"] = True
                break
            batch = await asyncio.gather(*(one(b) for b in ids[i:i + 40]))
            with get_session() as s:
                for res in batch:
                    if not res:
                        continue
                    bid, snap, name = res
                    b = s.get(AtsBoard, bid)
                    out["checked"] += 1
                    b.last_polled_at, b.last_http_status = utcnow(), snap.http_status
                    if snap.state in (poller.GONE, poller.MOVED):
                        b.status, b.last_error = "dead", snap.why or snap.state
                        out["dead"] += 1
                    elif snap.state != poller.COMPLETE or not name:
                        b.consecutive_misses += 1
                        b.last_error = snap.why or ("no name in the board's metadata" if not name else snap.state)
                        if b.consecutive_misses >= VERIFY_TRIES:
                            b.status = "dead"
                        out["no_name" if snap.state == poller.COMPLETE else "retry"] += 1
                    else:
                        c = _admit(s, name, None, b.discovered_via or "index")
                        if c is None:
                            b.status, b.last_error = "dead", f"admission refused '{name}'"
                            out["refused"] += 1
                        else:
                            b.company_id, b.status, b.consecutive_misses = c.id, "unknown", 0
                            if not c.ats:
                                c.ats, c.ats_slug = b.ats, b.slug
                                s.add(c)
                            b.next_poll_at = None
                            ok_ids.append(bid)
                            out["live"] += 1
                    s.add(b)
                s.commit()
    out["verified_ids"] = ok_ids
    return out


def verify(budget_s: int = 3600, limit: int | None = None) -> dict:
    """Candidates → verified boards (status unknown, linked, polled next) or dead. Then one poll of the
    verified ones, which stores their roles and sets them live."""
    from jobhunter import poller

    init_db()
    t0 = time.monotonic()
    with get_session() as s:
        stmt = select(AtsBoard.id).where(AtsBoard.status == poller.CANDIDATE).order_by(AtsBoard.id)
        ids = list(s.exec(stmt.limit(limit) if limit else stmt).all())
    out = asyncio.run(_verify(ids, t0 + budget_s * 0.7))
    vid = out.pop("verified_ids")
    left = int(budget_s - (time.monotonic() - t0))
    out["poll"] = poller.poll(None, budget_s=max(60, left), board_ids=vid, rediscover=False) if vid else {}
    return out


# ------------------------------------------------------------------ 5. name probing (+ the companies 2-3 found)

async def _probe_names(companies: list[tuple[int, str, str | None]], deadline: float) -> dict:
    from jobhunter import poller
    from jobhunter.scrapers import discover

    out = {"probed": 0, "found": 0, "errors": 0}
    pacer = discover.Pacer()      # 2026-12-10: Workable refuses bursts — its probes go one at a time
    async with make_client() as http:
        for i in range(0, len(companies), 12):
            if time.monotonic() > deadline:
                out["out_of_time"] = True
                break
            chunk = companies[i:i + 12]
            res = await asyncio.gather(*(discover.find_ats_wide(http, n, w, pacer=pacer) for _, n, w in chunk))
            with get_session() as s:
                for (cid, _, _), (hit, errors) in zip(chunk, res):
                    out["probed"] += 1
                    out["errors"] += bool(errors)
                    if not hit:
                        continue
                    ats, slug, _n = hit
                    b = poller.add_board(s, ats, slug, cid, "name_probe")
                    c = s.get(Company, cid)
                    if c is not None and not c.ats:
                        c.ats, c.ats_slug = ats, slug
                        s.add(c)
                    if b is not None:
                        out["found"] += 1
                s.commit()
    out["paced"] = pacer.report()
    return out


def seed_names(found: Found, *, limit: int = 400, budget_s: int = 1800) -> dict:
    """Admit the companies the searches named, then probe them and the boardless companies we hold."""
    t0 = time.monotonic()
    init_db()
    admitted = 0
    with get_session() as s:
        new_ids = []
        for name, website, via in found.companies:
            c = _admit(s, name, website, via)
            if c is not None:
                new_ids.append(c.id)
                admitted += 1
        s.commit()
        boarded = set(s.exec(select(AtsBoard.company_id).where(col(AtsBoard.company_id).is_not(None))).all())
        rows = s.exec(select(Company).where(col(Company.status).is_(None), col(Company.overrated).is_not(True))).all()
        first = [c for c in rows if c.id in set(new_ids) and c.id not in boarded]
        rest = sorted((c for c in rows if c.id not in boarded and c.id not in set(new_ids)
                       and "no public ATS board" not in (c.notes or "")), key=lambda c: -(c.priority_score or 0))
        todo = [(c.id, c.name, c.website) for c in (first + rest)[:limit]]
    out = asyncio.run(_probe_names(todo, t0 + budget_s))
    out["admitted_from_search"] = admitted
    return out


# ------------------------------------------------------------------ the run and its report

def report(session=None) -> dict:
    """Boards by ATS × status, live boards with ≥1 engineering role and with ≥1 fresher role."""
    from sqlalchemy import func

    own = session is None
    session = session or get_session()
    try:
        by: dict[str, dict[str, int]] = {}
        for ats, st, n in session.exec(select(AtsBoard.ats, AtsBoard.status, func.count()).group_by(
                AtsBoard.ats, AtsBoard.status)).all():
            by.setdefault(ats, {})[st] = n
        live = select(func.count()).select_from(AtsBoard).where(AtsBoard.status == "live")
        return {"by_ats": by,
                "live": session.exec(live).one(),
                "live_with_eng_role": session.exec(live.where(AtsBoard.eng_job_count > 0)).one(),
                "live_with_fresher_role": session.exec(live.where(AtsBoard.fresher_job_count > 0)).one(),
                "candidates_waiting": session.exec(select(func.count()).select_from(AtsBoard).where(
                    AtsBoard.status == "candidate")).one()}
    finally:
        if own:
            session.close()


def run(budget_s: int = 3 * 3600, *, commoncrawl: bool = True) -> dict:
    """Every seed (each its own scrape_run row), then verification, then the report."""
    t0 = time.monotonic()
    found = Found()
    out: dict = {}

    def left(share: float) -> int:
        return max(60, int((budget_s - (time.monotonic() - t0)) * share))

    async def searches():
        async with make_client() as http:
            res = {}
            for nm, fn in (("hn", _hn), ("yc", _yc), ("workable", _workable)):
                with runs.track_run(f"index.{nm}", kind="discover") as rec:
                    try:
                        res[nm] = await fn(http, found)
                        rec.absorb(res[nm])
                    except Exception as e:  # noqa: BLE001 — one seed must not end the run
                        res[nm] = {"error": f"{type(e).__name__}: {str(e)[:160]}"}
                        rec.fail(e)
            return res

    out.update(asyncio.run(searches()))
    if commoncrawl:
        with runs.track_run("index.commoncrawl", kind="discover") as rec:
            try:
                out["commoncrawl"] = seed_commoncrawl(found, budget_s=left(0.35))
                rec.absorb(out["commoncrawl"])
            except Exception as e:  # noqa: BLE001
                out["commoncrawl"] = {"error": f"{type(e).__name__}: {str(e)[:160]}"}
                rec.fail(e)
    with runs.track_run("index.candidates", kind="discover") as rec:
        out["candidates_added"] = store_candidates(found)
        rec.add(new=sum(out["candidates_added"].values()))
    with runs.track_run("index.names", kind="discover") as rec:
        out["names"] = seed_names(found, budget_s=left(0.3))
        rec.absorb(out["names"])
    with runs.track_run("index.verify", kind="discover") as rec:
        try:
            out["verify"] = verify(budget_s=left(0.95))
            # "live" boards are the companies this run admitted: count them as new (the row said 0 new on
            # 2026-12-06 after 21,440 boards were checked)
            rec.absorb({k: v for k, v in out["verify"].items() if k not in ("poll", "verified_ids")}
                       | {"fetched": out["verify"].get("checked", 0), "new": out["verify"].get("live", 0)})
        except Exception as e:  # noqa: BLE001 — what was verified is committed batch by batch; report anyway
            out["verify"] = {"error": f"{type(e).__name__}: {str(e)[:160]}"}
            rec.fail(e)
    try:
        out["report"] = report()
    except Exception as e:  # noqa: BLE001 — the summary must not turn a finished run into a failed one
        out["report"] = {"error": f"{type(e).__name__}: {str(e)[:160]}"}
    out["seconds"] = round(time.monotonic() - t0)
    log.info("index_discover: %s", {k: v for k, v in out.items() if k != "report"})
    return out


__all__ = ["Found", "SURTS", "blocks_for", "board_name", "clean_title", "report", "run", "seed_commoncrawl",
           "seed_names", "slug_from_url", "store_candidates", "verify"]
