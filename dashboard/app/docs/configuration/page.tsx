import type { Metadata } from "next";
import { A, C, Callout, Doc, H2, H3, Lead, P, Table } from "@/components/docs/prose";

export const metadata: Metadata = { title: "Configuration" };

export default function Configuration() {
  return (
    <Doc slug="configuration">
      <Lead>
        Behaviour lives in <C>config.yaml</C>; secrets live in <C>.env</C>. The config is committed and contains no secrets;
        <C>.env</C> is git-ignored. Most values are read live — background jobs pick up a change on their next run; the API
        needs a restart.
      </Lead>

      <H2>config.yaml, section by section</H2>
      <H3>outreach — sending</H3>
      <Table
        head={["Key", "Value", "Meaning"]}
        mono={[0, 1]}
        rows={[
          ["send_mode", "gmail", "Live sending; the alternative writes .eml files to outbox/ (dry run)"],
          ["daily_send_cap", "25", "Emails per day, all kinds"],
          ["guessed_daily_cap", "25", "Of those, to pattern-guessed addresses — idle since 2 Nov 2026: no guessed address reaches the database"],
          ["send_window / send_days", "[10, 19] / mon–fri", "Local hours and days mail may leave"],
          ["pacing", "max_per_run 1 · front_load false · jitter 0.35", "One per run, spread across the window"],
          ["warmup", "first 25 · step 5 · every 2", "Quota = min(cap, first + step × (day ÷ every))"],
          ["bounce_brake", "window_days 7 · max_bounces 6", "Pause guessed addresses after too many bounces — idle for the same reason"],
          ["per_domain_daily_cap", "3", "Cold emails a day into one recipient domain"],
          ["spam_pause_hours · spam_block_cooldown_days", "48 · 21", "After a spam block: no cold mail at all · none into that domain"],
          ["followup_after_days / max_followups", "5 / 1", "One follow-up after five quiet days"],
          ["asks_per_company · contact/company_cooldown_days", "2 · 30 / 30", "Open asks per company; days before asking again"],
          ["draft_expiry_days", "7", "Drafts older than this can’t be approved"],
          ["gate", "60–110 words · subject 2–8 words", "Review-flag thresholds"],
          ["compose", "structure direct_intro · 80–170 words", "Your template, its wordings and subjects"],
          ["pattern_approval", "false", "Approving a kind of email once — off"],
          ["review_mode", "manual", "manual: nothing sends until you click Approve on that exact draft · auto: the review rules approve (ZONULY_REVIEW_MODE overrides)"],
          ["autoreview", "enabled true · min_quality 75", "The review rules: reject in either mode, approve only when review_mode is auto; reasons in logs/autoreview.log"],
          ["do_not_contact", "emails · domains · companies", "Never written to, whatever the pipeline finds"],
        ]}
      />
      <H3>targeting — who is worth it</H3>
      <Table
        head={["Key", "Value", "Meaning"]}
        mono={[0, 1]}
        rows={[
          ["funding", "pre-seed → Series B · 30 months · ≤ $400M", "The funding window"],
          ["overrated", "valuation ≥ $5B or raised ≥ $1B", "Excluded; plus the named famous lists"],
          ["india.min_lpa", "25", "India pay floor (below → below_pay_bar)"],
          ["india.cities", "Bengaluru · Hyderabad", "The only India targets"],
          ["stipend_min_inr_month", "50000", "Internship stipend bar"],
          ["ppo_tier1_lpa / ppo_tier2_lpa", "30 / 30", "Tier thresholds"],
          ["priority.weights", "funding 35 · hiring 35 · pay 20 · valuation 10", "Priority score"],
          ["people.max_per_company", "30", "People kept per company"],
        ]}
      />
      <H3>tick, referrals, actors — the background work</H3>
      <Table
        head={["Key", "Value", "Meaning"]}
        mono={[0, 1]}
        rows={[
          ["tick.scrapers_frozen", "false", "true pauses all scraping: tick install leaves free, paid and audit unloaded"],
          ["tick.free_referral_job", "false", "The free people-search job; off because referrals are Apify's"],
          ["actors.apify.tech_titles", "[engineer, developer, sde, …]", "People-tab search titles: only people who can refer an engineer"],
          ["shortlist.pool_order · interval_seconds", "[Bengaluru, Hyderabad, Remote] · 600", "The shortlist job: one company every 10 min, in this order"],
          ["scheduler.daily_scrape", "false", "The API’s 08:00 daily cycle is off"],
          ["tick.free_interval_seconds", "600", "Free tick every 10 minutes"],
          ["tick.budget_seconds · share", "2400 · leads 0.7 / companies 0.3", "Time budget per free tick and its split"],
          ["tick.paid_hour / paid_minute", "6 / 15", "Daily paid tick"],
          ["tick.fill_per_tick · fill_budget_seconds", "20 · 900", "Companies filled per tick"],
          ["tick.people_per_tick · verify_per_tick", "150 · 120", "Per-tick limits"],
          ["referrals.interval_seconds · cycle_seconds", "900 · 1200", "Referral job: every 15 min, 20 min each"],
          ["referrals.only_buckets", "[Bengaluru, Hyderabad]", "Cities the referral job works"],
          ["actors.apify.daily_usd · cache_hours", "0.60 · 24", "Apify spend per day — the $19 Starter credit over ~31 days"],
          ["actors.apify.mode · per_company · companies_per_run", "full · 25 · 3", "People-tab rows with titles, 25 per company, 3 companies a run"],
          ["actors.apify.interval_seconds · linkedin_backfill_per_run", "1800 · 30", "The Apify job every 30 min; homepages read first for LinkedIn pages"],
        ]}
      />
      <H3>decide, mixer — choosing where to spend</H3>
      <Table
        head={["Key", "Value", "Meaning"]}
        mono={[0, 1]}
        rows={[
          ["decide.shortlist", "Bengaluru 100 · Hyderabad 50 · Remote 100", "Companies kept on each shortlist"],
          ["decide.me.dsa_level", "0.35", "Your interview-DSA level, 0–1. Raise it as you practise; parked companies return"],
          ["decide.dsa", "heavy 0.60 · park_always_above 0.80 · margin 0.15 · high_pay_lpa 35", "When an India company is parked “after DSA”"],
          ["decide.priors.reply", "alpha 2 · beta 18", "Starting belief about a reply: 10%, updated by every send"],
          ["decide.priors.referral_odds_ratio", "6.0", "A referral multiplies the screen’s odds by this"],
          ["decide.gate.min_info", "0.55", "Share of the seven deciding fields needed before deciding (else fill first)"],
          ["decide.draws · avoid_repeat_days", "4000 · 30", "Samples per company · days before a company is picked again"],
          ["mixer.daily_usd · referral_reserve_usd", "0.05 · 0.30", "The mixer’s daily share · what it must leave for referrals"],
          ["mixer.per_run · refresh_days", "2 · 14", "Companies bought per run · days before buying one again"],
          ["mixer.pay_bands · max_dsa", "pays, deep_pockets, funded · 0.5", "The pay-power and no-DSA layers"],
          ["mixer.culture_min · culture_min_reviews", "3.0 · 10", "An AmbitionBox rating under this, on enough reviews, is a skip (India)"],
        ]}
      />

      <H3>openrouter, research, scoring</H3>
      <Table
        head={["Key", "Value", "Meaning"]}
        mono={[0, 1]}
        rows={[
          ["openrouter.aliases", "cheap · judge · writer", "Ranked chains of free models; a call falls through on failure"],
          ["openrouter caps", "18 req/min · ₹100/day · ₹2,500/month", "Checked before every call"],
          ["research.exa_daily_cap", "100", "Exa searches per day"],
          ["research.scrapedo_daily / monthly", "120 / 1000", "scrape.do budget"],
          ["research.x_session_enabled", "false", "Dead key: logged-in X search was removed (P9.1)"],
          ["matching.high_match_threshold", "65", "A high match"],
          ["confidence.bands", "high 65 · medium 48 · low 30", "Selection bands"],
          ["scheduler.scrape_hour / reply_poll_minutes", "8 / 60", "The API’s own scheduler"],
          ["api.host / api.port", "127.0.0.1 / 8000", "Where the API listens"],
        ]}
      />
      <Callout kind="note">
        Some sections are read with built-in defaults and are absent from the file: <C>guardrails</C> (description 60–600
        characters, hiring stale after 30 days, 3 referrers per company), <C>audit</C> and <C>fill</C> (refill after 7 days,
        30 once complete).
      </Callout>

      <H2>Environment variables</H2>
      <P>Read from the process environment, with <C>.env</C> at the repo root folded in first (values already set win). Names only — never commit values.</P>
      <Table
        head={["Variable", "Needed for"]}
        mono={[0]}
        rows={[
          ["OPENROUTER_API_KEY", "Every model call — required"],
          ["GMAIL_APP_PASSWORD", "Sending (SMTP) and reading replies (IMAP)"],
          ["GITHUB_TOKEN", "GitHub API at 5,000 / hour instead of 60"],
          ["EXA_API_KEY", "The metered Exa fallback"],
          ["APIFY_TOKEN", "Buying People tabs (and the mixer’s job ads) from Apify"],
          ["HUNTER_API_KEY", "Hunter.io lookups (not set; pattern learning is off)"],
          ["SCRAPEDO_TOKEN", "scrape.do reads (levels.fyi)"],
          ["X_API_BEARER", "The official X API (off by default, capped). X session cookies are refused: doctor fails on X_AUTH_TOKEN / X_CT0"],
          ["ACTOR_PROXY", "Optional proxy for actor fetches"],
          ["ZONULY_PUBLIC · ZONULY_API_KEY", "Read-only public mode · the operator key that lifts it"],
          ["ZONULY_AUTH · ZONULY_SESSION_SECRET", <>The sign-in gate on the deployed site and the key that signs sessions — see <A key="ac" href="/docs/accounts">Sign in &amp; accounts</A></>],
          ["ZONULY_SMTP_* · ZONULY_MAIL_FROM · ZONULY_PUBLIC_URL · ZONULY_GOOGLE_*", "Sending sign-in codes · the site address · Google sign-in (not set)"],
          ["ZONULY_DB_PATH · ZONULY_CORS_ORIGINS · ZONULY_HOST · PORT", "Deployment overrides"],
        ]}
      />
      <Callout kind="warn" title="A known mismatch">
        The scrape.do backend&apos;s health check looks only for a variable named <C>Scrape_dog</C>, while the reader accepts{" "}
        <C>SCRAPEDO_TOKEN</C>. If scrape.do shows as unavailable in <C>research doctor</C>, that is why.
      </Callout>
    </Doc>
  );
}
