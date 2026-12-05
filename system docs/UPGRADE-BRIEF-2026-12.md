> **Superseded 2026-12-06 by [MASTER-BRIEF-2026-12.md](MASTER-BRIEF-2026-12.md)** (phases P0–P8). Kept for history.

# ZoNuLy Upgrade Brief — December 2026

> Tejmul's brief of 6 Dec 2026 (written against `main` @ `1ef7112`), saved here as he suggested. It
> overrides older plans where they disagree (graph: `decision:d22-upgrade-brief-2026-12`).

## Status

| WP | What | Status |
|---|---|---|
| 0 | Orientation, plan, questions | **done** 2026-12-06 — baseline 902 passed / 4 known failures |
| 2 | Observability — scrape_run, track_run, health rules, API | **built** 2026-12-06 (approved). Dashboard pages = WP2b, next |
| 1 | Retarget: global, pay-first, no sponsorship | waiting for approval |
| 3 | Discovery: funding events + more boards | waiting |
| 4 | Enrichment: India eligibility, pay, conversion | waiting |
| 5 | Scoring: pay-first formula | waiting |
| 6 | Apply-first workflow | waiting |
| 7 | CSV redesign | waiting — **columns: Tejmul will say when he wants a CSV** |
| 2b | Dashboard: Today, Scrapers, Funnel, Opportunities | waiting |
| 8 | Daily orchestrator + portability | waiting |
| 9 | Speed | waiting — Reacher check already switched off in the tick (his answer) |

**His answers (2026-12-06):** India lane — keep it, as a switch. CSV columns — "i will tell when i want csv".
Reacher in the tick — switch it off. Build order — WP2 first, then ask.

**Still open:** Healthchecks account (email or Telegram alerts?); the contact email for the SEC
User-Agent (WP3); a "go" before the first live run of each free public API.

**Conflicts found in step zero** (each handled in its WP): `targeting:` already exists in config (new keys
go inside it); the ₹20 LPA floor leaks into non-India grading (`targeting.grade`, confidence `below_pay_bar`,
mixer); pay is stored only in ₹ LPA with 7 FX tables (84 vs 88); confidence.py's work-authorisation cap is
"region-locked", not sponsorship — it moves into WP4's remote policy; Workable/SmartRecruiters/Recruitee
readers exist in `careers_ats.py` but are not registered sources; Ashby comp and HN "who is hiring" exist;
a Scraping-health page exists (`/health`) — rebuilt, not duplicated; no chart library — the dashboard's
own `components/charts.tsx` is used; `job.status='applied'` exists; `system docs/Motive /MOTIV.md` is missing.

## What WP2 built (2026-12-06)

- `scrape_run` table (`db.ScrapeRun`): source, kind (scrape | enrich | score | export | discover | tick | audit),
  started/finished, duration, status (running | ok | partial | failed | skipped), fetched, new/updated items,
  admitted and first-found companies, errors + sample, tick_id, detail JSON.
- `jobhunter/runs.py` — `track_run()` (re-exported from `scrapers/base.py`); `[run N source]` on log lines.
- `company` / `job`: `first_seen_at`, `first_seen_source`, `first_seen_run_id`, `first_seen_backfilled`
  (stamped by a before_flush hook; existing rows backfilled and marked — `scripts/backfill_first_seen.py`).
- `pipeline.persist()` writes one row per board; `tick._step` / `tick.run` record every step and each tick;
  the CSV export and the hourly audit record themselves.
- `jobhunter/health.py` + config `health:` — the rules; the watchdog's stale alerts and the audit read them.
- `metrics.py`: `run_stats`, `unique_companies_by_source`, `new_items_by_day`, `new_companies_since`,
  `new_high_pay_companies`, `last_export`, `funnel`.
- API: `/api/runs`, `/api/sources/health`, `/api/funnel`, `/api/today`. CLI: `python scripts/run.py health`.
- `jobhunter/heartbeat.py` (Healthchecks, off until a URL is set), `scripts/datasette.sh` (127.0.0.1 only).
- Not adopted: structlog (the standard library does the run tag), Recharts (charts.tsx exists).

---

# The brief, as written

## 0. Who you are working for and why this matters now

You are working on ZoNuLy (Python package `jobhunter`) for Tejmul, a fresher software engineer in India.
He is looking for a **remote, full-time (or intern→full-time) software role at a well-paying company
anywhere in the world**.

Timing: hiring slows over Christmas and restarts in **January**. Everything in this brief should be built
and working by about **5 January 2027**, so that from the first week of January ZoNuLy produces a fresh
company list, an apply list and a referral CSV **every day**.

### What Tejmul decided (these override older plans and docs)

1. **Scope is global.** Any country is fine, because he works remotely. Drop the SF/Seattle/NYC idea. The
   hard filter is *"can this company hire someone living in India?"*, not *"where is the company?"*
2. **Pay first.** Target ≥ **$50K/yr** (USD-equivalent). Hard floor about **$24K/yr** ($2K/month).
   Companies whose posted range reaches **$100K+** for an India-eligible role are "upside bets" and must be
   highlighted.
3. **No visa or sponsorship work.** Do NOT build H-1B, LCA, L-1 or any immigration feature. Remove
   sponsorship from scoring.
4. **ZoNuLy does NOT send email.** Tejmul sends from his own n8n setup and tracks replies himself.
   ZoNuLy's job ends at a **clean, never-duplicated CSV**. Do not build Gmail sending, reply polling,
   warm-up or inbox features. Leave existing sending code untouched and paused.
5. **Apply first, then ask for referrals.** ZoNuLy must suggest roles to apply to (with direct links).
   When Tejmul marks a role "applied", ZoNuLy finds referrers at that company and puts them into a
   referral CSV that says *"I applied to <role>, could you refer me?"*
6. **Monitoring must be simple.** A few pages. ZoNuLy itself decides what is healthy or broken, using
   rules, and shows that clearly with easy graphs.
7. **Hosting is OUT of scope.** A separate task will move ZoNuLy to the cloud. Make the code
   **portable**, with no Mac-only assumptions in new code. Do not set up servers.
8. **Agent Reach:** do not remove it. Measure it (WP3) and report.

## 1. Non-negotiable rules (from CLAUDE.md, still in force)

- **Numbered approval before building** (FINAL-PLAN-V3 §14). First output is a plan; wait for approval of
  each work package.
- **Back up `jobhunter.db`** (timestamped copy) before any schema change or bulk write. Show before/after counts.
- **Never delete rows.** Mark, quarantine, or set `status` + reason.
- **Never guess an email address.** Proof rules, DB hooks and SQLite triggers stay exactly as they are.
  Pattern filling stays OFF.
- **Ask before running scrapers or paid calls** (OpenRouter, Exa, Apify, Hunter, scrape.do). Free public
  APIs (EDGAR, RSS, ATS boards, HN Algolia) still need one "go" from Tejmul before the first live run.
- **No logged-in personal accounts for scraping.** Public and guest pages only.
- **No Ollama or local models.** OpenRouter `:free` aliases only, through `openrouter.py`.
- **Every fix needs a test.** Temp-SQLite pattern; never the live DB in tests. Baseline ~900 passing with
  4 known failures. Don't add new failures.
- **Every count comes from `metrics.py`.** Pages and API never re-count.
- **Record work in the knowledge graph** (`kg note`, update `knowledge/context.yaml`, `kg build`).
- **Commits:** no Co-Authored-By or "Generated with" trailers. Never commit `.env`, `jobhunter.db` or `data/`.
- Sending stays paused (`outreach:paused`, `api.scheduler: false`, launchd jobs unloaded). Don't change that.

**Verify, don't trust:** endpoint URLs, RSS feeds and API parameters came from research and may have
changed. Before writing each scraper, fetch one real response and check the shape.

**New dependencies:** any tool from §3.10 is adopted only under its adoption rules: pinned in `uv.lock`,
behind a thin wrapper, licence and RAM checked, kept only if it measurably helps.

## 2. Step zero: orientation (no code)

Read CLAUDE.md, BRIEF.md, FINAL-PLAN-V3, REVIEW-FIXES-2026-12-05, REMOTE-TODO, CODEMAP, config.yaml; run
the tests; measure `tick.free` speed from logs; reply with a numbered plan, questions (at minimum the demo
CSV columns) and effort per WP; stop and wait for approval.

## 3. Work packages

Order matters: **WP2 (observability) comes early**, because everything else is measured through it.

### WP1: Retarget — global, pay-first, no sponsorship

- `config.yaml` dated `targeting:` additions: `scope: global_remote`; `pay_floor_usd: 24000`,
  `pay_target_usd: 50000`, `pay_upside_usd: 100000`; `india_lane: true|false` (answer: keep, as a switch);
  `fx_usd:` static table (EUR, GBP, CAD, AUD, SGD, INR, CHF…) with `fx_updated` — a test fails when it is
  more than 60 days old. No paid FX API.
- Remove any US-city or region preference from ranking (`targeting.py`, `focus.py`, `remote.py`,
  `mixer.py`, `shortlist.py`).
- Nothing in scoring or filtering reads sponsorship or visa fields (columns kept, not used).
- `india.py`: the ₹20 LPA rule applies **only** to the India lane; remote roles use the USD rules.
- Done when tests cover the config load, the FX staleness check, and that remote roles are never filtered
  by the ₹ floor.

### WP2: Observability — the `scrape_run` table + self-deciding health

- Table `scrape_run` (id, source, kind, started_at, finished_at, duration_s, status, fetched, new_items,
  updated_items, admitted_companies, unique_admitted_companies, errors, error_sample, tick_id).
  `unique_admitted_companies` = companies admitted in this run that no other source had found before.
- `first_seen_source` / `first_seen_at` on `company` and `job`, backfilled and marked.
- One context manager in `scrapers/base.py`; every scraper, enrichment step, scorer and CSV export uses it;
  `pipeline.persist()` reports new/updated counts into the run.
- Health rules (`health.py`, thresholds in config): red if the last 2 runs failed or no run within 2× its
  schedule; amber if new items today < 40% of the 7-day average (average ≥ 5) or error rate > 20%; green
  otherwise. Pipeline: no new admitted companies in 24 h → red; CSV not generated today → amber; apply list
  empty → amber. Fold `watchdog.py` and `audit.py` into these rules; keep the hourly audit report, reading
  `scrape_run`.
- API: `/api/runs?source&since`, `/api/sources/health`, `/api/funnel`, `/api/today` — counts from `metrics.py`.
- Dashboard: five primary pages (others under "More", none deleted): **Today** (red/amber first, new
  high-pay companies, apply list size, today's CSV + download, one line per broken thing saying what to
  do); **Scrapers** (status dot, last run, new today, unique companies 7 d, errors, avg duration, 14-day
  sparkline; click → last 20 runs and error samples); **Funnel** (discovered → filled → scored → fresher
  role open → India-eligible → pay ≥ floor → proved contact → in CSV → applied → referral asked, with
  drop-off %); **Opportunities** (pay shown large, score breakdown bar, tags, open fresher roles);
  **Apply** (WP6). Simple bar and line charts, labelled axes, ≤ 3 colours, a one-line plain-English
  caption on every chart.
- Tools: structlog, Healthchecks (dead-man's switch per scheduled job), Datasette (127.0.0.1 only),
  shadcn/ui charts — under the adoption rules.

### WP3: Discovery — global funding events + more job boards

- Table `funding_event` (id, company_id nullable until matched, company_name_raw, source, url, round_label,
  amount_usd, valuation_usd, arr_usd, country, announced_at, raw_evidence); joined by normalized name and
  domain; unmatched events go through `admission.admit()`.
- **SEC Form D** (`scrapers/sec_form_d.py`): EDGAR full-text search with `forms=D` and a date range, no
  state filter, technology industry group; parse `primary_doc.xml` (issuer, address, industryGroupType,
  totalOfferingAmount, totalAmountSold, dateOfFirstSale). Mandatory `User-Agent: ZoNuLy Tejmul <email>`,
  ≤ 5 req/s, once a day. No round label from Form D.
- **Funding news RSS** (`scrapers/funding_news.py`, extends `funding_rss.py`): Crunchbase News,
  TechCrunch, EU-Startups, Tech.eu, GeekWire; Inc42 / Entrackr only with the India lane on. Conditional
  GET. `guardrails.parse_funding_text()` first; `cheap` model only when regex fails.
- **ATS adapters** (`scrapers/ats_extra.py`, registered): Workable
  (`apply.workable.com/api/v1/widget/accounts/<slug>?details=true`), SmartRecruiters
  (`api.smartrecruiters.com/v1/companies/<slug>/postings?limit=100&offset=N`), Recruitee
  (`<slug>.recruitee.com/api/offers/`). Busiest-board rule when a slug resolves on several ATSs.
- **Ashby** `includeCompensation=true`, structured comp stored.
- **HN "Who is hiring"**: Algolia `search_by_date?tags=story,author_whoishiring`, whole thread in one
  request; posts inviting email tagged `channel=hn_invite` (rank high in the CSV).
- Optional, low weight: Remotive / Jobicy / Working Nomads, only if WP2 numbers show unique value.
- **Agent Reach:** keep. After 7 days of `scrape_run`, a table per source (unique admitted companies,
  share, avg duration, failure rate); keep a source if > 5% of unique admitted companies or it finds
  top-100 Opportunities companies. Disabling is a config switch, never a code delete.
- Tools: edgartools, SimplifyJobs GitHub lists (`scrapers/github_lists.py`, discovery hints only),
  remoteintech/remote-jobs (seed, candidates only), SearXNG (separate process, for simple lookups instead
  of paid Exa), JobSpy (Indeed / Google / Naukri modes only, never LinkedIn).
- Done when each new source has a fixture test (saved real response), writes `scrape_run`, and its
  companies pass `admission.admit()`.

### WP4: Enrichment — India eligibility, pay, conversion signals

1. `enrich/remote_policy.py` (from `normalize.py`; keeps `remote_from_india` filled): `job.remote_india_policy`
   + evidence — `india_explicit` 1.0 · `worldwide` 0.85 (0.7 with a strict US/EU hours overlap) ·
   `timezone_band` 0.5 · `region_locked` 0.05 · `unknown` 0.3. An explicit lock phrase beats a generic
   "Remote"; a board's remote flag alone never counts. Company policy = best across open fresher roles.
2. `enrich/pay.py` (multi-currency, extends `levels.py`): ranges from Ashby comp, Greenhouse/Lever/Workable
   text, HN; "$X–$Y", "€X–Y", "₹X LPA", "k", hourly ×2,080, monthly ×12. Store pay_min, pay_max,
   pay_currency, pay_period, pay_min_usd, pay_max_usd, pay_source (posted | inferred), pay_confidence on
   job, rolled up to company. **Upside** = pay_max_usd ≥ 100000 and India-eligible (≥ worldwide). Regex
   first, `cheap` LLM only when regex fails, `evidence_quote` on every value.
3. `enrich/conversion.py`: fresher_roles_open (`fresher.eligible()`), intern_program (12 months),
   hiring_velocity (new eng jobs 30 d ÷ max(team_size, 10)), raise_recency_days, tags contract_to_hire,
   paid_trial / work_trial, intern_to_ft, performance_review.
4. Job liveness: recheck open jobs on suggested companies daily via their ATS API; disappeared →
   `status='closed'` with a reason, never deleted; the apply list never shows a closed job.
- Tools: extruct (JobPosting JSON-LD first), price-parser, pycountry / Babel, dateparser, instructor
  (through `openrouter.py` and the ledger).
- Done when classifier and pay parser have table-driven tests (≥ 30 real snippets each, incl. "Remote (US)",
  "€60k", "₹25–35 LPA", "$45/hr").

### WP5: Scoring — pay-first formula

`scoring/company_score.py`; `targeting.grade_company` keeps its tier labels but takes numbers from here.

- **P** pay: best India-eligible posted midpoint → else any posted midpoint × 0.6 (configurable) → else
  `levels.py`. `P = clamp((pay_usd − 24000) / (100000 − 24000), 0, 1)`, +0.1 (cap 1) if Upside.
  k_P: posted-India 1.0, posted-other 0.7, inferred 0.3.
- **C** conversion = 0.35·min(fresher_roles_open/3,1) + 0.25·intern_program + 0.20·min(hiring_velocity/0.15,1)
  + 0.10·exp(−raise_recency_days/173) + 0.10·(any conversion tag); k_C = share of inputs observed.
- **R** remote-India = WP4 policy value; k_R 1.0 with text evidence, else 0.4.
- Missing data: `s' = k·s + (1−k)·prior`, priors 0.30.
- `company_score = 100 × (0.60·P' + 0.25·C' + 0.15·R') × G × F`; G = 0 if not software or no eligible
  fresher engineering role, 0.3 if region_locked on every open role; F = 1 + 0.15·exp(−raise_recency_days/60),
  cap 1.15. Weights, priors, factors in config (dated). Store company_score, score_breakdown (JSON),
  score_version; `network.rank_score` uses it; job-level `apply_score` for WP6. **No sponsorship term.**
- Done when golden tests show e.g. a posted-India $60K role outranks a "Remote (US)" $150K role, and an
  unknown-data company ranks below one with evidence.

### WP6: Apply-first workflow

- Tables `application` (id, job_id, company_id, status suggested | applied | skipped | not_eligible |
  referral_requested | replied | interview | offer | rejected | closed, apply_url, suggested_at, applied_at,
  status_changed_at, notes, source) and `application_event` (history, never overwritten).
- Daily apply list (`apply.py`): open, `fresher.eligible()`, policy ∈ {india_explicit, worldwide}
  (`unknown` allowed, tagged "Eligibility unclear"), not closed, first seen ≤ 30 days, pay ≥ floor or
  unknown; ranked by `apply_score`, ≤ 2 roles per company per day, 25/day default; `apply_url` link-checked
  (200 and still in the ATS API).
- Apply page: cards (company, role, pay floor–upside USD, eligibility tag + evidence, one-sentence why,
  **Open & apply**), buttons **Applied / Skip / Not eligible** (+ reason), bulk select, filters (upside,
  contract-to-hire, fresh raise < 90 days).
- On "Applied": status + applied_at; queue a **free** referrer lookup (github_miner, team_people,
  site_scraper, public_mentions, web_emails, HN invites); paid lookups (Apify, Hunter) queued for approval,
  never automatic ("N companies waiting for paid referrer lookup. Approve?" on Today); ≤ 3 referrers per
  company — same role class engineers, then EMs, then founders (small companies), then recruiters, with
  `referral_rank`, `affiliation` and proof rules unchanged; they go into the referral-after-apply CSV.
- Done when an end-to-end test seeds a job, marks it applied, simulates a found proved contact, and the
  next CSV has that row with the applied-role fields.

### WP7: CSV export redesign

- **Ask Tejmul for his demo CSV and match it exactly** (answer: he will say when he wants a CSV). Proposed
  default, configurable: `name, email, company, role_title, company_description, applied_role, job_url,
  applied_on, subject, message, resume_drive_link, portfolio_link, csv_kind, batch_id`.
- Kinds: `referral_after_apply` (mentions the exact role and link) and `cold_referral`.
- Rules (extend `export_referrals_csv.py` + `handoff.py`, keep `csv_batch` / `csv_batch_contact`): proved
  addresses only; never a person in any earlier batch unless re-released; ≤ 3 per company per batch; no
  company in two batches within 7 days unless a new application; pay ≥ floor, or unknown with
  company_score ≥ threshold (India lane keeps its ₹ rule); exclude do_not_contact, quarantined, removed,
  suppressed; company_description evidence-backed, skip if missing; subject / message from
  `outreach/drafter.py` in his style — after-apply: *"I've applied to <role> (<link>). Would you be open to
  referring me?"*; resume and portfolio links from profile/config.
- Output `data/csv_generated/CSV<n>_<kind>_<date>.csv`, never `data/merge_sent/`. Keep `--done CSV<n>`;
  add `scripts/import_send_results.py` (n8n results: sent → mailed_by_tejmul_at; bounced → suppress +
  email_status; application → referral_requested). Today shows the last batch's bounce rate (amber > 3%,
  red > 5%).
- Tools: email-validator (extra filter, never replaces proof), pandera or a Pydantic row model (a CSV
  that fails validation is not written).

### WP8: Daily orchestrator + portability

- `python scripts/run.py daily`: discover → fill/enrich → classify → score → liveness → apply list →
  referrer lookups (free only) → CSV(s) → health summary; each step a `scrape_run`; a failing step is
  recorded and skipped.
- `data/reports/daily_<date>.md` (new companies, top 10, apply-list size, CSV path, red/amber), shown on Today.
- Portability: no macOS / launchd / `~/Desktop` assumptions in new code; paths from env/config
  (`ZONULY_DB_PATH`, new `ZONULY_DATA_DIR`); scheduling behind one entry point. No cloud resources; launchd
  state unchanged.

### WP9: Speed

Measure with `scrape_run`, fix the top 3 bottlenecks, report before/after: conditional requests and
content-hash skips; per-host concurrency; SQLite indexes (`job(company_id, status)`, `job(first_seen_at)`,
`contact(company_id)`, `company(company_score)`, `application(status)`, `scrape_run(source, started_at)`)
checked with EXPLAIN QUERY PLAN; batched writes in `persist()`, no N+1 in `/api/companies` / `/api/leads`,
`snapshot_cache` for the five pages; no model call before the `fit.py` gate; `research_cache` TTLs hit; the
2 `test_scrape_speed` failures fixed or documented. Tools: trafilatura (before Jina), selectolax (hot
paths only), DuckDB (read-only analytics if SQLite is slow).

### 3.10 Open-source toolkit — adoption rules

1. Measure first; remove via config if it doesn't help. 2. One tool per job. 3. Thin wrapper behind one
ZoNuLy function. 4. Pinned with `uv add`, recorded in `uv.lock`, one line in the kg note. 5. Licence:
MIT / BSD / Apache for imports; GPL / AGPL services only as separate processes over HTTP. 6. Fits 8 GB:
services ~300–500 MB. 7. Rules stay above tools — no bypass of email proof, no-delete, ToS or
ask-before-paid-calls.

Considered, not now: Prometheus + Grafana, Dagster / Prefect, Firecrawl self-hosted, Great Expectations,
Metabase, Litestream (note it for the hosting task). Splink only if rapidfuzz is not enough.

## 4. Out of scope

Email sending, Gmail/IMAP reply tracking, warm-up, inbox rotation, n8n changes; H-1B / LCA / L-1 / any
visa feature; cloud hosting, servers, deploy changes; logged-in scraping of LinkedIn, X or Reddit, JobSpy's
LinkedIn mode; removing any scraper's code (config switch only); weakening email-proof rules, the review
gate or the no-delete rule.

## 5. Timeline (ready by ~5 Jan 2027)

Day 1 step zero → 2–3 WP2 → 3 WP1 → 4–6 WP3 → 6–8 WP4 → 8–9 WP5 → 9–11 WP6 → 11–12 WP7 → 12–13 WP2
pages → 13 WP8 → 14 WP9 + Agent Reach report + kg notes. After each WP: tests, before/after counts, kg
note, approval before the next.

## 6. What to send back at the end

One-page summary (changes, new tables and columns, new commands); the source report (unique companies per
source over 7 days, keep/disable incl. Agent Reach); speed before/after; a sample day (Today page, top 10
Opportunities, apply list, CSV path); open questions and decisions still his.
