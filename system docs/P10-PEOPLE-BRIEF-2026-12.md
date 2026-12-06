# ZoNuLy P10 (FINAL): People at scale, Agent Reach done right, LinkedIn and X helpers

> For the coding agent. Saved 2026-12-07 as `system docs/P10-PEOPLE-BRIEF-2026-12.md`. **This replaces the earlier
> P10 draft.** Master-brief rules and checkpoints (A–D) still apply.
> This brief is Tejmul's approval for P10.1–P10.12. Stop only at checkpoints A–D, or where §13 marks a decision.

---

## 0. Answers to your two questions, and the main point

**Q1: Is there a free search source that reliably returns `site:linkedin.com/in` results for automated use?**
**No.** As of Dec 2026:
- Bing's API is retired.
- Google's Custom Search API is closed to new users and shuts down on 1 Jan 2027.
- Brave and Mojeek need a card.
- Marginalia doesn't cover LinkedIn.
- Serper resells Google results pages.
- SearXNG hits the same upstream blocks.
- LinkedIn blocks Common Crawl.

The 403/429 errors since 4 Dec are the engines enforcing their terms. The only free API with a people index built
partly from LinkedIn is **Exa** (free key: $10/month credit, no card). Use it as a hint source only.

**Q2: Is there a free source of employee names without search?**
**Yes:** GitHub's official API, company team/about/blog pages, recruiter names on ATS postings, YC founders, Hugging
Face org members, Bluesky bios, OpenAlex, SEC Form D, and HN. Agent Reach helps read these pages (§P10.7).

**Main point:** the last CSV had 15 rows while **3,794 found addresses passed every filter**. Rows are blocked by
the **role gate**, not by missing names. **KPI for this brief: new sendable CSV rows per day.**

**About "thousands of emails from Agent Reach":** Agent Reach 1.6 has **no** LinkedIn people search and **no**
email-extraction feature. That volume almost certainly came from **GitHub commit author emails** or logged-in
X/LinkedIn sessions. GitHub's Acceptable Use Policy forbids using GitHub-derived information for unsolicited email,
and logged-in automation risks Tejmul's accounts. So we use Agent Reach's **safe** channels at full strength, and
treat commit emails as identity keys only (§P10.6).

---

## P10.1 Branch decisions
- **Merge** "a failed search no longer counts as found nobody", with its test.
- **Do not merge** the Yahoo backoff; close that part of the branch.
- Branch → CI green → merge (no trailers).

## P10.2 Stop search-engine people discovery
- Switch **off** (config, default off; `doctor` warns if turned on): Yahoo, DuckDuckGo via Jina, Startpage via
  Jina, Bing, Mojeek, Brave, Exa via the keyless free MCP, and Agent Reach web search **used for
  `site:linkedin.com/in` people queries**.
- Keep the code; the Scrapers page shows these as "disabled by policy".
- Companies waiting on them move to the P10.4 queue.

## P10.3 Widen the role gate (do first; biggest gain)
In `fresher.py` (still the single definition), add an `early_career` level that counts as eligible:
- **Titles:** SDE-1 / SDE I, Software Engineer I, Junior, Associate (software/engineer), New Grad, Graduate
  Engineer, Early Career, Entry Level, Apprentice (software).
- **Plain titles:** "Software / Backend / Full-stack / AI / ML Engineer" with no seniority word, when the
  description doesn't ask for 3+ years.
- **Descriptions** saying 0–1, 0–2, 1–2, "up to 2 years", or "recent graduate".

**Keep excluding:** Senior, Sr, SSE, Staff, Principal, Lead, Manager, Architect, Head, Director, VP;
"3+ / 4+ / 5+ years"; hardware and non-software.

Store `job.eligibility_level = fresher | early_career | not_eligible`. Today's 10 and the CSV accept both eligible
levels; `fresher` ranks first at equal score.

**Tests:** 40+ real titles and snippets, including:
- "Software Engineer II" with no years → not eligible
- "Software Engineer" + "3+ years" → not eligible
- "Associate Software Engineer" → eligible
- "Lead Engineer" → not eligible

**Then:** re-run the CSV dry-run and report rows before vs after, plus the top 10 companies by rows.

## P10.4 People engine at scale (no search engines)

### Order
1. Companies with a live eligible role first (newest postings first), then by `company_score`.
2. Then all other live-board companies.
3. Per company, run sources in rank order and **stop at coverage ≥ 0.8** (§P10.5).

### Sources

| Rank | Module | Source | Polite limit | Gives |
|---|---|---|---|---|
| 1 | `contacts/ats_people.py` | Recruiter / hiring-manager names (and printed emails) on Ashby, Greenhouse, Lever postings | piggy-backs on board polls | most relevant person for a live role |
| 2 | `contacts/github_people.py` | `GET /orgs/{org}/public_members`; `/repos/{o}/{r}/contributors` + commits ≤ 90 days on top repos; `GET /search/users?q=company:"<name>"` and `"<name>" in:bio` | core ≤ 1 req/s (5,000/h with a token); search ≤ 20/min (limit 30); honour `X-RateLimit-*` | login, name, company, blog URL, profile email |
| 3 | `contacts/team_pages.py` (reads via Agent Reach / Jina, §P10.7) | `/team`, `/about`, `/people`, `/company`, `/careers`, blog author pages, changelog authors, schema.org `Person` | robots.txt cached 24 h; 1 req / 5 s per host; many hosts in parallel | names, titles, published contact emails |
| 4 | `contacts/personal_sites.py` | personal sites/blogs linked from GitHub profiles, company blog bylines, talk pages | same as team pages | self-published emails (best quality) |
| 5 | `contacts/yc_founders.py` | yc-oss JSON founders + YC company pages | static files | founders |
| 6 | `contacts/hf_members.py` | `huggingface.co/api/organizations/<org>/members` | ≤ 2 req/s | AI company members |
| 7 | `contacts/bsky_people.py` | `app.bsky.actor.searchActors`, `getProfiles` | ≤ 1 req/s, 429 backoff; app password only if §13 approves | bios like "Engineer @Company" |
| 8 | `contacts/openalex_people.py` | OpenAlex authors by institution (AI research companies) | free key; ≤ 5 req/s; < 8,000 calls/day | authors and affiliations |
| 9 | `contacts/formd_people.py` | SEC Form D related persons (already fetched) | SEC rules | US founders and executives |
| 10 | `contacts/hn_people.py` | HN hiring posters | Algolia | founders who invited contact |
| 11 | existing `github_miner`, `site_scraper`, `web_emails`, `public_mentions` | already running | unchanged | record evidence as below |

A person is added only when at least one source ties them to the company. Normalise names; merge the same human by
identity keys (GitHub login, Bluesky DID, HF user, personal site, published email); keep the existing real-name and
quarantine checks.

## P10.5 Evidence, "still works there", coverage

Reuse the `contact` table. Add:

```sql
CREATE TABLE IF NOT EXISTS contact_evidence (
  id INTEGER PRIMARY KEY,
  contact_id INTEGER NOT NULL REFERENCES contact(id),
  source_type TEXT NOT NULL,   -- ats|github_org|github_commit|github_search|team_page|personal_site|blog_byline|yc|hf|bsky|openalex|formd|hn|exa_hint|manual_linkedin|manual_x
  source_url TEXT,
  evidence_text TEXT,
  observed_at TEXT NOT NULL,
  activity_at TEXT,
  weight REAL NOT NULL,
  expires_at TEXT,
  tos_basis TEXT NOT NULL      -- official_api|first_party_page|public_record|manual
);
CREATE TABLE IF NOT EXISTS contact_identity (
  contact_id INTEGER NOT NULL REFERENCES contact(id),
  key_type TEXT NOT NULL,      -- github_login|bsky_did|hf_user|site_url|email
  key_value TEXT NOT NULL,
  UNIQUE(key_type, key_value)
);
```

New columns: `contact.employment_confidence`; `company.people_coverage`, `company.people_coverage_at`.

**Weights** (config):

| Signal | Weight | Expires |
|---|---|---|
| Named on a live ATS posting | 0.9 | while live |
| Company team page | 0.9 | 30 d |
| Public GitHub org member | 0.8 | 30 d |
| Commit/PR in a company repo | 0.8 | fades to 0 at 365 d |
| Company blog/changelog byline | 0.7 | 365 d |
| Form D related person | 0.7 | per filing |
| Bio "@Company" | 0.6 | 90 d |
| Exa hint only | 0.3 | 60 d |
| Manual LinkedIn (Tejmul) | 0.95 | 60 d |

- `employment_confidence` = 1 − Π(1 − wᵢ) over unexpired signals. Outreach-ready at ≥ 0.8, plus the existing
  affiliation check.
- `people_coverage` = min(1, 0.35·E + 0.25·M + 0.25·R + 0.15·F), where:
  - E = min(engineers ≥ 0.8, 3)/3
  - M = eng manager or CTO known
  - R = recruiter known
  - F = founder known

  Stop at ≥ 0.8; re-queue when evidence expires.
- Backfill evidence for existing contacts, marked as backfilled.

## P10.6 Email rules
- **Outreach addresses:** only addresses the person **published as a contact channel**:
  - GitHub *profile* email
  - personal-site `mailto:` / contact page
  - company team page
  - HN post
  - ATS posting
- **Commit-log emails:** stored only as `contact_identity` keys and **never exported** (GitHub AUP). Add
  `email_source` values `github_profile` vs `github_commit` so the exporter can tell them apart.
- **Evidence:** every exported address keeps `source_url` + a short verbatim snippet proving it was published.
- **Unchanged CSV rules:** the found/verified column, the filters, never guessed, one message + at most one
  follow-up, and `do_not_contact` enforced.

## P10.7 Agent Reach: use it to its full safe potential

### Install and channels
- **Check version:** run `agent-reach --version`. If below **v1.6.1**, upgrade:
  `uv tool install --force https://github.com/Panniantong/Agent-Reach/releases/latest/download/agent-reach.zip`
  **Never** `pip install agent-reach`: that PyPI name is an unrelated project.
- **Set channels:**
  - `agent-reach remove bilibili`
  - `agent-reach remove v2ex`
  - keep `web`, `github`, `youtube` (low priority)
  - `agent-reach add linkedin` for **public job pages only**
- **Remove** `reddit`, `twitter`, `facebook` and `instagram` if present. They run through a logged-in browser.
  (Reddit also blocks unauthenticated access since May 2026.)
- **Never run** `agent-reach login <anything>`.
- **Record the real action names:** run `agent-reach channels` and `agent-reach doctor` once, and save both outputs
  to `system docs/agent-reach-channels.txt`. Build only against the action names that output shows.

### Hard safety rules (enforced in the wrapper, with tests)
- **Reject logged-in results:** reject any result whose envelope `backend` is the browser / OpenCLI path, and log
  it as `policy_reject`.
- **NEED_LOGIN is a hard stop:** that channel is disabled until Tejmul re-enables it.
- **Keep Chrome logged out of LinkedIn:** Agent Reach's dedicated browser can copy logins from your Chrome profile.
  Ensure the LinkedIn route can never fall back to a session; if that can't be guaranteed in config, keep LinkedIn
  logged out in the Chrome profile Agent Reach uses.
- **One call at a time:** never run browser-backed channels in parallel (8 GB RAM).

### Fix the 30-minute Exa waits
The waits come from the keyless Exa MCP tier.
1. Tejmul creates a **free Exa API key** (no card) and puts it in `.env` as `EXA_API_KEY` (§13).
2. **Search: call Exa's REST API directly from ZoNuLy** (`POST https://api.exa.ai/search`, header `x-api-key`,
   `type: "lite"`, `numResults: 10`). Agent Reach 1.6.1 may not forward the key yet (open PR #1004), so test it.
   If `agent-reach` with `EXA_API_KEY` set stops hitting `RATE_LIMITED` after ~150 calls, you may use it;
   otherwise keep the direct call.
3. **Budget:** ≤ 80 searches/day, with a monthly cap in config to stay inside the free $10 credit. Count spend in
   the ledger.
4. **Jina:** Tejmul creates a free **Jina key** (`JINA_API_KEY`) to raise page reading from 20 to about
   500 req/min.

### What Agent Reach does for ZoNuLy

| Use | How | Rate |
|---|---|---|
| **Company discovery** | Exa search (direct API) for "companies hiring new grad / junior software engineer remote", "careers greenhouse junior backend", etc. → new domains and ATS slugs → `careers_ats/discover` | ≤ 40 of the 80 daily searches |
| **Team-page discovery** | Exa search "<company> team", "<company> engineering blog", "<company> about us" → team/blog URLs | ≤ 40/day, priority companies only |
| **Page reading** | Agent Reach `read <url>` (Jina Reader) for team pages, blog author pages, personal sites, HN threads | 1 req / 5 s per host; ≤ 500/min overall with key |
| **GitHub** | Agent Reach github channel or direct API for org and repo search (P10.4 rank 2) | GitHub limits |
| **LinkedIn public jobs** | `agent-reach linkedin jobs <query>` + `read <job URL>` | **20–40 requests/day**, stop on the first 429 or challenge |
| **People hints (optional)** | Exa `category: "people"`, query `"<role> at <company>"`, max 1 per priority company | inside the same budget; weight 0.3 only |

### Wrapper and measurement
- **`research/agent_reach.py`:** run `subprocess.run(["agent-reach", ...], capture_output=True, timeout=120)` and
  parse the JSON envelope (`ok`, `channel`, `action`, `backend`, `items`, `error`).
- **Error codes:**
  - `RATE_LIMITED` → reschedule using the hint (default 30 min)
  - `NEED_LOGIN` → disable the channel and alert
  - `UPSTREAM_BROKEN` → mark it; weekly `agent-reach update`
  - `TIMEOUT` → retry once
  - `BUSY` → requeue
- **Cache:** reuse `research_cache` (TTL: search 3 d, pages 7 d, LinkedIn jobs 12 h).
- **Measure:** every call writes `scrape_run` with source `agent_reach.<channel>.<action>` and counts of new
  companies, new matching jobs, new people, new published emails, and errors by code.
- **Health:** the weekly `agent-reach doctor` output feeds `health.py`.

**Expected safe yield (estimates; measure in week 1):**
- 10–30 new company domains/slugs a day from Exa;
- 10–40 named employees a day from team pages;
- **2–10 self-published emails a day** from team pages and personal sites;
- 10–40 LinkedIn public postings a day (overlapping the ATS boards).

## P10.8 Manual LinkedIn helper (human only)
- **Daily task file at 08:30 IST:** write `data/reports/linkedin_tasks_<date>.md` and show it on Today. It lists
  5–10 companies from Today's 10 plus top companies with low `people_coverage`.
- **Links per company:**
  - Newton School of Technology and Rishihood University alumni at that company (school slugs set once in config);
  - the company People tab filtered to engineering;
  - the job posting (for "Meet the hiring team" and the referral prompt).
- **Paste form:** a localhost form at `/linkedin-paste`. Each entry becomes a contact with `manual_linkedin`
  evidence (0.95), and multi-line paste is supported.
- **Hard rules:** no LinkedIn cookies, no automation, no bookmarklet or extension that reads the page (User
  Agreement §8.2).
- **Volume guide:** about 8–10 LinkedIn searches a day.
- **No email found:** LinkedIn names are matched to published emails from other sources. If none is found, the
  person goes on a "connect on LinkedIn" list, not the CSV.

## P10.9 X: keep it, the right way
1. **Official X API adapter:** enable it with `daily_post_cap: 300` and `monthly_usd_cap: 50`, using
   `X_API_BEARER` (Tejmul provides it; new accounts get one-time credits). Track spend. After 2 weeks, report the
   cost per verified eligible role and recommend keep or off.
2. **Manual X helper:** each morning write `data/reports/x_tasks_<date>.md` with 5–10 X search links (hiring +
   founding/AI/backend/full-stack + remote, last 24 h). Add a localhost paste form; pasted items become
   `social_signal` rows (`platform='x_manual'`).
3. **Cookie-based login search (including Agent Reach's twitter channel):** see §13.1. It never exceeds
   10 searches/day, and switches off automatically once the official API is running.

Everything from X follows P9: a post is a lead; only the company's own board confirms a role.

## P10.10 Finish P9.5 (social → boards → Today's 10)
- Posts with ATS links → hot board.
- Resolved domains → `careers_ats/discover`.
- Funding posts → warm tier.
- "DM me" posts → Warm leads list.

Verified roles show "seen on X / HN / Bluesky / Mastodon". LLM budget: rules-only fallback until §13.2; spend LLM
calls only on posts **without** an ATS link.

## P10.11 Schedule (same alignment rules: budget ≤ 0.8 × interval, staggered, lock-skip = skipped)

| Job | When (IST) | Budget | Notes |
|---|---|---|---|
| `people.ats` | after each board poll | 5 min | |
| `people.github` | every 2 h at :40 | 60 min | core ≤ 1/s, search ≤ 20/min |
| `people.team_pages` | every 3 h at :25 | 90 min | via Agent Reach `read`; 1 req/5 s per host |
| `people.socialbios` | daily 03:30 | 60 min | HF, Bluesky, YC, OpenAlex, Form D |
| `ar.exa_search` | daily 04:30 + 16:30 | 10 min each | ≤ 80 searches/day total |
| `ar.linkedin_jobs` | daily 10:15 | 10 min | ≤ 40 requests, stop on 429 |
| `ar.doctor` + `agent-reach update` | Sunday 02:30 | 10 min | feeds health |
| `tasks.manual` (LinkedIn + X files) | daily 08:30 | 5 min | |
| `people.recompute` | daily 05:00 | 20 min | confidence, coverage, expiry |

## P10.12 Report back after 24 h and 7 days
1. **CSV rows before vs after P10.3** (main number).
2. People per source; contacts ≥ 0.8; companies with coverage ≥ 0.8.
3. Emails by type (github_profile / personal site / team page / ATS / HN vs commit-only).
4. Agent Reach: version, enabled channels, calls, policy rejects, new companies, new published emails, Exa spend.
5. Manual LinkedIn and X: tasks shown, items pasted, matches.
6. X API: posts read, USD spent, verified roles.
7. Tests; anything red on the Scrapers page.

## 13. Decisions for Tejmul (ask; don't assume)
1. **X cookie search** (including Agent Reach twitter) until the API is live: keep at ≤ 10/day, or off now?
   **Default: off.**
2. **OpenRouter one-time credit** (~$10.80; raises the free-model cap from ~50 to ~1,000 calls/day): yes/no.
3. **Exa free API key:** create and send it (no card).
4. **Jina free API key:** create and send it.
5. **X developer app + bearer token** for the capped trial.
6. **Bluesky app password** if logged-out profile search returns 403.
7. **School page slugs** for the alumni links (Newton School of Technology, Rishihood University).

**Also pending:** the n8n results file for CSV3 (31 rows) → `python scripts/run.py csv results <file>`.
