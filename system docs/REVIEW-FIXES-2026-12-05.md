# Review fixes — 5 December 2026

Tejmul's site review (12 issues) and his email-removal brief, worked in order. Each item says what
changed, the rows it touched and the tests that hold it. Nothing was deleted: wrong data is marked
or quarantined so it can be restored. Backups: `data/backups/jobhunter-before-review-fixes-20261205-0307.db`,
`data/backups/jobhunter-before-name-shaped-removal-20261205-0337.db`.

## Task list

- [x] Safety: DB backed up, sending held, 7 launchd jobs unloaded, `api.scheduler: false`
- [x] Email brief: every stored address carries proof; 20,968 address values removed (712 mailable)
- [x] Issue 1 — fresher roles: fresher | not_fresher | unknown from the posting itself
- [x] Issue 2 — people seniority buckets, senior words before "engineer"
- [x] Issue 3 — page headings saved as people: 537 quarantined (not deleted), HTML stripped from 1,177 people titles + 230 role titles
- [x] Issue 4 — wrong company descriptions: 395 of 5,655 marked missing (text kept in extraction_reject); rules only, no model
- [x] Issue 5 — salary display: one value when min = max (766 roles), "up to / from" for one bound; conversion verified (both bounds at ₹88/$)
- [x] Issue 6 — funding: header falls back to the total raised (latch.bio now "$163.2M total"); 298 companies back-filled from their own text (253 round amounts, 44 totals); a round cut at the decimal ("USD 130.") stays empty, never guessed
- [x] Issue 7 — "ready to ask" + tier 1/2 need a fresher engineering role (`fresher.eligible`); ranked by priority × best such role's score; 1,113 tier 1/2 → prospect (old reason kept); ready 120 → 18
- [x] Issue 8 — the three code-like addresses are public-snapshot stand-ins (`make_demo_db._stand_in`), not stored; now masked for everyone on a public instance. 111 verified: provider SMTP 100, GitHub commit 9, replied 2
- [x] Issue 9 — `jobhunter/metrics.py` names 9 metrics with definitions; Dashboard, Leads, Companies, Atlas, Scraping health and `/api/metrics` read them; a cross-page test asserts they agree. An unproved inbox no longer counts toward the complete bar (265 complete, was 269)
- [x] Issue 10 — ★ India: the 53 hand-picked rows numbered 1–53 in file order (4 filtered ones keep their number + reason); the 2,627 other BLR/HYD companies in their own section, filtered on the server, 50 a page
- [x] Issue 11 — "Pipeline stopped. Last data: <date>" on every page when the last scrape or audit is > 24 h old (`api.freshness`, root layout). Cause: the public site serves the 9 Nov snapshot (republishing is manual); the machine scraped until 03:05 today, when the jobs were paused for this review
- [x] Issue 12 — `outreach.review_mode` manual (default) | auto; manual sends only what you approved, as approved; both modes refuse a quarantined name, unproved address, non-fresher role, missing description; 34 rules-approved unsent drafts back in the queue; every sent email listed (45: human 25, rules 19, assistant 1)
- [x] Final report (below)

## 1. Summary

| Issue | Files changed | Rows affected | Tests |
|---|---|---|---|
| Email brief | `email_proof.py`, `db.py` (hooks, triggers, `email_removed`), `outreach/sender.py`, `scripts/remove_unproved_emails.py` | 20,968 address values removed (712 mailable + 20,256 hints); people, LinkedIn, GitHub untouched; mailable 823 → 111 at 72 companies | `test_email_proof.py` (+22 name-shaped), fixtures in 12 files |
| 1 Fresher roles | `fresher.py` (new), `confidence.py`, `network.py`, `lists.py`, `targeting.py`, `api.py`, `db.py` (`Job.fresher`), company page, `scripts/classify_fresher.py` | 16,949 roles classified: 1,630 fresher · 9,131 not · 6,188 unknown (11,247 were counted fresher); all re-scored | `test_fresher.py` (33) |
| 2 Seniority buckets | `contacts/roles.py`, `scripts/reclassify_people.py` | ≈1,740 people moved bucket (senior engineer 2,705 → 3,540, eng manager 814 → 1,230) | `test_roles_seniority.py` (46), `test_org_chart.py` |
| 3 Headings as people | `guardrails.py` (`lead_name`, `strip_html`), `db.py` (`Contact.quarantined`), `metrics.py`, `api.py`, `network.py`, `scripts/quarantine_headings.py` | 537 quarantined; 1,177 people titles + 230 role titles cleaned | `test_lead_names.py` (29) |
| 4 Wrong descriptions | `guardrails.py` (`description`), `fill.py`, `scripts/recheck_descriptions.py` | 395 of 5,655 marked missing (text in `extraction_reject`) | `test_description_check.py` (15) |
| 5 Salary display | `normalize.py` (`pay_label`), `dashboard/lib/utils.ts`, company page, `scripts/fix_salary_bounds.py` | 766 roles now one value | `test_salary_display.py` (15) |
| 6 Funding | `guardrails.py` (`parse_funding_text`), `admission.py`, `dashboard/lib/funding.ts`, company page, `scripts/backfill_funding.py` | 298 companies (253 round amounts, 44 totals, 2 dates, 1 stage) | `test_funding_parse.py` (17) |
| 7 Ready + ranking | `fresher.py` (`eligible`), `confidence.py`, `network.py` (`best_role`, `ready_to_ask`), `targeting.py`, companies page, `scripts/demote_no_fresher_eng_role.py` | 1,113 tier 1/2 → prospect; ready companies 120 → 18 | `test_ready_needs_fresher_eng_role.py` (10) |
| 8 Code-like addresses | `access.py`, `api.py` | none (no such address is stored) | `test_public_addresses_masked.py` (4) |
| 9 One metrics module | `metrics.py`, `api.py` (`/api/metrics`), `network.py`, `audit.py`, `guardrails.py`, Dashboard, Health, `lib/api.ts` | 4 companies left the complete set (their only "address" was an unproved inbox) | `test_metrics_agree_across_pages.py` (3), `test_referrals.py` fixed |
| 10 ★ India list | `lists.py`, `api.py`, `lists/[key]/page.tsx`, `components/access.tsx`, `snapshot_cache.py` | none | `test_list_numbering_and_pages.py` (3) |
| 11 Stale banner | `api.py` (`freshness`), `components/stale-banner.tsx`, `app/layout.tsx`, `lib/api.ts` | none | `test_freshness.py` (4) |
| 12 Review mode | `outreach/review_mode.py` (new), `outreach/sender.py`, `autoreview.py`, `patterns.py`, `notify_bot.py`, `api.py`, `db.py` (`Email.approved_hash`), `config.yaml`, `components/review-mode.tsx`, Queue, Dashboard, 6 docs pages, `scripts/sent_emails.py` | 34 drafts approved → draft; 1 column added | `test_review_mode.py` (13); auto mode set in 4 sending-test files |

Test suite: 875 passed, 4 failed. All 4 failures were there before this work (`test_names`, `test_referral_job`, `test_scrape_speed` ×2); a fifth pre-existing failure (`test_referrals`) was the inbox bug fixed in issue 9.

## 2. Metrics, before and after (issue 9)

"Review" is the number on each page in the review; "after" is the live API now, the same on every page.

| Metric | Definition | Before | After |
|---|---|---|---|
| `people_total` | Every person found, at any company, with or without an address; quarantined headings are not people | Dashboard 55,049, labelled "People who could refer you" | 72,036 everywhere, labelled "People found" |
| `ready_referrers` | Confirmed at the company now and able to refer (`guardrails.is_ready`), at an active company; no address needed | Leads 21,197; not shown on the Dashboard | 24,736 on Dashboard ("· N ready to ask"), Leads, Scraping health |
| `people_with_address` | A proved, mailable address (`contact.email`) | 38,033 / 5,543 / 0.8% | 111 on all three |
| `verified_addresses` | Same number by construction: every stored address is proved | Dashboard "verified" 7,270 (an old confidence label) | 111 |
| `companies_complete` | Tracked and passes the complete bar | 1,114 / 1,113 (Atlas) / "Complete 0.1%" (which was "every field filled") | 265 on Dashboard, Companies, Scraping health; "Every field filled" is its own row |
| `companies_tracked` | Active, not a reject or overrated, unless on a hand-picked list | Companies 6,204 vs Docs 7,078 (the Docs' figure was "scraped in all") | 7,368 tracked |
| `companies_scraped_all` | Every company row ever written | (shown as "tracked" on Docs) | 8,386, labelled "scraped in all" |
| `companies_being_filled` | Tracked, not complete yet | | 7,103 |
| `companies_with_address` | Companies with someone who has a proved address | | 72 |
| Leads at one company | `network._reachable`: no quarantined or do-not-contact person | Sarvam: Dashboard 18, its page 15 | 13 on both |

## 3. Unsure, or not changed

- **Rule changes since the review moved the "before" numbers.** The review counted before the address
  cleanup and the quarantine, so 55,049 / 21,197 are not this morning's figures. The table compares
  each with the live number under one definition.
- **The complete bar still counts an address found but not yet proved.** A company needs "a ready
  referrer with an address", and that has counted `email_unverified` since 30 Oct (the address is never shown or
  mailed). Counting only proved addresses would leave about 70 complete companies and hide most of the
  Companies page, so I left it and fixed only the inbox bug. Your call.
- **Tier 1/2 → prospect for 1,113 companies (issue 7).** That follows from issue 1: only 1,630 roles state a
  fresher level. Each row keeps its old reason inside `tier_reason`, so it can be reversed.
- **Truncated round amounts stay empty (issue 6).** "USD 130." could be $130M or $130.5M. The header shows the
  total raised instead of guessing.
- **★ India has 53 hand-picked rows, not 50.** The file holds the report's 52 plus Coupang. All 53 are numbered.
- **The notify bot counts as human approval.** A reply "approve #12" to the bot is your own act on a numbered
  draft, so it records `human` like the Queue does.
- **The sent list's 25 "human" rows before 26 Oct** have an empty approver, as the Queue then wrote nothing.
  The rules only started on 26 Oct, so they were your clicks.
- **The public site's data is still 9 Nov.** The banner now says so there. Republishing the snapshot is
  outward-facing and was not done.

## 4. Review, then resume

Review:
1. Restart the dashboard if it is running (`cd dashboard && npm run dev`). The API was restarted on the
   new code, with the scheduler still off.
2. Open Dashboard, Leads, Companies, Scraping health: People found 72,036 · 24,736 ready to ask; 111 proved
   addresses; 265 complete. Then `/api/metrics`.
3. Open `/lists/india-star`: numbers 1–53, then "Also in Bengaluru & Hyderabad", 50 a page.
4. Open `/queue`: the header says review mode is manual; the 34 returned drafts wait for your Approve.
5. `.venv/bin/python scripts/sent_emails.py` prints every sent email (`--csv` writes
   `data/reports/sent_emails_<date>.csv`, gitignored).

Resume the scheduler and scraping (no sending):
1. `config.yaml` → `api.scheduler: true` (or delete that line), then restart the API:
   `pkill -f "scripts/run.py serve"; nohup .venv/bin/python scripts/run.py serve >> logs/serve.out 2>&1 &`
2. Load the launch agents, all but sending:
   `for j in apify audit referrals shortlist tick.free tick.paid; do launchctl load ~/Library/LaunchAgents/com.zonuly.$j.plist; done`

Resume sending, only when you decide:
1. Approve drafts in the Queue (manual mode: only those can go).
2. Lift the send pause held since 30 Oct (setting `outreach:paused`): reply `resume` to the notify bot,
   or run `.venv/bin/python -c "from jobhunter.notify_bot import set_paused; set_paused(False, by='Tejmul')"`.
3. `launchctl load ~/Library/LaunchAgents/com.zonuly.tick.send.plist`

Rules approving again needs `outreach.review_mode: auto` in `config.yaml` and an API restart. Leave it manual
unless you choose auto.
