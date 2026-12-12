<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/assets/banner-dark.svg">
    <img src="docs/assets/banner.svg" alt="ZoNuLy — from a funded company to a person who works there, with the address proved on the way" width="100%">
  </picture>
</p>

<p align="center">
  <img alt="Python 3.12" src="https://img.shields.io/badge/python-3.12-3776AB?logo=python&logoColor=white">
  <img alt="FastAPI" src="https://img.shields.io/badge/API-FastAPI-009688?logo=fastapi&logoColor=white">
  <img alt="Next.js" src="https://img.shields.io/badge/dashboard-Next.js-000000?logo=nextdotjs&logoColor=white">
  <img alt="SQLite" src="https://img.shields.io/badge/db-SQLite%20(WAL)-003B57?logo=sqlite&logoColor=white">
  <img alt="Local first" src="https://img.shields.io/badge/local--first-yes-7cf3c4">
  <img alt="Never guesses an email" src="https://img.shields.io/badge/emails-proved%20only-7cf3c4">
  <a href="https://github.com/Tejmul/Zonuly/actions"><img alt="CI" src="https://github.com/Tejmul/Zonuly/actions/workflows/snapshot.yml/badge.svg"></a>
</p>

<p align="center">
  <b>A careers page puts you in a pile of ten thousand. One person inside the company skips the pile entirely.</b><br>
  ZoNuLy finds that person.
</p>

<p align="center">
  <sub>Built by one final-year student who got tired of applying into the void.</sub>
</p>

---

<table align="center">
<tr>
<td align="center" width="33%"><h3>75,553</h3><sub>people found · 25,385 who could refer you today</sub></td>
<td align="center" width="33%"><h3>10,794</h3><sub>companies tracked · of 19,933 seen</sub></td>
<td align="center" width="33%"><h3>2,536</h3><sub>people with fresh proof they still work there</sub></td>
</tr>
</table>

<p align="center">
  <b>That last number is not a bug. It is the entire point.</b><br>
  <sub>Most outreach tools would mail all 75,553. This one will not hand over a name it cannot show still works there, at an address nobody guessed.</sub>
</p>

---

## Why it exists

Four internships in, and the pattern was always the same: the applications that went into a careers
page disappeared, and the ones that came through a human got answered within a day.

So the problem was never *writing applications*. It was finding the humans — the right engineer, at
the right company, who is still there, whose address actually works — a few thousand times over,
without lying to any of them.

That is a data problem wearing a motivation problem's clothes. This is the data system.

<table>
<tr><td><b>12 Nov 2026</b></td><td>55,049 contacts found · 45,857 of them people · 248 proved reachable · 185 asked · and the author is still looking</td></tr>
<tr><td><b>7 Dec 2026</b></td><td>75,553 people · 2,536 with fresh evidence they are still there · 4,189 roles open to a fresher or early-career engineer · still looking</td></tr>
</table>

> The honesty of the third number is the reason the first two are worth anything.

---

## Contents

- [Why it exists](#why-it-exists)
- [By the numbers](#by-the-numbers)
- [How it works](#how-it-works)
- [What makes it different](#what-makes-it-different)
- [The hard parts](#the-hard-parts)
- [Guarantees that are never traded away](#guarantees-that-are-never-traded-away)
- [The dashboard](#the-dashboard)
- [Architecture](#architecture)
- [Getting started](#getting-started)
- [Everyday commands](#everyday-commands)
- [The knowledge graph](#the-knowledge-graph)
- [Configuration](#configuration)
- [Project layout](#project-layout)
- [Public demo](#public-demo)
- [Roadmap](#roadmap)

---

## By the numbers

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/assets/numbers-dark.svg">
    <img src="docs/assets/numbers.svg" alt="Of 75,553 people found, 25,385 work there now by their affiliation and 2,536 have fresh evidence at 0.8 or more; 111 addresses are proved, 33,571 found but unproved" width="100%">
  </picture>
</p>

| | Count | What it means |
|---|---:|---|
| **People** | **75,553** | Everyone found at a target company, each stored with where and how they were found |
| Could refer today | 25,385 | Verified- or likely-current at an active company, a person and not an inbox |
| **Still works there, with fresh evidence** | **2,536** | `employment_confidence` ≥ 0.8: a team page, an org membership, a recent commit, a live mailbox — each signal expires (P10.5) |
| Companies tracked | 10,794 | Of 19,933 seen. The other 9,139 are listed apart with their reason: 4,772 quarantined (mostly a bare name with no site, roles or people), 4,047 rejected or overrated, 164 below the pay bar, 156 merged duplicates |
| Open roles | 19,923 | 1,586 fresher and 2,603 early career (Associate, SDE-1, a plain title that asks under 3 years) — the rest are senior, need 3+ years or are not software |
| Live ATS boards | 20,279 | Greenhouse, Lever, Ashby, Workable … read through their own public APIs |
| Social leads | 608 | Bluesky, Hacker News, Mastodon and X posts that name a hiring company — a lead, never a job |
| **Proved addresses** | **111** | Delivered to, replied from, or SMTP-proved. 248 in November: every address shaped like the person's name was removed on 5 Dec unless mail to it had arrived |
| Found addresses | 33,571 | Published on a page, a profile or a posting, with the URL that proves it — unproved, never guessed |
| Address checks on record | 19,750 | Every verdict from [check-if-email-exists](https://github.com/reacherhq/check-if-email-exists), cached |

> Counts from `jobhunter/metrics.py` on the local database, 7 Dec 2026 — the same functions every dashboard page
> calls, so no two pages disagree. *Tracked + held back = every company seen*; the Companies page lists both.

**The hard open problem moved.** It used to be proving addresses: outbound port 25 is blocked on the
machine that runs this, so the local SMTP prover answers `unknown` to almost everything (measured on
5 Nov: 879 checked, 0 verified, 877 unknown). Since December the harder one is *finding the person*:
from 4 Dec every free web search engine began refusing `site:linkedin.com/in` queries, and that route
went from 100–200 people a day to none. It is switched off on purpose now (`research.people_search_engines: false`),
and people come from sources that are meant to be read: ATS postings, GitHub's API, the companies' own
team pages, YC, Hugging Face, Bluesky profiles, Form D filings and Hacker News.

---

## How it works

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/assets/pipeline-dark.svg">
    <img src="docs/assets/pipeline.svg" alt="Discover, admit, score, referrers, evidence, address, proof, CSV — three gates drop what fails, with the reason logged" width="100%">
  </picture>
</p>

| Stage | What happens |
|---|---|
| **Discover** | Companies and their open roles: 20,000+ ATS boards read through their public APIs (Greenhouse, Lever, Ashby, Workable …), remote job feeds, funding news and SEC Form D, and social posts (Bluesky's public firehose, Mastodon, Hacker News "Who is hiring"). A post is a lead: it can admit a company and heat its board, but only the company's own board confirms a role. |
| **Admission + guardrails** | One gate for every company: a real name, not a duplicate, not famous or overrated, not a staffing agency, software only, and pay that clears the floor. Every extracted field passes its own validator before it is written; a refused value is logged with its reason. |
| **Role level** | Every role gets `fresher`, `early_career` or `not_eligible` from what the posting says — Senior, Lead, level II+, 3+ years, PhD-only and hardware roles stay out. Today's 10 and the CSV take both eligible levels, fresher first. |
| **Selection + pay** | A 0–100 chance of selection with an itemised, sourced breakdown, and pay first: global remote roles from a $24K floor, $50K target. |
| **Referrers** | People who work there *now*, found where they published themselves: recruiters on the posting, GitHub org members and recent committers, team and about pages, YC founders, HF org members, Bluesky bios. Each signal is a `contact_evidence` row with a weight and an expiry; a person is outreach-ready at 0.8. |
| **The address** | Only an address the person published (a profile, a personal site, a team page, a posting) or one mail has reached. Commit-log addresses are identity keys, never exported. Name-shaped addresses are refused at the database. |
| **Hand-off** | A 7-column CSV for the candidate's own mailer (n8n). ZoNuLy sends nothing. Every address in a sheet is never offered again; a bounce takes it off. |
| **Track + prep** | Reads the mailer's results back, and turns interview reports (Glassdoor, Reddit, blogs) into prep points that name their sources. |

---

## What makes it different

**It never guesses an email address.** Most outreach tools fill `first.last@company.com` and hope.
This one learned why that is a mistake on 30 October 2026, when guessed addresses were mailed, they
bounced, and Google blocked the inbox. One afternoon's convenience cost the sending identity. So:

- Pattern filling is switched off everywhere.
- A database hook (`db._only_verified_addresses`) refuses to put any address on a lead unless a proof row says it is safe.
- An address found on a page or a profile is kept as *unverified* with the URL that proves it was published. It goes in the
  hand-off CSV only as `found`, only when every filter passes (no shared inbox, no stale GitHub address, a current
  affiliation), and the batch's bounce rate is watched: amber above 3 %, red above 5 %. A commit-log address never goes.
- DNS lookups that time out are treated as *unknown*, never as "no mail server".

**Evidence over vibes.** Every number on every page traces to a sentence someone wrote: the pay figure, the funding round,
the reason a person is believed to work there, the reason a role scored 84.

**Focus.** The pipeline works where the candidate wants to work. Right now that is **global remote, pay first**:
full-time software roles that can be done from India, a $24K floor and a $50K target, no visa work — apply first, then
ask for a referral. The India lane (Bengaluru and Hyderabad, ₹20 LPA proved) is kept as a switch.

**Budget-aware.** It runs on $0: free model tiers only, free API keys inside their free credit, and every paid source
(Apify, the official X API) off behind a ledger and a hard monthly stop until the owner says otherwise.

---

## The hard parts

Not the scraping. Scraping is the easy half. These are the problems that took the real work.

**Proving a stranger still works somewhere.** A LinkedIn headline is a claim, a GitHub commit is a
timestamp, a team page is a cache. None of them is proof on its own, and all of them go stale. So each
is a weighted signal with an expiry — a team page counts for 30 days, a commit fades to nothing over a
year — and confidence is `1 − Π(1 − wᵢ)` over what is still fresh. A company's people coverage
(engineers, a manager, a recruiter, a founder) says when to stop looking there.

**Proving an address without sending anything to it.** Every address carries a verdict from an SMTP
conversation that never delivers a message. The failure modes are where the subtlety lives: a
catch-all domain accepts everything and proves nothing, a DNS timeout is *unknown* and not *dead*,
and a blocked port makes every answer meaningless — which is why the prover tests the network before
it trusts its own results.

**Knowing what a company pays when nobody publishes it.** Of 90 live postings sampled on Indian
boards, **zero** stated a salary. So pay is assembled from stated bands on non-senior postings,
aggregator figures treated as weaker evidence, and funding-derived pay power — and a company with no
figure at all is held out of every outreach list rather than guessed at.

**Reading "remote" correctly.** "Remote, Worldwide" is remote. "Remote - US only" is not. Neither is
"Remote in VA, MD, PA", nor "Anywhere in France", nor "CA Remote", nor a San Francisco office whose
description happens to contain the word *remote-friendly*. Each of those was a real posting that got
through an earlier version, and each one is now a named test case.

**Finding people without scraping a search engine.** The easy route — ask a web search engine for
`"Company" engineer site:linkedin.com/in` — worked until the engines started enforcing their terms.
Rather than rotate around the blocks, the system stopped asking, and reads what people and companies
publish to be read: official APIs, first-party pages and public records, each tagged with that basis.

**Refusing to grow the number.** Every gate in this system makes the output smaller. The temptation
to loosen one — to mail the unproved address, to count the unpriced company, to label a guess
*verified* — is constant, and giving in once costs the sending domain. The guard that refuses a
guessed address lives in the database write path, not in a policy document, because a rule you can
forget is not a rule.

---

## Guarantees that are never traded away

| | |
|---|---|
| 🛡️ **Never a guessed address** | No pattern filling, no name-shaped address without delivery; refused in the database write path. |
| 📤 **ZoNuLy sends nothing** | It hands a CSV to the candidate's own mailer; an address in any sent sheet is never offered again. |
| 🔎 **Confidence labels** | Every lead and number says how sure it is and why; a person needs fresh evidence to be outreach-ready. |
| 🔒 **No personal accounts for scraping** | Public pages, official APIs and separate tokens only; no logged-in LinkedIn or X automation. |
| ♻️ **Nothing is deleted** | Junk is quarantined, duplicates merged, both undoable — and listed in the UI with their reason. |
| 💾 **One tested backup** | A nightly, restore-tested database backup, and another before any schema or bulk change. |

---

## The dashboard

A black-and-white Next.js dashboard (light and dark) over the FastAPI backend:

| Page | |
|---|---|
| **Today** | Today's 10 roles to apply to, the latest CSV, and the last batch's bounce rate (verified vs found) |
| **Companies** | Tracked companies (complete, then being filled with what each lacks) and a **Held back** tab listing every other row with why |
| **Company page** | Hiring proof, the best role, people with their evidence, pay power, **interview prep** |
| **Leads** | The referrers, with their affiliation evidence and hand-off batch |
| **★ India** | The India lane: every guardrail-passing Bengaluru and Hyderabad company |
| **Atlas / Graph** | Filters and a ranked, explainable network of why each company scored |
| **Scrapers / Health** | Every source's runs, green / amber / red / grey with the fix; sources switched off by policy say so |

---

## Architecture

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/assets/architecture-dark.svg">
    <img src="docs/assets/architecture.svg" alt="Five layers, imports only point downward: dashboard, api, pipeline and kg, scrapers and contacts, db and guardrails" width="100%">
  </picture>
</p>

- **Backend:** Python 3.12, FastAPI, SQLModel on SQLite (WAL), httpx
- **Frontend:** Next.js, React, Tailwind, GSAP
- **Models:** OpenRouter aliases behind a spend ledger and daily caps — no local model runtime
- **Research channels:** Jina Reader, Exa, GitHub API, yt-dlp — installed with [Agent Reach](https://github.com/Panniantong/Agent-Reach), public routes only
- **Social:** Bluesky Jetstream, Mastodon tag timelines, Hacker News (Algolia) — posts become leads, never jobs
- **Paid data:** Apify and the official X API, off behind a ledger, cache and monthly stop
- **Address proof:** [check-if-email-exists](https://github.com/reacherhq/check-if-email-exists) (Reacher CLI), SOCKS5-ready
- **Hand-off:** a 7-column CSV for the candidate's own n8n mailer; results read back in
- **Scheduling:** macOS launchd, one job per entry in `config.yaml schedule:` (IST); `run.py schedule check` must say *aligned*
- **Knowledge graph:** every table mirrored into a graph with full-text search (NetworkX)

---

## Getting started

```bash
# backend
uv sync                                   # or: python -m venv .venv && pip install -e .
cp .env.example .env                      # OPENROUTER_API_KEY, APIFY_TOKEN, mail app passwords …
python scripts/run.py doctor              # check models, budget, mail, tokens
python scripts/run.py profile             # parse your resume (profile/resume.pdf) into profile.json
python scripts/run.py serve               # API on :8000

# dashboard
cd dashboard && npm install && npm run dev   # http://localhost:3000

# run it on a schedule (macOS) — the timetable is config.yaml schedule:
python scripts/run.py schedule plan       # every job: when, budget, lock, loaded
python scripts/run.py schedule install tick.free poll.hot people.recompute backup
python scripts/run.py schedule check      # must print "aligned"
```

---

## Everyday commands

```bash
python scripts/run.py csv make --dry-run             # the 7-column CSV: who would go in, and why the rest did not
python scripts/run.py csv make                       # write it to data/csv_generated/ and record the batch
python scripts/run.py csv results <file>             # read the mailer's results back: sent, bounced
python scripts/run.py people evidence                # evidence by source, people at 0.8, companies covered
python scripts/run.py people recompute               # confidence and coverage now (05:00 daily on its own)
python scripts/run.py health                         # every source: green / amber / red / grey, with the fix
python scripts/run.py doctor                         # keys, switches, policy warnings
python scripts/run.py research company "Acme AI"     # evidence-linked company research
python scripts/run.py kg search "warmth"             # search the project knowledge graph
python scripts/run.py schedule plan                  # every timed job: when (IST), budget, lock, loaded
```

### Running 24/7

The timetable is `config.yaml schedule:` (IST), and **one machine runs it at a time**. On the Mac, launchd:
`run.py schedule install <job>`. On an always-on Oracle Cloud Always Free VM (Ampere, Ubuntu 24.04), systemd:
`run.py schedule install --systemd --all` writes a service and timer per enabled job. Jobs that send mail or spend
money are refused by name. `run.py schedule uninstall --all` takes every job off the machine it runs on (the cutover).
Setup, cutover, logs, updates, encrypted off-box backups and rollback:
[deploy/oracle/README.md](deploy/oracle/README.md). The reasons: [deploy/oracle/PLAN.md](deploy/oracle/PLAN.md).

---

## The knowledge graph

The database carries a graph of everything — every company, role, person and email, plus the project's own decisions,
gaps and session history — so any question has a path to its evidence. On 7 Dec 2026 it held 111,992 nodes and 351,267 edges.

```bash
python scripts/run.py kg build                       # reload context + sync data + BRIEF.md + viewer
python scripts/run.py kg show feature:warmth-tiers   # a node and everything it links to
python scripts/run.py kg path contact:3 company:12   # how two things connect
python scripts/run.py kg hubs                        # the most load-bearing nodes
```

Open `knowledge/graph.html` for the visual; `knowledge/BRIEF.md` is the generated project brief.

---

## Configuration

Everything tunable lives in [`config.yaml`](config.yaml): the focus and the India switch, targeting (famous names, funding and
valuation ceilings, pay floors), the role levels (`eligibility:`), evidence weights and lifetimes (`people.evidence`), the CSV
rules (`csv:`, including `min_employment_confidence`), the schedule, source switches and policy switches
(`research.people_search_engines`, `research.x_session_enabled`), model aliases. Secrets live only in `.env`.

---

## Project layout

```
jobhunter/
  scrapers/      ATS boards, careers pages, funding feeds, India job postings
  contacts/      referrer discovery, evidence and confidence (evidence.py), address proof (reacher.py)
  actors/        Apify sources: People tab, lead databases, job boards — budgeted and cached
  research/      search, page reading, GitHub, YouTube
  outreach/      drafting and the review gate (sending is the candidate's own mailer)
  csvout.py      the 7-column CSV hand-off and its rules
  fresher.py     the role level: fresher | early_career | not_eligible
  social.py      social posts as leads (Bluesky, Mastodon, HN, X)
  metrics.py     every count any page shows
  admission.py   the one gate every company passes
  guardrails.py  one validator per field, called by every write path
  interviews.py  interview reports and prep for the company page
  india_boards.py   company discovery from public ATS board APIs (city, domain and pay proved by the board)
  remote.py         remote-from-India targets: which companies qualify, best first
  remote_boards.py  remote fresher and intern roles open to someone in India
  communities.py    Slack and Discord rooms that post jobs, from public directories
  tick.py        the scheduled run: leads first, companies after
  schedule.py    the launchd timetable from config.yaml
  api.py         FastAPI
dashboard/       Next.js dashboard
scripts/         CLI (run.py), sprint, CSV export, audits, snapshot builder, smoke test
knowledge/       knowledge graph context and the generated brief
docs/assets/     the pictures in this README — drawn by make.py, light and dark
tests/           pytest
```

---

## Public demo

The public instance serves a snapshot, never the live database: `scripts/make_demo_db.py` empties the private tables
(inbound mail, address checks, model spend, cached pages), masks addresses, and stamps the snapshot with its commit and
schema; the people evidence and identity tables never leave the machine. CI rebuilds the environment from the lockfile
and runs `scripts/smoke.py` against it on every push.

```bash
python scripts/make_demo_db.py            # -> demo.db.gz
python scripts/smoke.py --db demo.db
```

---

## Roadmap

- [x] Proved-addresses-only, enforced in the database; name-shaped addresses refused
- [x] Interview prep on the company page
- [x] Global remote, pay first; the India lane kept as a switch
- [x] The 7-column CSV hand-off; ZoNuLy sends nothing
- [x] Social posts as leads: Bluesky, Mastodon, Hacker News
- [x] Role levels: fresher and early career
- [x] Evidence that a person still works there, with expiry, and company people coverage
- [ ] People from the sources that are meant to be read: ATS recruiters, GitHub's API, team pages, personal sites, YC, HF, Bluesky, OpenAlex, Form D
- [ ] Agent Reach on its safe channels only, with Exa and Jina inside their free tiers
- [ ] Manual LinkedIn and X helpers: a daily list of links, a paste form, no automation
- [ ] Address proof from a port-25 server, so Gmail / Google Workspace / Microsoft addresses can be checked

---

**Code map:** which folder and file does what, and how data moves from file to file, in [CODEMAP.md](CODEMAP.md). Every Python file starts with a searchable `ZONULY CODE MAP` header.

**System design (LLD):** requirements, class diagram, OOP, SOLID, design patterns, sequence and activity diagrams, API, database schema, error handling and the working implementation, one file each, in [docs/system-design/](docs/system-design/README.md).

---

<p align="center">Built by <b>Tejmul Movin</b> · local-first, evidence-bound, and allergic to guessed emails.</p>
