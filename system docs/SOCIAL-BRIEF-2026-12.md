# ZoNuLy P9: Social Discovery Layer (Bluesky, Mastodon, HN, optional X)

> For the coding agent. This is an **add-on to `system docs/MASTER-BRIEF-2026-12.md`** (phases P0–P8). Save it as `system docs/SOCIAL-BRIEF-2026-12.md`.
> All rules, checkpoints (A–D) and standing decisions from the master brief still apply. This brief is Tejmul's approval for P9.1–P9.8. Stop only at the checkpoints listed in §0.
> Build it **after P1 (freshness) and P2 (board index) are working**, because this layer feeds them.

(Received from Tejmul on 2026-12-06; saved verbatim.)

---

## 0. The one rule that matters most

**A social post is a lead, never a job.** A post only *suggests* a company. Nothing from social media reaches Today's 10 or the CSV until the existing pipeline confirms a **live, open, fresher, software, India-eligible role on the company's own ATS or careers page**.

Flow:
```
post → prefilter → classify → resolve company → admission.admit() → careers_ats/discover → ats_board (hot/warm tier) → poll → classifiers → verified role → Today's 10 / CSV
```

**Checkpoints for this brief:**
- **(A)** Any paid call, including turning on the X API, buying OpenRouter credits, or adding a Brave Search card. All are **off by default**.
- **(E)** Before deleting X cookies from `.env`, show Tejmul what will be removed.

---

## P9.1 X: lock down what exists

**Why:** X has no free API, no logged-out search, and the Nitter/XCancel mirrors are shut. X's Terms ban scraping and allow liquidated damages. Automating searches with Tejmul's own logged-in session is the worst case, because it can get the account he uses for job outreach banned.

- **Logged-in mode off for good:** make logged-in mode in `research/x_search.py` impossible to enable. Remove the code path, or make it raise an error with a clear message. Keep any public-page-only code only if it never uses cookies.
- **Remove the cookies:** delete `X_AUTH_TOKEN` and `X_CT0` from `.env` (checkpoint E). Add a startup check in `doctor` that fails if they reappear.
- **No mirrors or scraping services:** don't add Nitter instances, XCancel, RSSHub X routes, "viewer" sites, or third-party scraping resellers (twitterapi.io, SocialData, Apify X actors). They are all built on scraping that X's Terms forbid.
- **Record the decision** with `kg note`, and add one dated line to CLAUDE.md: "X: official API only, never cookies or scrapers."

---

## P9.2 Storage: `social_signal` table + company resolver

### Table (via `db.ensure_columns()` / create-if-missing; never delete rows)
```sql
CREATE TABLE IF NOT EXISTS social_signal (
  id              INTEGER PRIMARY KEY,
  platform        TEXT NOT NULL,          -- bluesky|mastodon|hn|x_api|manual
  post_uri        TEXT NOT NULL UNIQUE,   -- at://…, https://instance/@u/id, hn item id, x status id
  author_handle   TEXT,
  author_bio_url  TEXT,
  posted_at       TEXT NOT NULL,          -- UTC ISO8601
  fetched_at      TEXT NOT NULL,
  text            TEXT NOT NULL,
  links_json      TEXT,
  signal_type     TEXT NOT NULL,          -- hiring|funding|launch|other
  roles_json      TEXT,
  remote_scope    TEXT,                   -- global|india_ok|region_locked|unknown|onsite
  job_url         TEXT,
  ats_type        TEXT,
  ats_slug        TEXT,
  company_name    TEXT,
  company_domain  TEXT,
  resolution_path TEXT,                   -- ats_link|bio|mention|search
  confidence      REAL NOT NULL,
  llm_model       TEXT,
  status          TEXT NOT NULL DEFAULT 'new',  -- new|admitted|rejected|no_match|verified_open|stale
  company_id      INTEGER REFERENCES company(id),
  verified_job_id INTEGER,
  reject_reason   TEXT
);
CREATE INDEX IF NOT EXISTS ix_ss_domain ON social_signal(company_domain, posted_at);
CREATE INDEX IF NOT EXISTS ix_ss_status ON social_signal(status, confidence);
```

### `research/company_resolver.py` (shared by every social source)
Resolve a company in this order, recording which step worked in `resolution_path`:
1. **ATS link in the post:** parse `jobs.ashbyhq.com/<slug>`, `boards.greenhouse.io/<slug>` / `job-boards.greenhouse.io/<slug>`, `jobs.lever.co/<slug>`, `apply.workable.com/<slug>`, `ats.rippling.com/…`, `jobs.gem.com/…`, `*.pinpointhq.com`, `*.teamtailor.com`, `*.jobs.personio.de`, `*.breezy.hr`, `*.bamboohr.com/careers`, `ycombinator.com/companies/<slug>/jobs`, `wellfound.com/company/<slug>`. This gives `ats_type` + `ats_slug` directly with no LLM.
2. **Company domain** from a link in the post, the author's bio or website field, or a pinned link.
3. **`@company` mention** in the post, resolved through that account's bio or website.
4. **Last resort:** one SearXNG query (`"<name>" careers`), plus a Brave/Exa query only if checkpoint A was approved.

Normalise the domain to the registered domain (`tldextract`). Ignore link shorteners, linktree-style pages and social domains as company domains.

---

## P9.3 Prefilter and classification (cheap first, LLM last)

### Step 1: free regex prefilter (must remove more than 90% of the stream)
Keep a post only if it has **an intent phrase** AND (**an engineering role term** OR **an ATS/jobs link**).
- **Intent:** we're hiring, we are hiring, I'm hiring, hiring a, join us, join our team, founding engineer, first engineer, forward deployed, looking for a … engineer, DM me, send me your github, open role(s), raised, seed round, pre-seed, Series A/B, launch hn.
- **Roles:** engineer, developer, backend, full-stack/fullstack, frontend, AI engineer, ML engineer, LLM, agents, platform, infra, SRE, devops, founding.
- **Drop:**
  - #opentowork and "looking for a job" posts (job seekers);
  - recruiter or agency spam, and "unpaid" / "equity-only" offers;
  - crypto shilling;
  - non-English posts, unless they contain an ATS link.

### Step 2: deterministic link parsing
Run the company resolver's step 1 on all links. A post with an ATS link skips the LLM for company identity.

### Step 3: batched LLM classification (`classifiers/social_post_llm.py`)
- Use OpenRouter `:free` via `openrouter.py` and the `llm_call` ledger. Use **instructor** (Pydantic) so output is validated JSON.
- Batch 5–10 posts per call. Schema per post: `is_hiring, is_funding, company_name, company_domain, roles[], seniority, remote_scope, locations[], job_url, contact_mode (ats|dm|email|form), confidence`.
- **Rate limits:** free models allow 20 requests/min. Without purchased credits the cap is about **50 free requests a day**; with a one-time ≥10-credit purchase it's about 1,000/day. Build a daily LLM budget in `config.yaml` (`social.llm_daily_calls: 40`). When it runs out, fall back to **rules-only classification** (regex + link parsing) and mark `llm_model='rules'`.
- **Decision for Tejmul (checkpoint A):** a one-time OpenRouter credit purchase (about $10.80 by card for $10 of credits) raises the free-model cap to about 1,000/day. Ask; don't buy.

### Step 4: confidence score (0–1)
| Evidence | Points |
|---|---|
| ATS link | +0.40 |
| Domain resolved from link or bio | +0.20 |
| Explicit role match (backend, full-stack, AI, FDE, founding…) | +0.15 |
| Remote stated | +0.10 |
| Author looks like founder/CTO/eng lead (bio keywords) | +0.10 |
| Funding mention | +0.05 |
| Recruiter/agency, unpaid, or equity-only | −0.30 |

Drop below 0.4 (`status='rejected'` with a reason; never delete).

### Step 5: dedupe
Unique on `post_uri`. Collapse signals per (company_domain, 14-day window). Mastodon federated copies are deduped by the post's `uri`, not its local id.

---

## P9.4 Sources

### (1) Bluesky Jetstream: free, no login (`scrapers/social/bluesky_jetstream.py`)
- WebSocket consumer on a public Jetstream host (e.g. `jetstream1.us-east.bsky.network` / `jetstream2.us-west.bsky.network`; v2 hosts `jetstream.us-east.bsky.network`). Filter to posts with `wantedCollections=app.bsky.feed.post` (v1) or `collections` (v2). **Verify the parameter names against the live docs before coding.**
- **Run as one long-lived process** (launchd `KeepAlive`, not a cron tick):
  - filter each message **as it arrives** and never buffer the stream;
  - write matches in batches of ≤ 100 every ≤ 60 s;
  - memory guard: if the process passes 300 MB RSS, exit cleanly and let launchd restart it;
  - save the `time_us` cursor every batch and resume from it after a restart (live-tail only; historical replay on Bluesky's v2 hosts needs a key and is metered, so don't use it).
- Reconnect with backoff on disconnect. Write a `scrape_run` row every 15 minutes with counts (messages seen, prefilter kept, signals stored).
- Health: red if no messages for 10 minutes while the process is up.
- For catch-up after long downtime, Bluesky `searchPosts` with an **app password** (not a personal session cookie) is optional and off by default. Ask Tejmul before creating one.

### (2) Mastodon hashtag poller: free (`scrapers/social/mastodon_tags.py`)
- `GET https://<server>/api/v1/timelines/tag/<tag>?limit=40&since_id=<last>` on `hachyderm.io`, `fosstodon.org`, `mastodon.social`, `mas.to` (list in `config.yaml`).
- Tags: `hiring`, `getfedihired`, `FediHire`, `remotejobs`, `techjobs`, `fedihired`.
- Every 45 min. Per-server semaphore 1, well under 300 requests/5 min. Store `since_id` per (server, tag).
- A server returning 401/422 for public timelines is marked `gated` in config and skipped, not retried in a loop.

### (3) Hacker News via Algolia: free, highest quality per post (upgrade `scrapers/hn_hiring.py`)
- Monthly "Ask HN: Who is hiring?" by `whoishiring`: find it with `hn.algolia.com/api/v1/search_by_date?tags=story,author_whoishiring`, fetch the whole thread with `/api/v1/items/<id>` (one request).
  - On the first weekday of each month: full pull.
  - Then re-pull every 6 h for 10 days to catch late comments.
  - Each top-level comment = one `social_signal` (platform `hn`).
- Daily: `search_by_date` for `"Launch HN"`, `"founding engineer"`, `"we're hiring"` → `launch`/`hiring` signals.
- Tag comments that invite email ("email me at…") with `contact_mode='email'` and keep the address as **found** for the CSV rules in the master brief (P4), linked to the company.

### (4) X official API: OFF by default, checkpoint A (`scrapers/social/x_api_official.py`)
Build it, test it with fixtures, ship it **disabled**. Tejmul can enable it later for a capped trial.
- **Auth:** a developer-app bearer token in `.env` as `X_API_BEARER`. Never cookies.
- **Endpoint:** `GET /2/tweets/search/recent` (last 7 days), `max_results` 10–100.
- **Pricing:** pay-per-use, about $0.005 per post returned (verify on docs.x.com before enabling).
- **Hard caps in config:** `x_api.enabled: false`, `x_api.daily_post_cap: 300`, `x_api.monthly_usd_cap: 50`. The adapter stops when either is reached and writes a `scrape_run` row saying so. Track spend in the `llm_call`-style ledger (`api_spend` table or reuse the ledger with `provider='x_api'`).
- **Schedule:** 2× a day.
- **Queries** (6–10, in config), for example:
  - `("founding engineer" OR "forward deployed engineer" OR "we're hiring") (ashbyhq OR greenhouse OR lever OR remote) -is:retweet -is:reply lang:en`
  - `("hiring" OR "join us") ("AI engineer" OR "LLM" OR "agents") (remote OR worldwide OR anywhere) -is:retweet lang:en`
  - `("raised" OR "seed round" OR "Series A") (hiring OR "growing the team") -is:retweet lang:en`
- **Trial rule:** if enabled, run for 2–4 weeks, then report **cost per verified eligible role** vs the free sources. Recommend keep or turn off.

### Not built (and why)
- **Reddit:** API access needs approval; unauthenticated `.json` is unreliable.
- **Threads:** keyword search needs Meta App Review.
- **LinkedIn:** no free post API; scraping is banned.
- **Discord/Slack:** automated reading breaks server rules; manual only.
- **Common Crawl / search engines for X posts:** coverage is poor and delayed. SearXNG/Brave are only for company resolution, never for scheduled X post discovery.

---

## P9.5 Hand-off into the main pipeline

| Signal | What happens |
|---|---|
| Hiring post **with an ATS link** | `admission.admit()` → add/confirm `ats_board` → **hot tier for 7 days** (poll every 3 h) |
| Hiring post, domain resolved, no ATS link | admit (if confidence ≥ 0.6, or 2 independent signals in 14 days) → `careers_ats/discover` → hot tier if a board is found, else `status='no_match'` and re-check weekly for 4 weeks |
| Funding / launch post | admit → **warm tier for 30 days**; raised to hot only once a board exists and has an engineering role |
| "DM me", no link, no domain | stored as a lead only; shown on a "Warm leads" list for manual outreach; **never** in Today's 10 or the CSV |
| Google Form / Typeform / Notion job page | counts only if on, or linked from, the company's own domain, and still accepting answers |

When a polled role passes the classifiers, set the signal's `status='verified_open'` and `verified_job_id`. In Today's 10, show "seen on Bluesky / HN / Mastodon / X" as context, plus a small freshness boost (configurable, default +5 points on `apply_score`).

---

## P9.6 Schedule (adds to the master brief's P0.5 table; same alignment rules: budget ≤ 0.8 × interval, staggered minutes, lock skips = `skipped`)

| Job | When | Budget | Notes |
|---|---|---|---|
| `social.bluesky` | always on (launchd `KeepAlive`) | n/a | memory guard 300 MB; `scrape_run` every 15 min |
| `social.mastodon` | every 45 min at :20 | 5 min | per-server semaphore 1 |
| `social.hn` | daily 09:00 IST; monthly full pull + every 6 h for 10 days | 5 min | Algolia, 1 request per thread |
| `social.classify` | every 30 min at :50 | 10 min | batched LLM within the daily budget, then rules-only |
| `social.resolve` | every 30 min at :10 | 15 min | resolver + admission + ATS discovery queue |
| `social.x_api` | 08:00 and 20:00 IST, **only if enabled** | 5 min | hard post and USD caps |

All jobs write `scrape_run`. Add them to the Scrapers page and the source report.

---

## P9.7 Measurement (what decides keep/drop)

Per platform, for the first 4 weeks, `/api/sources/health` and the 7-day source report show:
- posts seen → kept by prefilter → signals → unique new companies → ATS board found → **verified eligible roles**;
- LLM calls used and fallback rate;
- for X only: USD spent and **cost per verified eligible role**.

Rule: a social source that adds **fewer than 1 new verified eligible role per week** after 4 weeks is recommended for switch-off (config only).

Starting expectations to calibrate against (estimates, not measurements):
- Bluesky + Mastodon: 3–10 new companies a day, 0–2 verified roles a day.
- HN: 100–200 companies a month, 10–30 verified roles a month.
- X at 300 posts a day: 15–40 new companies a day, 1–4 verified roles a day.

---

## P9.8 Tests (no network; recorded fixtures)

- **Prefilter:** 40+ real-style post texts, including seekers (#opentowork), recruiters, crypto, "hiring" in other senses, non-English with an ATS link.
- **Resolver:** every ATS URL pattern above; bio-domain resolution; shortener/linktree rejection.
- **Classifier:** schema validation; rules-only fallback when the daily budget is 0.
- **Confidence scoring and dedupe:** Mastodon federated copies; same company in 14 days.
- **Jetstream:** cursor resume, reconnect, memory-guard exit, batch writes (use a fake WebSocket).
- **X adapter:** refuses to run when `enabled: false`; stops at the post cap and the USD cap; never reads cookie env vars.
- **Hand-off:** an ATS-link signal creates a hot `ats_board`; a "DM me" signal never reaches Today's 10 or the CSV.
- **`doctor`:** fails if `X_AUTH_TOKEN` or `X_CT0` exist.

---

## Deliverables back to Tejmul
1. The P9.1 lock-down done (what was removed from `.env` and code).
2. Bluesky, Mastodon and HN live, with the first 24 h of counts per stage.
3. The X adapter built, tested and **off**, with the cost it would have at 300 posts/day.
4. After 7 days: the social source report (per-platform funnel and verified roles), merged into the master source report.
5. Decisions for Tejmul: OpenRouter one-time credits (yes/no); X API capped trial (yes/no); Bluesky app password for catch-up search (yes/no).
