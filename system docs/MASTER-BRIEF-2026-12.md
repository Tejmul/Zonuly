# ZoNuLy Master Brief: fixes, new sources, exact CSV, and restart

> For the coding agent. Paste this whole file, or save it as `system docs/MASTER-BRIEF-2026-12.md` and read it first.
> Written 6 Dec 2026. It **supersedes** `system docs/UPGRADE-BRIEF-2026-12.md` wherever they differ. Keep the old file and add a line at its top pointing here.
> WP2 (observability: `scrape_run`, `health.py`, `/api/runs`, `/api/sources/health`, `/api/funnel`, `/api/today`) is **done**. Build on it.

---

## 0. Approval and how to work

**This brief is Tejmul's numbered approval for phases P0–P8 below.** Work through them in order without waiting between phases. Stop and ask only at these checkpoints:

- **(A)** before any paid call (Apify, Hunter, scrape.do, Exa, paid OpenRouter);
- **(B)** before changing the SQLite proof triggers (show the plan first; see P4);
- **(C)** before deleting any backup file;
- **(D)** if a pre-flight check in P0 fails in a way this brief does not cover.

Unchanged rules from CLAUDE.md: back up before schema or bulk changes; **never delete rows** (mark, quarantine or close with a reason); never construct or guess an email address; public/guest pages only, never logged-in accounts; OpenRouter `:free` only; every fix gets a test; all counts come from `metrics.py`; record work with `kg note` and `kg build`; commits have no Co-Authored-By or "Generated with" trailers.

**Verify, don't trust.** Endpoints in this brief come from research and community write-ups, not vendor docs. Before building each adapter, fetch one live response, save it as a test fixture, and adapt to the real shape.

### Tejmul's standing decisions (these override older docs)
1. **Global remote, pay first.** Any country. Hard filter: *can this company hire someone living in India?* Pay floor $24K/yr USD-equivalent, target $50K, upside flag at $100K+.
2. **No visa or sponsorship features.** None in scoring either.
3. **ZoNuLy does not send email.** Tejmul sends with his own n8n setup. ZoNuLy's output is the CSV (§P5). `tick.send` and every send path stay off.
4. **Found emails are allowed.** An address found at a real source (company page, GitHub, LinkedIn public page, HN post…) goes into the CSV as `found`. An address **constructed from a pattern** is still never stored as usable and never exported.
5. **Freshness beats volume.** Open, recently posted roles come first. Closed roles must be detected automatically.
6. **Apply first, then ask for a referral.** A daily "Today's 10" apply list with direct links; after Tejmul marks a role Applied, its company's people go into the CSV with an "I applied" message.
7. **Hosting is a separate later task.** Keep new code portable (no macOS-only paths); don't create cloud resources.

---

## P0. Pre-flight alignment check, fixes, and restart scraping NOW

Goal: today, the existing scrapers run again on a correct schedule, and nothing breaks while the later phases are built.

### P0.1 Repository and deploy safety
- Commit WP2 on a branch `upgrade/wp2-observability`, let CI run. **Check:** the smoke test passes against `demo.db`. **If it fails** because the snapshot schema is older than the code: regenerate with `python scripts/make_demo_db.py` (addresses stay masked), commit `demo.db.gz` on the same branch, rerun CI. Merge to `main` only when green (a push to `main` deploys to Catalyst).
- Do the same for every later phase: one branch per phase, CI green, then merge.

### P0.2 Disk space
- **Check:** at least **20 GB free** before scraping resumes (the 20K-board index in P2 will grow the DB).
- **Fix:** keep the newest 3 backups in `data/backups/`; compress older ones with zstd and show the list and space saved (checkpoint C before deleting any uncompressed original). Add a daily backup job that uses `sqlite3 .backup`, compresses with zstd, and keeps the newest 3 plus one per week for 4 weeks.
- **Fix (storage growth):** store full job descriptions **only for jobs that pass the title + fresher + software gate**. For all other jobs store title, location, URL, dates and a description hash. This is "not ingesting", not deleting.

### P0.3 Schedule timing alignment (check every scheduled job)
For each launchd plist and each job kind, list: interval, time budget, lock, typical duration (from `scrape_run` once it has data, else logs).

- **Check: budget vs interval.** `config.yaml` has `tick.budget_seconds: 2400` (40 min) while `tick.free` fires every 600 s (10 min). Runs that find the lock held simply exit, so in practice the job runs about every 40+ minutes and most firings are wasted.
  **Fix:** every job must satisfy `budget ≤ 0.8 × interval`. Use the schedule in P0.5 (e.g. `tick.free` every 30 min with a 20-min budget). A firing that finds the lock held writes a `scrape_run` row with `status='skipped'`, and **skipped must never turn health red**.
- **Check: double schedulers.** The API's APScheduler (`api.scheduler`) and launchd must never both run the same job. **Fix:** launchd is the only scheduler; keep `api.scheduler: false`. Remove any duplicate scrape/poll job from the in-process scheduler config.
- **Check: SQLite contention.** Several jobs writing at once causes "database is locked". **Fix:** `busy_timeout` ≥ 30 s in `db._sqlite_pragmas`; short transactions (batch commits of ≤ 500 rows); stagger job start minutes (P0.5); a WAL checkpoint (`PRAGMA wal_checkpoint(TRUNCATE)`) after each big poll run and in the nightly backup job, so the `-wal` file can't grow without limit.
- **Check: time zones.** Store every timestamp in **UTC**. Schedule times in `config.yaml` are written in **IST** and converted. The daily outputs run at fixed IST times.
- **Check: the Mac sleeping.** launchd jobs don't run while the Mac sleeps. **Fix (until hosting):** wrap the scheduler entry point with `caffeinate -i` while on power, and log a `scrape_run` row on wake that notes how long the gap was. Healthchecks pings (P0.4) make missed runs visible.
- **Check: per-host politeness.** One shared async client with a **per-host semaphore** (default 2, configurable per host), exponential backoff on 429/5xx, an identifying User-Agent, gzip, keep-alive. Never retry a 429 faster than `Retry-After`.

### P0.4 Switches to confirm before restart
- `outreach:paused` stays on; `tick.send` stays unloaded. **Paid jobs stay unloaded** (`apify`, `tick.paid`, and any Hunter/scrape.do/Exa use) because the budget is $0. Free people sources still run.
- **Terms-of-service switches (from the source research):** turn **off** Agent Reach's LinkedIn-jobs route and any JobSpy Indeed/LinkedIn mode (both platforms' terms forbid scraping). Keep Agent Reach's other public routes running and measured. Do not build SmartRecruiters (its API robots.txt blocks everyone except LinkedInBot) or Getro VC boards (terms forbid scraping).
- Reacher stays off in the tick (already done).
- Healthchecks: ping URL `[TEJMUL FILLS IN]` via `[email/Telegram]`. If empty, keep pings off.
- SEC User-Agent contact: `[TEJMUL FILLS IN real monitored email]`.

### P0.5 Target schedule (IST; stagger minutes to avoid write clashes)

| Job | When | Budget | What |
|---|---|---|---|
| `tick.free` (existing: scrape/fill/people-free) | every 30 min at :05/:35 | 20 min | existing pipeline slices |
| `feeds.fast` (P3) | every 2 h at :15 | 10 min | Himalayas, Jobicy, Remote OK, WWR, Arbeitnow, Workable search; HN thread hourly on the 1st–3rd |
| `poll.hot` (P1/P2) | every 3 h at :45 | 40 min | hot-tier boards |
| `poll.warm` | daily 01:00 | 90 min | warm-tier boards |
| `poll.cold` | Sunday 03:00 | 2 h | cold-tier boards |
| `funding.rss` (P3) | hourly at :25 | 5 min | India/US/EU funding feeds |
| `funding.formd` (P3) | daily 06:00 | 15 min | SEC Form D |
| `index.discover` (P2) | Saturday 02:00 | 3 h | Common Crawl, slug datasets, yc-oss diff |
| `today10` + daily report (P6) | daily 07:30 | 10 min | apply list, report, CSV if enabled |
| `audit` | hourly at :55 | 5 min | health rules |
| `backup` | daily 00:30 | 20 min | backup + zstd + WAL checkpoint |

### P0.6 Restart procedure
1. Run every job once by hand with a small budget (`--limit`/dry-run where it exists). Show: duration, rows written, errors, `scrape_run` rows.
2. Run `python scripts/run.py health` and the test suite.
3. Load the launchd jobs **for scraping, enrichment, free people search, audit and backup only**. Show `launchctl list | grep zonuly` before and after.
4. Restart the API so `/api/*` serves the new code.
5. After 2 hours, report: per job, runs, skips, failures, new jobs, new companies. Fix anything red before moving on.

New jobs from later phases are added to launchd **as each phase passes its tests**, so scraping keeps running the whole time.

---

## P1. Freshness: posted dates, open/closed, tiers

**Why:** the database holds roles found in October and November, many already filled. ZoNuLy must know what is open *now*.

- **New board table `ats_board`:** `id, company_id, ats, slug, host, status (live|dead|moved|unknown), discovered_via, first_seen_at, last_ok_at, last_error_at, consecutive_misses, tier (hot|warm|cold), next_poll_at, etag, last_modified, id_set_hash, job_count, eng_job_count, fresher_job_count`. A company can have more than one board.
- **Job fields:** `posted_at` (from the board's own date), `last_seen_at`, `missing_count`, `closed_at`, `close_reason`. Board date fields: Greenhouse `first_published`/`updated_at`, Lever `createdAt`, Ashby `publishedAt`, Workable `published_on`, Gem `first_published_at`, Personio `createdAt`, Breezy `published_date`, Teamtailor `pubDate`, Workday detail `startDate`, Recruitee `published_at`. Where none exists (Pinpoint, BambooHR list), use `first_seen_at` and mark `posted_at_source='first_seen'`.
- **Closed-job rule:** a job missing from a **complete, successful** snapshot gets `missing_count += 1`; at **2 consecutive misses** set `status='closed'`, `closed_at`, `close_reason='missing_from_board'`. **Never** count a miss on a 5xx, 429, timeout, partial page, or a 304. A job that reappears is reopened (logged).
- **Board-level outcomes:** a 404 for the whole board (Greenhouse, Ashby, Gem, Pinpoint) or a redirect to the vendor homepage (BambooHR, JazzHR) means the company left that ATS: set `status='moved'` and queue `careers_ats/discover` for the company. Never close its jobs from a dead-board signal alone; close them only after rediscovery fails twice.
- **Cheap polling:** fetch lists **without descriptions**; compute a hash of the sorted job-ID set; if unchanged, update `last_seen_at` only and stop. Fetch details only for new IDs. Send `If-None-Match`/`If-Modified-Since` only when stored, and treat 304 as "unchanged". Measure ETag support per host and record it.
- **Tiers** (thresholds in `config.yaml`): **hot**: a fresher/eligible engineering role seen in the last 30 days, or a funding event in the last 90 days, or YC `isHiring`; every 3 h. **Warm**: any tech role; daily. **Cold**: no tech role for 60 days; weekly. Re-tier after every poll.
- **"New today":** `posted_at` (or `first_seen_at`) within 24 h. Count on `/api/today`; sort to the top of every list.
- **Backfill:** run one full poll of all existing boards to set `last_seen_at` and close what's gone. Report before/after open-job counts.

**Tests:** closed after 2 misses; never closed on 429/5xx/304; reopen; board moved → rediscovery queued; tier transitions; hash short-circuit.

---

## P2. Discovery: build the ATS board index (the biggest gain)

**Why:** aggregators like Hiring Cafe get their freshness by polling company ATS boards directly. ZoNuLy can do the same for free and grow from a few thousand to an estimated **15,000–20,000 live boards**.

**Seeds** (each writes `scrape_run`; every new board is verified with one live request before it becomes `live`; every new company goes through `admission.admit()`):

1. **Common Crawl URL index** (`scrapers/discover_commoncrawl.py`): query the latest 3 crawls for `job-boards.greenhouse.io/*`, `boards.greenhouse.io/*`, `jobs.ashbyhq.com/*`, `apply.workable.com/*`, `*.teamtailor.com/*`, `*.jobs.personio.de/*`, `ats.rippling.com/*`, `jobs.gem.com/*`, `*.pinpointhq.com/*`, `*.bamboohr.com/careers*`, `*.breezy.hr/*`, `*.myworkdayjobs.com/*`.
   - Read **every** result page (`showNumPages` then page through), because the index is sorted and a `limit` silently drops later slugs.
   - Retry 502/504 up to 20 times with backoff. If the CDX server is too flaky, use the static `cluster.idx` with HTTP range reads.
   - Lever is rarely in Common Crawl; find Lever slugs from the other seeds.
2. **Open slug datasets** (`scripts/import_slug_datasets.py`): e.g. GitHub `lybrian/company-dataset`, `pa-nuzz/company-dataset`, `datakit457/ats-company-slugs`. **Check each licence** before importing; record source and licence. About half of slugs in such lists are dead, so verify before `live`.
3. **Workable cross-employer search:** `GET jobs.workable.com/api/v1/jobs?query=<role>&day_range=1&workplace=remote` (paginate with `nextPageToken`). Ingest jobs and mine `apply.workable.com/<slug>` boards. Undocumented, so be gentle (per-host semaphore 1).
4. **YC:** `yc-oss.github.io/api/companies/hiring.json` daily. Diff against yesterday; new `isHiring:true` → resolve the ATS → hot tier.
5. **HN Who's Hiring via Algolia:** `hn.algolia.com/api/v1/search_by_date?tags=story,author_whoishiring` → `api/v1/items/<id>` (whole thread in one request). Extract company URLs → resolve the ATS. Tag posts that invite email ("email me at…") as `channel=hn_invite`.
6. **Funding events** (P3) → resolve the ATS → hot tier for 90 days.
7. **Name probing:** for seed companies with no known board, try the name as a slug on Greenhouse, Ashby, Lever, Workable, Gem and Rippling (404 = none). Prefer the slug the company's own Apply link uses. **Busiest-board rule:** if several boards match, keep the one with the most open jobs.

**Report after the first full run:** boards by ATS × status, live boards with ≥1 engineering role, with ≥1 fresher role, and runtime.

---

## P3. Sources: new adapters, feed upgrades, and what to switch off

### New ATS adapters (`scrapers/ats_extra.py` or one file each; register in `scrapers/__init__.py` and `careers_ats/discover`)

| ATS | Endpoint | Notes |
|---|---|---|
| Workable | `GET apply.workable.com/api/v1/widget/accounts/<slug>` (`?details=true` only for new IDs) | whole board in one call |
| Rippling | `GET api.rippling.com/platform/api/ats/v2/board/<slug>/jobs?page=0&pageSize=1000` | one row per location: de-duplicate by job uuid; pay on the detail endpoint |
| Gem | `GET api.gem.com/job_board/v0/<board>/job_posts/` | documented public API; dates included |
| Pinpoint | `GET <co>.pinpointhq.com/postings.json` | no posted date: use first_seen |
| Personio | `GET <co>.jobs.personio.de/xml?language=en` (also `.com`) | XML; has seniority |
| Teamtailor | `GET <co>.teamtailor.com/jobs.rss` (or custom careers domain) | 100 per page |
| BambooHR | `GET <co>.bamboohr.com/careers/list` (Accept JSON); detail `/careers/<id>/detail` | redirect to bamboohr.com = no board |
| Breezy | `GET <co>.breezy.hr/json` | |
| Recruitee | `GET <co>.recruitee.com/api/offers/` | watch for a new key requirement; skip cleanly if it appears |
| Workday | `POST https://<tenant>.wd<N>.myworkdayjobs.com/wday/cxs/<tenant>/<site>/jobs` with `{"appliedFacets":{},"limit":20,"offset":0,"searchText":"software"}` | **curated tenants only** (copy `wdN` and site from the careers URL); 20 per page, total capped at 2,000; semaphore 1 per host; close jobs only after a complete pass |
| JazzHR (optional) | HTML `<co>.applytojob.com/apply` + JSON-LD | closed posting returns 410 |

**Existing adapters:** Ashby, add `includeCompensation=true` and drop `isListed:false`. Greenhouse, add `pay_transparency=true` on detail fetches.

### Feed upgrades (`feeds.fast`)

| Feed | Change |
|---|---|
| Himalayas | add `/jobs/api/search?worldwide=true` and a timezone query covering UTC+5:30, plus the existing `country=India`; use cursor paging; apply via `applicationLink`; credit Himalayas |
| Jobicy | `GET jobicy.com/api/jobs?geo=apac` and `geo=anywhere`; cache; honor `Retry-After`; credit Jobicy |
| Arbeitnow | `GET arbeitnow.com/api/job-board-api` (+ UK variant); `remote` flag |
| Remote OK | keep; skip the first array element (legal notice); keep attribution |
| Remotive | at most once a day (data is delayed 24 h; rate-limited) |
| Adzuna | only if Tejmul provides a free key: `max_days_old=1`, countries us/gb/in, stay ≤ 250 calls/day |
| SEC Form D | daily; EDGAR full-text search `forms=D` + date range; parse `primary_doc.xml`; User-Agent from P0.4; ≤ 5 req/s; tech industry group only |
| Funding RSS | India: `inc42.com/feed/`, `yourstory.com/feed`, ETtech funding RSS, `indianstartupnews.com/rss`. Global: Crunchbase News, TechCrunch, EU-Startups (verify each URL). Extract round/amount with `guardrails.parse_funding_text()`, LLM `cheap` only as fallback |

### Switch off or demote (config switches, no code deletion)
- **Off:** Agent Reach LinkedIn-jobs route; JobSpy Indeed/LinkedIn modes; SmartRecruiters; Getro boards; Jooble.
- **Demote:** India job boards (fallback only, when `india_lane` is on); Wellfound (keep only if it works on public pages without login).
- After 7 days of `scrape_run` data, produce the **source report**: per source, unique admitted companies, unique fresher roles, share of the Today's 10 and CSV rows it produced, failure rate, average duration. Recommend keep/disable for every source, Agent Reach's remaining routes included.

---

## P4. Data quality fixes (seen in Tejmul's last CSV) + emails

Tejmul's last export (114 rows, 33 companies) showed these defects. Each needs a fix **and a regression test** built from these exact strings:

| Defect seen | Example | Fix |
|---|---|---|
| Scraped date text inside the title | "Forward Deployed AI Engineer 292 days ago", "System Engineer 36 days ago" | `normalize.clean_title()`: strip "N days/weeks/months ago", "Posted …", "New", trailing counts. Parse that text as a fallback `posted_at` |
| A role posted 292 days ago got exported | same | CSV and Today's 10 exclude roles with `posted_at` older than `max_role_age_days` (default 60) or `status='closed'` |
| Company name prefixed to the title | "Tracxn - Backend Developer" | strip a leading/trailing company name plus separator |
| Truncated titles | "Lab Engineer/Assistant-Electronics ..." | never store titles ending in "..." from a list page; fetch the full title from the detail page |
| Senior roles leaking through | "AI SSE", "BDC Platform Administrator 7+", "Software Engineer II" | `fresher.py`: treat SSE / Senior / Staff / Lead / Principal / "N+" years (N ≥ 3) as senior; treat "II" as not-fresher unless the posting says 0–2 years; keep `fresher.eligible()` as the single definition |
| Non-software roles | "Electro Optics Engineering Intern", "Lab Engineer/Assistant-Electronics" | extend the software-only domain gate with title keywords (electronics, optics, mechanical, lab assistant, hardware, VLSI, RF, civil…) |
| Generic placeholders | "Multiple Engineering Positions" | not a role: skip as a CSV role; use the best specific open role at that company instead |
| Casing | "DATA SCIENTIST" | title-case all-caps titles, keeping acronyms (AI, ML, AWS, SRE…) |

Run the cleaner over all existing jobs (as a backfill with a dry-run report first) and re-evaluate fresher/software flags.

### Emails: found addresses go to the CSV (checkpoint B)
- Usable for export: `contact.email` (proved) → `Email Status = verified`; `contact.email_unverified` **with a real `email_source`** (page, github, linkedin public page, hn post, team page…) and **not** flagged by `looks_guessed()` / `name_shaped()` construction → `Email Status = found`.
- Never usable: constructed or pattern-made addresses, `rejected:guessed`, removed, bounced, suppressed, `do_not_contact`, quarantined names.
- **Plan first:** show which SQLite triggers and `review_mode.lead_problem()` checks block `found` addresses from export, and the smallest change that allows export of found-but-not-constructed addresses while keeping the "never guessed" trigger intact. Apply it after Tejmul's OK. Update CLAUDE.md rule #1 with a dated line describing the new rule.
- Before export, run `email-validator` (syntax + MX). A row that fails is skipped with a logged reason.

---

## P5. CSV: Tejmul's exact format

### Columns: exactly these 7, in this order, nothing else
```
Name,Company,Role,Email,Email Status,Subject,Message
```
- UTF-8, comma-separated, RFC-4180 quoting (`csv.QUOTE_MINIMAL`). `Message` contains real newlines (`\n`); keep them inside the quoted field.
- `Name`: the contact's full name as stored (real-name checks already apply).
- `Company`: the clean company display name.
- `Role`: the **cleaned** title of one **open** role at that company (P4 rules), chosen per contact: the best `apply_score` role, preferring one matching the contact's `role_class` (an ML engineer contact → an ML role).
- `Email Status`: `verified` or `found` (lowercase).
- Filename: `data/csv_generated/ZoNuLy-<kind>-<YYYYMMDD>-<rowcount>.csv`, where `<kind>` is `cold` or `applied`. Never write into `data/merge_sent/`.

### Subject: rotate Tejmul's three existing patterns
Pick one per company (rotate across companies, so one company's contacts get varied subjects); weights in config (defaults match his last sheet):
1. `{Role} at {Company}` (≈55%)
2. `Question about the {Role} role` (≈25%)
3. `{FirstName}, quick question` (≈20%)

Subject must not contain leftover junk ("days ago", "…"). Keep it ≤ 70 characters; if `{Role}` is too long, use the shorter form 2 or 3.

### Message: Tejmul's template, kept word for word
Resume and LinkedIn links come from `config.yaml` → `outreach.links` (current values are in his last CSV: the Google Drive resume link and his LinkedIn URL). Keep the angle brackets around links exactly as shown, because his n8n flow expects them.

**`cold` template:**
```
Hi {FirstName},

I'm Tejmul, a final-year undergrad in CS & AI at Newton School of Technology.

I've done 4 internships as a software engineer at YC companies and startups, and most recently I was an AI Lead, working with 10+ YC clients. Over the past 3 years I've also freelanced on 50+ projects and generated $5k MRR, while building communities and contributing to open source.

I recently came across {Company}, really liked what you're building, and saw the opening for {Role}. Could you please refer me for it? Here's my resume <{resume_link}>. No problem at all if you can't.

Thanks for your time,
Tejmul Movin
LinkedIn <{linkedin_link}>
```

**`applied` template** (same text, only the ask paragraph changes):
```
I recently came across {Company}, really liked what you're building, and I've just applied for the {Role} role ({job_url}). Could you please refer me for it? Here's my resume <{resume_link}>. No problem at all if you can't.
```

Store the templates in `config.yaml` (or `outreach/templates/`) so Tejmul can edit the wording without code changes. A test compares a rendered message with a fixture built from his sample row (names replaced) character for character.

### Which rows go in, and in what order
1. **Re-check at export time:** before writing, re-poll the boards of only the companies about to be included (one request each, semaphore per host). Drop companies whose chosen role closed; pick another open role if one exists. Log the time this took.
2. **Eligibility:** the role is open, `posted_at` ≤ 60 days, fresher-eligible, software, India-eligible (`india_explicit` or `worldwide`; `unknown` allowed only if `allow_unknown_eligibility: true`), and pay ≥ floor **or** pay unknown with `company_score` ≥ threshold.
3. **Order:** `applied` rows first (companies Tejmul applied to), then roles posted in the last 7 days, then by `company_score`. Within a company: verified before found, then `referral_rank`.
4. **Caps:** `per_company_cap` (default 3; Tejmul's previous sheets used up to 5, so make it configurable); `rows_per_csv` default 500.
5. **Never repeat:** no person who appeared in any earlier batch (sent or not), unless Tejmul re-releases them. No company in two `cold` batches within 7 days.
6. **Batch tracking:** every export creates a `csv_batch` with its rows in `csv_batch_contact`. Keep `--done CSV<n>`.
7. **Results import:** `scripts/import_send_results.py` accepts Tejmul's n8n export (email + sent/bounced/failed). Sent → `mailed_by_tejmul_at`; bounced → suppress + `email_status`; and the related application → `referral_requested`. The Today page shows the bounce rate of the last batch, split by `verified` vs `found` (amber > 3%, red > 5%).
8. **Validation:** pandera (or a Pydantic row model) checks the exact 7 columns, no empty Email/Role/Message, no duplicate Email, caps respected. A failing CSV is not written.

Commands: `python scripts/run.py csv --kind cold|applied [--limit N] [--dry-run]`. A dry run prints counts per company and the first 3 rendered rows (emails masked).

---

## P6. Today's 10 (apply list) + Applied flow

- Every day at 07:30 IST, pick **10 roles**: open (re-checked that morning), `posted_at` ≤ 7 days (widen to 14 if fewer than 10 qualify), fresher-eligible, software, India-eligible, pay ≥ floor or unknown, **max 1 role per company**, not already applied/skipped. Rank by `apply_score` with the "new today" boost.
- **First check what exists:** `dailypick`, `best-bets`, `mixer` and `shortlist` may already do part of this. Reuse them where possible and explain what you reused.
- Table `application` (`job_id, company_id, status: suggested|applied|skipped|not_eligible|referral_requested|replied|interview|offer|rejected|closed, apply_url, suggested_at, applied_at, notes`) plus `application_event` history.
- **Apply page** (`/apply`) and the Today page: card per role with company, cleaned role, pay (USD floor–upside or "not stated"), eligibility tag with its evidence line, posted date, one-line reason, and an **Apply here** button (the direct ATS URL, link-checked that morning). Buttons: **Applied / Skip / Not eligible**.
- Also write `data/reports/today10_<date>.md` with the same 10 rows and links, so Tejmul can use it even without the dashboard.
- **Applied →** queue the company for people search using **free sources** (GitHub, team pages, site scraper, public mentions, web emails, HN invites; paid sources need checkpoint A). Up to `per_company_cap` people, engineers in the matching role class first, then engineering managers, founders (small companies), recruiters. They go into the next `applied` CSV with the job URL in the message.
- Unapplied roles roll off after 3 days.

---

## P7. Retargeting and scoring

- `config.yaml` `targeting:` block (dated, with a reason): `scope: global_remote`, `pay_floor_usd: 24000`, `pay_target_usd: 50000`, `pay_upside_usd: 100000`, `india_lane: true` (switch), static `fx_usd` table with `fx_updated` (test fails if older than 60 days). The ₹20 LPA rule applies only to the India lane. No sponsorship term anywhere.
- **Remote-India classifier** (`enrich/remote_policy.py`): `india_explicit` 1.0, `worldwide` 0.85 (0.7 with strict US/EU hours), `timezone_band` 0.5, `unknown` 0.3, `region_locked` 0.05. Use schema.org JobPosting JSON-LD first (`extruct`: `applicantLocationRequirements`, `jobLocationType`), then text rules. "US only", "must reside in", "W-2", "EST hours required" → region_locked; "worldwide", "anywhere", "APAC", "India", "contractor via Deel/Remote" → eligible. A board's bare "remote" flag is never enough.
- **Pay** (`enrich/pay.py`): Ashby compensation, Greenhouse pay transparency, Rippling `payRangeDetails`, Himalayas/Jobicy salary fields, then text (`price-parser`), LLM fallback through `instructor`. Store min/max/currency/period/USD/source/confidence; upside flag if `pay_max_usd ≥ 100000` and India-eligible.
- **Conversion signals:** `fresher_roles_open`, `intern_program`, `hiring_velocity`, `raise_recency_days`, tags (contract-to-hire, paid/work trial, intern→FT, performance-based conversion).
- **Score** (`scoring/company_score.py`): `100 × (0.60·P' + 0.25·C' + 0.15·R') × G × F`, missing data pulled toward priors (0.30) by confidence; gates and freshness boost as in the previous brief; store `score_breakdown`. Job-level `apply_score` uses the same parts for one role.

---

## P8. Dashboard (WP2b) and the source report

- Pages: **Today** (red/amber, new-today count, Today's 10, latest CSV link and its bounce rate), **Scrapers** (status, last run, new items, unique companies 7 d, errors, 14-day sparkline), **Funnel** (discovered → live board → open eng role → fresher → India-eligible → pay ok → has contact → in CSV → applied → referral asked), **Opportunities** (pay large, score breakdown, tags), **Apply**. Use the existing `charts.tsx`. Other pages go under "More".
- After 7 days: the source report (P3) and a short "what to turn off" recommendation.

---

## Deliverables back to Tejmul (in this order)
1. **P0 report:** checks run, what was misaligned, what you changed, launchd before/after, first 2 hours of runs.
2. After P1–P2: open vs closed jobs before/after; live boards by ATS; runtime of a full poll.
3. After P4–P5: a dry-run CSV summary plus one real `cold` CSV in the exact format; the data-quality backfill report.
4. After P6: the first Today's 10.
5. After 7 days: the source report and the Agent Reach decision.
6. Open questions only where this brief truly doesn't decide.
