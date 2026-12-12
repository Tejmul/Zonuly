# ZoNuLy 24/7 on an Oracle Cloud Always Free VM — plan (Phase 2, awaiting Tejmul's OK)

Written 2026-12-12 from a read-only investigation of the repo and of the Mac's launchd state. Nothing has
been installed or changed. Each decision gives **the recommendation**, one alternative, and why.

---

## 1. What the investigation found (where the brief's assumptions were wrong)

| Brief said | The code / the Mac says |
|---|---|
| `run.py tick install` installs a 10-min tick, a send agent and an hourly audit | That is the **legacy** installer. The live timetable is `config.yaml schedule:` (IST): **21 enabled jobs**, installed with `run.py schedule install <job>`; `schedule check` prints "aligned". `tick install` would today also load the send, Apify, shortlist and paid agents, so it must never run on the VM. |
| A paced send agent runs | `com.zonuly.tick.send` is on disk but **not loaded**. Per the master brief, ZoNuLy doesn't send email; your n8n does. **But `outreach.send_mode: gmail` (live) is still set**: only the unloaded agent stands between the code and Gmail. |
| Tick every 10 min | `tick.free` runs at :05 and :35 (every 30 min), with a 1,200 s budget. |
| DB ≈ 1.1 GB | **1.7 GB** (318 MB as zstd). |
| Demo snapshot is hand-committed | Already automated: the job `snapshot.publish` runs daily at 08:12. It rebuilds `demo.db.gz`, uploads it to the GitHub release `public-data`, then runs `gh workflow run snapshot.yml`. |
| No headless browser | Playwright **is** a dependency (`pyproject.toml`), but only `research/x_search.py` imports it, and the logged-in X search it serves is off. The package installs on arm64; no browser binary is needed. |
| APScheduler leftovers | The API's in-process scheduler exists, and `api.scheduler: false` keeps it off. The API isn't running on the Mac now. |
| Health checks would be new | `jobhunter/heartbeat.py` already exists (Healthchecks, `ZONULY_HC_<JOB>` env). Only `tick.free` pings it. |
| Backups would be new | `run.py backup` (00:30) makes a consistent copy with SQLite's online backup API, compresses it with zstd, verifies it, and keeps **one** local copy (your rule of 2026-12-06). Nothing goes off-box. |

### 1a. Inventory of every scheduled or long-running process (Mac, now)

All are `.venv/bin/python scripts/run.py …` from the repo root, logging to `logs/<job>.log`. On the Mac, launchd
wraps each in `caffeinate -i -s`. "Lock" is an `fcntl` file lock: a second copy on the **same host** exits at once
and writes a `skipped` row. On **two hosts** the locks don't see each other: two DBs drift apart and every outside
effect below happens twice.

| Job | Schedule (IST) | Budget s | Lock | Command | What it does | Outside effects |
|---|---|---|---|---|---|---|
| tick.free | :05, :35 | 1200 | data/tick.lock | `tick run --kind free` | Leads first (people, re-verification), then the company steps; priority, pay floor, decide | **Reads Gmail** (IMAP, replies; queues follow-up *drafts*), **IndexNow** POST, **pushes `fresh.json.gz` to the GitHub release**, Healthchecks ping |
| audit | :55 | 300 | none | `audit run` | Data-quality audit plus the watchdog (stuck job, DB lock, stale jobs) | **URGENT / digest mail to you** (notify_bot, Gmail SMTP), reads Gmail for reply-commands (`pause`) |
| people.ats | :48 | 300 | people-ats | `schedule run people.ats` | Names on postings (no network) | none |
| people.github | every 2 h :42 | 3600 | people-github | `schedule run people.github` | GitHub API: org members and committers | GitHub API quota |
| people.team_pages | every 3 h :27 | 5400 | people-team | … | Team and about pages, personal sites | web fetches |
| people.socialbios | 03:34 | 3600 | people-socialbios | … | YC, HF, Bluesky, OpenAlex, Form D, HN | web fetches |
| people.recompute | 05:00 | 1200 | people-recompute | … | Confidence, coverage, expiry | none |
| backup | 00:30 | 1200 | backup | `backup` | Online backup → zstd → verify → keep one | none (local) |
| feeds.fast | every 2 h :15 | 600 | feeds | … | Remote job feeds | web |
| poll.hot / warm / cold | 3-hourly :45 / 01:00 / Sun 03:30 | 2400 / 5400 / 7200 | poll (shared) | … | ATS board polling by tier | web (ATS APIs) |
| funding.rss | :25 | 300 | funding | … | Funding news RSS | web |
| index.discover | 02:40 | 10800 | index | … | New-company discovery | web search (keyless Exa via mcporter) |
| today10 | 07:30 | 600 | today10 | … | Today's 10 | **pushes `apply.json` to the GitHub release** |
| visa.registers | Mon 04:47 | 900 | visa-registers | … | Public visa-sponsor lists | downloads |
| snapshot.publish | 08:12 | 3000 | snapshot-publish | … | Public demo snapshot | **uploads `demo.db.gz` to the release and starts the Catalyst deploy workflow** |
| social.bluesky | always on | — | none | `social bluesky` | Bluesky Jetstream listener with a memory guard; launchd KeepAlive restarts it | websocket |
| social.mastodon | every 45 min from :22 | 600 | social-mastodon | … | Mastodon tags | web |
| social.hn | every 6 h :40 | 900 | social-hn | … | HN | web |
| social.classify | :20, :50 | 1200 | social-classify | … | Classifies social posts | OpenRouter :free calls |
| com.zonuly.awake | always on | — | — | `caffeinate` | Keeps the Mac awake | — (**not needed on a server**) |
| *off:* funding.formd, social.x, social.x_api, tick.send, tick.paid, apify, shortlist, referrals | — | | | | | **never installed on the VM** |

Environment: everything is in `.env` (folded into the environment by `jobhunter/__init__.py`). Jobs read `config.yaml`,
`companies.yaml`, `data/lists/*`, `profile/` (7 tracked files, plus untracked ones such as the resume), and
`knowledge/context.yaml`. They write the DB, `data/` (locks, caches, CSVs, `public/`), `logs/`, and
`knowledge/BRIEF.md` / `graph.html` (the tick's `kg` step).

### 1b. macOS assumptions and how each fares on Linux

| Assumption | Where | On Linux |
|---|---|---|
| launchd plists, `launchctl load/unload/list`, `~/Library/LaunchAgents` | `schedule.install`, `tick.install/uninstall/status`, `audit.install` | `install` already refuses off macOS. The `list` probes (`schedule.loaded_agents`, `referrals.py:1385`, `outreach/preflight.py`) already fall back cleanly. **Needs:** a systemd path. |
| `caffeinate`, `pmset` (`scripts/stay_awake.sh`) | plists, `always_loaded` | Only added on darwin. Not needed. |
| `osascript` notifications | `notify.send` | Already a no-op without osascript. |
| `sysctl kern.waketime/boottime` | `watchdog._awake_since` | Returns None. Correct for a box that never sleeps. |
| `ps -o pcpu=,state=,etime=,command=` | watchdog | Works with procps. |
| `/opt/homebrew/bin/gh` fallback | `apply_publish._gh` | Uses `shutil.which("gh")` first. Fine. |
| `gh` signed in through the **macOS Keychain** | apply/fresh/snapshot publish | **Needs:** a `gh auth login` on the VM, with its own token. |
| uv tools in `~/.local/bin` (`agent-reach`, `yt-dlp`) and npm's `mcporter` (Exa) | research backends | **Needs:** installing on the VM (`uv tool install`, Node plus `npm i -g mcporter`). |
| Hard-coded `/Users/...` | only in the generated plists on disk | None in code. |
| Machine clock = IST | **104 naive `datetime.now()`**, 5 `date.today()`, hour-of-day logic (`tick.py:800` paid spread, `tick.py:412` plan notice, sender windows) | **Needs:** the VM's timezone set to Asia/Kolkata (§2.5). |
| Bluesky memory reading (`ru_maxrss` unit) | `bluesky_jetstream.py:93` | Already branches on platform. |

### 1c. arm64 (Ampere)
93 of 94 locked packages have `manylinux aarch64` cp312 wheels or are pure Python. `agent-reach` builds from its sdist
(pure Python). Python is pinned `>=3.12,<3.13`, and uv provides it. Nothing blocks.

### 1d. Port 25
`contacts/verify.py:120` and `contacts/reacher.py` probe SMTP on port 25. Both are off in the tick
(`tick.prove_addresses: false`). Gmail uses an app password over 993/465/587, not port 25. Oracle blocks outbound 25 on new
tenancies by default (lifting it takes a support request, usually refused on free accounts). I'll **test it and
report**, nothing more.

---

## 2. Decisions

### 2.1 Process manager: systemd units **generated from `config.yaml schedule:`**
- **Recommend:** `run.py schedule install --systemd [--all | <job>…]` writes one `zonuly-<job>.service` (Type=oneshot) plus a
  `zonuly-<job>.timer` per enabled job, with OnCalendar taken from the same specs launchd uses. `social.bluesky` becomes
  a long-running service (`Restart=always`, `RestartSec=60`). `config.yaml` stays the only timetable, and
  `schedule check` keeps working.
- **Alternative:** hand-written units (tick, send, audit) as in the brief. **Rejected:** there are 21 jobs, and
  hand-written units would drift from `config.yaml` (your rule since 2026-12-06: "config.yaml schedule: is the timetable").
- **Overlap:** systemd doesn't start a oneshot that's still running, so a timer that fires during a run is
  dropped, not queued. That is the behaviour we want, and the same as today: the `fcntl` lock remains as a second
  guard. Jobs that share a lock (poll.*) are already staggered.
- **Hung jobs:** `TimeoutStartSec = 2 × budget_seconds` kills a hung oneshot. This is the 2026-10-15 "tick hung seven
  hours" failure, now enforced by systemd. (`RuntimeMaxSec` has no effect on oneshot services.)
- **Persistent=true** only on daily and weekly jobs: a missed 00:30 backup runs at boot. The 30-min and hourly jobs
  just wait for their next slot, so a reboot doesn't start ten jobs at once.
- **Memory:** `MemoryMax=3G` per job and `1G` for Bluesky, `Nice=5`. 12 GB leaves room for the API and a backup.
- **Logs:** `StandardOutput=append:/opt/zonuly/logs/<job>.log`, the same files as today, because **the watchdog detects a
  stuck tick by `logs/tick-free.log` going quiet**. journald still records start, stop and exit status
  (`journalctl -u zonuly-tick.free`). logrotate (`copytruncate`, weekly, 4 kept) stops the files growing.

### 2.2 The send agent: **no send unit on the VM**
- **Recommend:** don't create one. ZoNuLy doesn't send (master brief), and it isn't loaded on the Mac today. The
  systemd installer will **refuse** `tick.send`, `tick.paid`, `apify`, `shortlist` and `referrals` by name, and
  `tick install` will refuse on Linux.
- **Alternative:** a `zonuly-send` service. **Rejected:** it would start live Gmail sending (`send_mode: gmail`).
- **Your call (Q1):** I'd also set `outreach.send_mode: dryrun`, so the setting matches the facts. It's one line,
  but it's sending config, so I'll only change it if you say so.

### 2.3 Watchdog and audit: **keep both, as the hourly `audit` job**
systemd's restart covers a crashed Bluesky listener, and `TimeoutStartSec` covers a hung job. Neither sees "the DB
refuses a write lock", "a job hasn't finished in N hours" or "Gmail refuses the sign-in". The watchdog does, and it mails
you. Healthchecks (§2.7) covers the case where the whole box is down.

### 2.4 API: **yes, on 127.0.0.1:8000 only**
- **Recommend:** `zonuly-api.service` (uvicorn on 127.0.0.1, `ZONULY_PUBLIC` unset). Nothing on the VM needs it, but **your
  local dashboard reads the live DB through it**. Once the DB moves, the Mac reaches it with
  `ssh -N -L 8000:127.0.0.1:8000 zonuly`, and `npm run dev` works as before. No port opens.
- **Alternative:** no API. You'd lose the admin view of live data (the public site is a nightly snapshot without people).

### 2.5 Timezone: **set the VM to Asia/Kolkata**
- **Recommend:** `timedatectl set-timezone Asia/Kolkata`. The code has 104 naive `datetime.now()` calls plus
  hour-of-day rules written for IST, and OnCalendar then reads exactly like `config.yaml`.
- **Alternative:** UTC plus `TZ=` in every unit. Commands you run by hand over SSH would then run in UTC unless you
  remembered `TZ`. Fixing 100+ call sites is out of scope.

### 2.6 Layout
- User `zonuly` (system user, no login shell), code `/opt/zonuly` (git clone over HTTPS; the repo is public, so no deploy key).
- DB: `/var/lib/zonuly/jobhunter.db`, through the existing `ZONULY_DB_PATH`.
- `data/`, `logs/`: **stay inside `/opt/zonuly`.** `data/` has 2 tracked files (`lists/india-star.yaml`,
  `plan-notice.txt`), and the locks, caches and exports are paths under the repo root, so moving them would mean code
  changes. Both are gitignored, and `deploy.sh` only fast-forwards.
- Secrets: `/etc/zonuly/zonuly.env` (0600, zonuly), loaded by `EnvironmentFile=`, plus a symlink
  `/opt/zonuly/.env → /etc/zonuly/zonuly.env`, so commands you run over SSH (CSV exports, `--sent`) see the same keys.
- Python: uv, `uv sync --frozen`. Tools: `uv tool install agent-reach yt-dlp`, Node LTS plus `npm i -g mcporter`, then
  `mcporter config add exa …`, `gh`, `zstd`, `sqlite3`, `rclone`.

### 2.7 Health monitoring
- **Recommend:** Healthchecks.io free plan (20 checks). Four checks: `tick.free` (period 30 min, grace 30), `audit`
  (1 h), `backup` (1 d), `poll.hot` (3 h). The Bluesky listener is covered by `Restart=always` plus the watchdog.
  Code change: `schedule.run_job`, `audit run` and `backup` call the existing `heartbeat.ping()`. Off until a URL is set, exactly like the tick today. Every tick
  already logs a JSON summary line to `logs/tick-free.log` and a `scrape_run` row.
- **Alternative:** systemd `OnFailure=` sending mail. **Rejected:** it can't tell you the box is *gone*, and that is
  the point of a dead-man's switch.

### 2.8 Off-box backups
| Option | Cost | Same failure domain as the VM? | Personal data | Verdict |
|---|---|---|---|---|
| **Google Drive via rclone `crypt`** | free (15 GB shared with Gmail; 7 × 318 MB ≈ 2.2 GB) | **No**: Google, not Oracle | Encrypted on the VM before upload; Google stores ciphertext | **Recommend** |
| Oracle Object Storage | free (20 GB) | **Yes**: if Oracle reclaims the VM or suspends the free tenancy, backups go with it | Private bucket | Alternative |
| Catalyst Stratus | free to 1,000 uploads, then a $5 minimum | No | Would put the private DB in the public site's project; uploads from outside AppSail need an OAuth refresh token | No |

- Flow: `zonuly-backup.service` runs the existing `run.py backup` (online backup → zstd → verify → one local copy), then
  `deploy/oracle/backup.sh` uploads that file to `zdrive-crypt:zonuly/`, deletes remote copies older than 7 days,
  and pings Healthchecks.
- **Note for you:** your rule of 2026-12-06 was "1 backup for database". This keeps the one local copy *and* adds 7
  days off-box, as this brief asks. The 7-day pruning of the **remote** copies is automatic. I'm reading this brief as
  your OK for that deletion (checkpoint C). Say if not.
- **The crypt password must live somewhere other than the VM** (your password manager). Without it the backups can't be read.

### 2.9 Security
SSH keys only (`PasswordAuthentication no`, `PermitRootLogin no`), Oracle's own iptables rules
(not ufw: Oracle advises against it on its images; review 2026-12-12) narrowed by `lockdown-ssh.sh` to Tailscale or one
address, the VCN security list rule removed or narrowed to match (required) and checked by `scan_from_outside.py`, unattended-upgrades for security
updates, fail2ban for sshd. No secrets in the repo. `/etc/zonuly` is 0700.

### 2.10 Demo snapshot automation: **yes, it exists already**
`snapshot.publish` moves to the VM unchanged. It needs no new CI secrets, and the 235 MB ceiling is already enforced by
`make_demo_db.py` and `pick_snapshot.py`. It needs `gh` on the VM with release-upload and workflow-run rights (see credentials).

### 2.11 Oracle shape
VM.Standard.A1.Flex, 2 OCPU / 12 GB, Ubuntu 24.04 arm64, 100 GB boot volume (Always Free: 200 GB of block storage
in total — corrected 2026-12-12 from Oracle's page: Always Free Ampere is 2 OCPU / 12 GB in total, exactly this VM). If you get "Out of capacity": try the other availability domains, then 1 OCPU / 6 GB (enough), then retry
at off-peak hours. Your **home region is fixed at sign-up**: pick Mumbai or Hyderabad for latency to you, or any
region with A1 capacity, since latency doesn't matter for scraping.

---

## 3. Cutover: never two schedulers, never two DBs

0. **Rehearsal (VM only, no outside effects):** restore the latest backup to `/var/lib/zonuly/rehearsal.db` and run one
   `tick run --kind free` with `ZONULY_DB_PATH` pointing there, using an env file **without** `GMAIL_APP_PASSWORD`,
   `INDEXNOW_KEY` or the gh login. Gmail, IndexNow and GitHub pushes then fail cleanly (each step already catches its own
   error). Nothing is sent, published or pinged. Then `run.py doctor`.
1. **Freeze the Mac:** `run.py schedule uninstall --all` (new) unloads every `com.zonuly.*` agent (including `awake` and
   `bluesky`) and **moves the plists to `~/Library/LaunchAgents.zonuly-off/`**. Unloading alone isn't enough, because
   launchd reloads everything in `~/Library/LaunchAgents` at the next login, and that folder holds `tick.send`. Wait
   until no lock file is held (`run.py schedule status`). Check: `launchctl list | grep -i zonuly` prints nothing.
2. **Final copy on the Mac:** `sqlite3 jobhunter.db ".backup data/cutover.db"` → `PRAGMA integrity_check` → zstd.
3. **Copy:** `cutover.db.zst`, `.env`, `profile/` (untracked files), and `data/` without `backups/` and `cache/` (≈ 60 MB),
   via rsync over SSH.
4. **On the VM:** decompress → `PRAGMA integrity_check` = ok → row counts match the Mac's (`metrics.py`) → move into
   `/var/lib/zonuly/` → `run.py doctor`.
5. **Start:** `run.py schedule install --systemd --all` and `systemctl start zonuly-api`. Watch 3 ticks.
6. **Rollback** (any time): `run.py schedule uninstall --systemd --all` on the VM → `.backup` on the VM → copy
   to the Mac → integrity check → plists back from `LaunchAgents.zonuly-off/` → `run.py schedule install <jobs>`.
   The DB moves one way at a time, and only while both schedulers are off.

## 4. Port 25 test
`timeout 10 bash -c '</dev/tcp/gmail-smtp-in.l.google.com/25' && echo open || echo blocked` on the VM. Result
reported. The prover stays off either way.

## 5. What I'll build in Phase 3 (branch `infra/oracle-24x7`, PR, not main)
1. `jobhunter/schedule.py`: systemd unit generation (`install --systemd`, `uninstall [--systemd] [--all]`, `status`), with the
   refusal list. The launchd path is unchanged, apart from the new `uninstall` that moves plists aside.
2. `scripts/run.py`: the CLI flags. `tick install` refuses on Linux and points to `schedule install --systemd`.
3. Heartbeat pings in `schedule.run_job`, `audit run` and `backup`. **No scraper, guardrail, admission or sending code changes.**
4. `deploy/oracle/`: `bootstrap.sh` (idempotent), `deploy.sh`, `backup.sh`, `logrotate.conf`, `sshd` drop-in,
   `zonuly-api.service`, `README.md` (runbook: console, SSH, bootstrap, secrets, cutover, logs, updates, restore,
   rollback).
5. Tests for the unit generator (OnCalendar output for each spec kind, the refusals, the timeout/persistent rules).
6. `.env.example` (`ZONULY_DB_PATH`, `ZONULY_HC_*`) and a README section.

## 6. Who does what
**You (I can't):** create the Oracle account and VM; give me SSH access (I generate the key, you paste the public
half into the console); create the Healthchecks checks; authorise rclone on Google Drive (one browser login); create the GitHub
token; store the crypt password; decide Q1 and the PAYG question.
**Me:** everything in §5; over SSH, bootstrap, rehearsal, cutover, the 3-tick watch, the backup/restore proof and the
port 25 test, stopping at each checkpoint.

## 7. Risks
- **Idle reclamation:** Oracle may reclaim an Always Free VM whose CPU, network *and* memory 95th percentile stay under
  20 % for 7 days. This workload is mostly I/O-waiting, so it is a real risk. Upgrading the account to **Pay As You Go**
  stops reclamation and costs nothing while usage stays inside Always Free limits. Your decision.
- `send_mode: gmail` stays live in config until Q1.
- A 1.7 GB DB on one boot volume: covered by the nightly off-box copy, so you'd lose at most a day.
- The tick's `kg` step rewrites `knowledge/BRIEF.md` on the VM. `deploy.sh` discards those generated files before
  fast-forwarding.

---

## 8. Tejmul's answers (2026-12-12)
- **Approved**, with one question: why is `referrals` excluded? It neither sends mail nor uses Apify. It is the old
  standalone loop (`run.py referrals run`, off since 2026-10-23) over the same free people search the tick's people
  step runs every 30 minutes (70 % of the tick, leads first), which the five `people.*` jobs extend (ATS postings,
  GitHub, team pages, social bios, recompute). Referral scraping therefore runs 24/7 on the VM without it, so there
  is nothing to split. Turning the loop on as well would mostly search the same companies twice.
- `outreach.send_mode: dryrun`, a separate commit (5cf4892) with a test.
- 7 days of encrypted backups in Google Drive: yes. Tell him the compressed size after the first upload.
- He upgrades the account to Pay As You Go and sets a budget alert himself (README §1).
- VM env: no X cookies, Apify or scrape.do keys; Zoho isn't used there. The Gmail app password is only read by the tick's
  reply check. It is left out unless he asks (`WITH_GMAIL=1`).
- "Focus on the scrapers": every free scraper running today goes to the VM, Agent Reach included. Apify stays off.

## 9. Review answers (2026-12-12, second round)
**GitHub token.** The VM writes release assets (Contents) and starts the deploy workflow (Actions). A deploy key can't
upload release assets, and the snapshot is over GitHub's 100 MB file limit for git. Options, narrowest first:
1. **Data repo (narrowest):** a new public repo `Tejmul/zonuly-data` holds the release `public-data`. The token gets
   Contents: write on **that repo only**, with no access to the code repo at all. Changes: `today10.publish.repo` →
   zonuly-data (the three publishers read it); `scripts/pick_snapshot.py` reads the same; `snapshot.yml` gains a daily
   cron deploy (≈10:30 IST), so no Actions permission is needed; `fresh_publish` takes its "since" from the live site's
   `/api/health` `snapshot.built_at` instead of from the upload, so a late or failed deploy never drops fresh rows.
   Needs Tejmul to create the repo. About one PR.
2. **Code repo, Contents: write only:** the same cron and health change, the token on Tejmul/Zonuly with Contents only,
   and a ruleset on `main` (PR required, no force push, no bypass). Someone on the VM could still replace the public
   assets or push other branches, but not `main` or the workflows.
3. **As built:** Contents + Actions on Tejmul/Zonuly, with the `main` ruleset (README §5.2).
**SSH**: Tailscale, then no public port (`lockdown-ssh.sh`); an IP allowlist as the alternative; serial-console break-glass.
**Backup key**: on the VM by design, for nightly encryption; the restore copy is in his password manager (README §5.4).
**Refusals**: tested with the forbidden jobs switched on in config and installed twice; plus `ZONULY_SENDING_DISABLED`,
enforced in every send path in code and set by every unit.
**Failing tests**: 4, all stale after policy changes (name-shaped addresses refused 12-05, remote first 11-13, global
remote 12-06). They cover the people queue order and address counting, not scheduling, sending or backups.
**Budget**: quotas are the hard stop (README §1.3); a budget only warns.
**Backups**: restored and checked every morning at 06:10 (`zonuly-backup-verify`).

## 10. Publishing to Tejmul/zonuly-data (token option 1) — BUILT

**Status 2026-12-12:** Tejmul created `Tejmul/zonuly-data` and a fine-grained token granted **only that repo**
(expires 2027-03-12, kept at `~/zonuly-gh-token.txt` on the Mac). He OK'd building this the same day ("the plan we
have to build … You can do all of those things"). Built as described below. Before the merge, the release
`public-data` was created in zonuly-data and given today's three files (step 5).

**Why:** with this token the VM can't push code, change workflows or start runs in `Tejmul/Zonuly`. The worst a
stolen copy can do is replace the public data files, which the next publish overwrites.

**What changes:**
1. `config.yaml today10.publish.repo: Tejmul/zonuly-data`. This one key moves the three uploads (`fresh.json.gz`
   every 30 min, `apply.json`, `demo.db.gz`) and the public instance's reads of `fresh.json.gz`. They all build
   their URL from it (`apply_publish.REPO`).
2. `scripts/pick_snapshot.py` reads the repo from the same config key, not its own `REPO = "Tejmul/Zonuly"`.
3. **The deploy starts on a timer, not from the VM.** Add `schedule: cron: "30 4 * * *"` (10:00 IST) to
   `.github/workflows/snapshot.yml`. The snapshot publish runs 08:12–09:02 IST at most. `snapshot_publish` stops
   calling `gh workflow run` (config `start_workflow: false`), because the VM's token has no access to
   `Tejmul/Zonuly`. The deploy job, pick_snapshot and smoke stay as they are.
4. **The fresh file's "since" comes from what the public instance actually serves.** Today it is stamped when the
   workflow is *started*, which the VM can no longer do. `fresh_publish.since()` reads `snapshot.built_at` from the
   public `/api/health` (it was 2026-12-11T16:49:53Z), and falls back to the stored stamp, then to FALLBACK_HOURS.
   Taking it from the live instance is more exact: a deploy that failed or ran late no longer leaves a gap.
5. A one-off, by hand, with his OK: create the release `public-data` in `Tejmul/zonuly-data`, then copy today's
   three assets into it, so the public instance has something to read before the first VM publish.
6. Tests: the URLs follow the config key; pick_snapshot reads it; `since()` prefers the health value; the
   cron is in the workflow; `snapshot_publish` doesn't start the workflow when told not to.

**Order:** merge 1–4 together, and do 5 before that deploy, so the public instance never points at an empty
release. The old assets in `Tejmul/Zonuly` stay where they are (deleting needs his OK), unused.

**Limits:**
- The demo updates once a day at 10:00 IST instead of right after the publish, about an hour later than today.
- GitHub turns off scheduled workflows in a public repo after 60 days without a commit. The runbook says to
  re-enable it from the Actions tab if that happens; the fresh file keeps the jobs current meanwhile.

**Tokens on the VM after this:** `gh auth login` gets this zonuly-data token (publishing). The scrapers'
`GITHUB_TOKEN` is a **second** token granted no repository: public repositories, read-only.
`make-vm-env.sh --github-read-token` refuses any token that is granted either repo.
