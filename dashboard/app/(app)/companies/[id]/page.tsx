"use client";

import Link from "next/link";
import { useParams } from "next/navigation";
import { useEffect, useRef, useState } from "react";
import { useGSAP } from "@gsap/react";
import { rise } from "@/components/anim";
import {
  ArrowLeft, ExternalLink, GitBranch, Loader2, MapPin, ShieldAlert, ShieldCheck, ShieldQuestion, Users,
} from "lucide-react";
import { api, useApi, useTaskWatcher, type RoleRow } from "@/lib/api";
import { BandChip } from "@/components/selection";
import { TierPill } from "@/components/ui/tier";
import { ErrorNote, Loading } from "@/components/ui/primitives";
import { FundingCell } from "@/components/funding";
import { AffiliationBadge } from "@/components/signals";
import { fundingOf, money, roundWhen } from "@/lib/funding";
import { SimilarCompanies, WarmPaths } from "@/components/kg-warm";
import { Dossier } from "@/components/dossier";
import { InterviewPrep } from "@/components/interview-prep";

/* One page per company, in the order you read it: who they are → the hiring post →
   the roles → the people to ask → the money. Every number sits next to the sentence
   it came from, and every action on the page is a button here, not a CLI command. */

type Job = {
  id: number; title: string; location: string | null; remote: boolean; url: string; source: string;
  score: number | null; salary_min_lpa: number | null; salary_max_lpa: number | null;
  is_internship: boolean; stipend_inr_month: number | null; is_senior: boolean; remote_anywhere: boolean;
  fresher?: "fresher" | "not_fresher" | "unknown"; fresher_why?: string | null; pay_label?: string | null;
  posted_at: string | null;
};
type Person = {
  id: number; name: string | null; role: string | null; role_class: string | null; label: string | null;
  rank: number | null; email: string | null; confidence: string | null; evidence: string | null;
  affiliation?: string | null; affiliation_evidence?: string | null;
  github: string | null; linkedin?: string | null; x_handle?: string | null; reachable: boolean; source: string;
};
type Detail = {
  id: number; name: string; description: string | null; website: string | null;
  domain: string | null; github_org: string | null; region: string | null; locations: string[];
  linkedin_url?: string | null;
  segment: { id: string; label: string; layer: string };
  trust?: string; evidence?: Record<string, boolean>;
  story: string | null; story_evidence: string | null;
  valuation_usd_m: number | null; valuation_evidence: string | null; team_size: number | null;
  pay_basis: string | null; pay_basis_evidence: string | null;
  pay_power?: { score: number | null; band: string | null; why: string | null; per_head_usd_k: number | null };
  checks: Record<string, boolean>; bet: boolean; missing: string[];
  hiring_post: { text: string | null; url: string; by: string | null; source: string | null; at: string | null } | null;
  tier: string | null; tier_reason: string | null; underrated: boolean | null; hype_reason: string | null;
  pay: { stipend_inr_month: number | null; stipend_evidence: string | null; ppo_lpa: number | null; ppo_evidence: string | null };
  funding: { stage: string | null; amount_usd_m: number | null; announced: string | null; investors: string[]; evidence: string | null };
  // newer backends only
  funding_round_label?: string | null; overrated?: boolean | null; city?: string | null;
  priority_score?: number | null; priority_why?: string | null;
  hiring: { status: string | null; evidence: string | null; careers_url: string | null; roles_on_their_page: string[]; checked_at: string | null };
  // every public way in (jobhunter/channels.py) — the Slack, the repos, the docs
  channels?: { kind: string; label: string | null; url: string; detail: string | null; evidence: string | null }[];
  best_role?: RoleRow | null;
  jobs: Job[];
  people: Person[];
  leads: number;
  outreach?: { sent: number; replied: number; approved: number; last_sent_at: string | null; target_day: string | null };
  graph: { verdict: { act: string; why: string } | null; skills_they_want_that_i_have: string[]; who_to_ask: { name: string; employment: string | null; employment_why: string | null }[] } | null;
};

const SOURCE_LABEL: Record<string, string> = {
  x: "X", hn: "Hacker News", yc: "the YC directory", ats: "their own job board", careers: "their careers page",
  reddit: "Reddit", exa: "web search", greenhouse: "their Greenhouse board", lever: "their Lever board",
  ashby: "their Ashby board", remoteok: "RemoteOK", wwr: "We Work Remotely", hn_hiring: "Hacker News",
};
const REGION_LABEL: Record<string, string> = {
  us: "United States", uk: "United Kingdom", de: "Germany", nl: "Netherlands", eu: "Europe", india: "India", remote: "Remote",
};
const PP_BAND_LABEL: Record<string, string> = {
  pays: "Pays — they wrote the number", deep_pockets: "Deep pockets", funded: "Funded — can pay",
  thin: "Thin — no evidence they can", unknown: "Unknown — needs research",
};
const PP_BANDS: [string, number, string][] = [
  ["Pays", 100, "a posting states ≥ ₹30 L"],
  ["Deep pockets", 85, "raised $10M+ in the last 24 months, or Series A+ in the last 30 months, or valued ≥ $50M"],
  ["Funded", 65, "raised $3–10M in the last 30 months, or a YC batch in the last 30 months with 10+ people"],
  ["Thin", 30, "under $2M, pre-seed, or the raise is older than 30 months"],
  ["Unknown", 0, "nothing found yet"],
];
const PAY_BASIS_LABEL: Record<string, string> = {
  stated: "Yes — a posting states the pay.",
  "funding-strong": "Very likely — judged from funding, not a stated figure. An estimate, shown as one.",
  "funding-weak": "Doubtful — the funding we found is small, old or in rupees. Needs a stated figure.",
  none: "Unknown — no pay stated and no funding found. Needs research before we spend an email on it.",
};
/* A door you can walk through without an address. Ordered the way the backend ranks them. */
const CHANNEL_LABEL: Record<string, string> = {
  slack: "Slack", discord: "Discord", repo: "Repository", good_first_issue: "Good first issues",
  discussions: "Discussions", forum: "Forum", docs: "Docs", blog: "Blog", youtube: "YouTube",
  x: "X", linkedin: "LinkedIn",
};

const MISSING_LABEL: Record<string, string> = {
  hiring: "hiring not yet proven on their own site", fresher: "no fresher role scraped",
  location: "no remote-from-anywhere role (and not in India)", lead: "no lead with a usable email",
};

export default function CompanyPage() {
  const { id } = useParams<{ id: string }>();
  const { data, loading, error, reload } = useApi<Detail>(`/api/companies/${id}/detail`);
  const { tasks, watch } = useTaskWatcher();
  const [busy, setBusy] = useState<string | null>(null);
  const root = useRef<HTMLDivElement>(null);

  useGSAP(() => { if (data) rise("[data-anim='sec']", { stagger: 0.045 }); },
    { scope: root, dependencies: [!!data] });

  // Opening a company that is still missing parts fills it now, in the background — the
  // API skips one that is complete or was filled in the last few hours.
  const [autoFill, setAutoFill] = useState(false);
  const autoAsked = useRef<string | null>(null);
  const hasData = !!data;
  useEffect(() => {
    if (!hasData || autoAsked.current === id) return;
    autoAsked.current = id;
    api.post<{ task_id: string | null }>(`/api/companies/${id}/fill?auto=true`)
      .then(({ task_id }) => {
        if (!task_id) return;
        setAutoFill(true);
        watch(task_id, () => { setAutoFill(false); void reload(); });
      })
      .catch(() => {});
  }, [hasData, id, watch, reload]);

  async function run(label: string, path: string, body?: unknown) {
    setBusy(label);
    try {
      const { task_id } = await api.post<{ task_id: string }>(path, body);
      watch(task_id, () => { setBusy(null); void reload(); });
    } catch {
      setBusy(null);
    }
  }

  if (error && !data) {
    return (
      <div className="mx-auto max-w-4xl">
        <Link href="/companies" className="inline-flex cursor-pointer items-center gap-1.5 text-[13px] text-ink-2 hover:text-ink">
          <ArrowLeft size={14} /> Companies
        </Link>
        <div className="plate mt-5">
          <ErrorNote
            title={error.includes("not found") || error.includes("404") ? "No company with this number" : undefined}
            message={error}
            onRetry={reload}
          />
        </div>
      </div>
    );
  }
  if (loading && !data) return <div className="plate mx-auto max-w-4xl"><Loading label="Reading the file" rows={8} /></div>;
  if (!data) return null;

  const fund = fundingOf({ funding: data.funding, funding_round_label: data.funding_round_label, valuation_usd_m: data.valuation_usd_m });
  const fundWhen = roundWhen(fund.announced);

  // 2026-12-05 issue 1: fresher means the posting says so (jobhunter/fresher.py), not "title not senior"
  const fresher = data.jobs.filter((j) => j.fresher === "fresher");
  const unknownLevel = data.jobs.filter((j) => (j.fresher ?? "unknown") === "unknown");
  const notFresher = data.jobs.filter((j) => j.fresher === "not_fresher");
  const leads = data.people.filter((p) => p.reachable);
  const others = data.people.filter((p) => !p.reachable);
  // the tech team first (referral rank), then everyone else with a public profile
  const onLinkedIn = others.filter((p) => p.linkedin).sort((a, b) => (a.rank ?? 9) - (b.rank ?? 9));
  const lastTask = tasks[0];

  return (
    <div ref={root} className="mx-auto max-w-4xl">
      <Link href="/companies" className="inline-flex cursor-pointer items-center gap-1.5 text-[13px] text-ink-2 hover:text-ink">
        <ArrowLeft size={14} /> Companies
      </Link>

      {/* ---------------------------------------------------------- 1. the company */}
      <header data-anim="sec" className="mt-5">
        <div className="flex flex-wrap items-center gap-3">
          <h1 className="text-3xl font-semibold tracking-tight">{data.name}</h1>
          {data.tier && <TierPill tier={data.tier} />}
          {data.bet && <span className="chip chip-solid">ready to ask</span>}
          {data.outreach && <OutreachCorner o={data.outreach} />}
        </div>
        <p className="mt-2 flex flex-wrap items-center gap-x-4 gap-y-1 text-[13px] text-ink-2">
          <span className="inline-flex items-center gap-1.5">
            <MapPin size={13} className="text-ink-3" />
            {data.city ?? (data.region ? REGION_LABEL[data.region] ?? data.region.toUpperCase() : "Location unstated")}
            {data.locations.length > 0 && <span className="text-ink-3"> · roles in {data.locations.slice(0, 3).join(", ")}</span>}
          </span>
          <span className="text-ink-3">{data.segment.label}</span>
          {data.overrated && <span className="chip chip-strike" title={data.hype_reason ?? undefined}>overrated</span>}
        </p>
        <p className="mt-3 max-w-2xl text-[15px] leading-relaxed text-ink-2">
          {data.description ?? "No description yet."}
        </p>
        {autoFill && (
          <p className="mt-2 inline-flex items-center gap-1.5 text-[13px] text-ink-2">
            <Loader2 size={13} className="animate-spin" /> Filling this company now. The page updates when it finishes.
          </p>
        )}
        {/* The money, at a glance — the full evidence is in the last section. */}
        <dl className="mt-4 grid grid-cols-2 gap-px overflow-hidden rounded-md border border-line bg-line sm:grid-cols-4">
          <Fact label="Last round">{fund.stage ?? <span className="text-ink-3">—</span>}</Fact>
          <Fact label="Raised">{money(fund.amountUsdM)
            ?? (money(fund.totalUsdM) ? <span title="the round amount is not stated; this is the total raised across all rounds">{money(fund.totalUsdM)} total</span> : null)
            ?? <span className="text-ink-3">—</span>}</Fact>
          <Fact label="Announced">
            {fundWhen ? (
              <span className={fundWhen.recent ? "" : "text-ink-2"}>
                {fundWhen.label}
                <span className={`ml-1.5 text-[11px] ${fundWhen.recent ? "font-medium" : "font-normal text-ink-3"}`}>
                  {fundWhen.recent ? "recent" : fundWhen.ago}
                </span>
              </span>
            ) : <span className="text-ink-3">—</span>}
          </Fact>
          <Fact label="Valuation">{money(fund.valuationUsdM) ?? <span className="text-ink-3">not stated</span>}</Fact>
        </dl>
        <div className="mt-4 flex flex-wrap gap-2">
          {data.website && <OutLink href={data.website} icon={<ExternalLink size={13} />}>Website</OutLink>}
          {data.hiring.careers_url && <OutLink href={data.hiring.careers_url} icon={<ExternalLink size={13} />}>Careers</OutLink>}
          {data.github_org && <OutLink href={`https://github.com/${data.github_org}`} icon={<GitBranch size={13} />}>GitHub</OutLink>}
          {data.linkedin_url && <OutLink href={data.linkedin_url} icon={<ExternalLink size={13} />}>LinkedIn</OutLink>}
          {!data.description && (
            <ActionButton busy={busy === "enrich"} onClick={() => run("enrich", `/api/companies/${data.id}/enrich`)}>
              Read their site
            </ActionButton>
          )}
          {data.team_size ? <span className="marginal self-center">{data.team_size} people</span> : null}
        </div>
      </header>

      {/* ---------------------------------------------------------- what is missing */}
      {!data.bet && (
        <section data-anim="sec" className="mt-6 plate bg-surface-2 px-4 py-3.5">
          <p className="eyebrow">Before we write to anyone here</p>
          <ul className="mt-2 space-y-1 text-[13px] text-ink-2">
            {data.missing.map((m) => <li key={m}>· {MISSING_LABEL[m] ?? m}</li>)}
          </ul>
          {data.graph?.verdict && (
            <p className="mt-2 text-[12.5px] leading-relaxed text-ink-3">{data.graph.verdict.why}</p>
          )}
        </section>
      )}

      {/* ------------------------------------------------- ways in: rooms, repos, docs */}
      {data.channels?.length ? (
        <Section
          title="Ways in"
          sub={
            data.hiring.status === "no_open_roles"
              ? "They are not posting roles right now, so these are the doors that are still open — and none of them needs an email address."
              : "Public rooms, repositories and pages belonging to them. Every link was read off a page, never guessed."
          }
          action={
            <ActionButton busy={busy === "channels"} onClick={() => run("channels", `/api/companies/${data.id}/channels`)}>
              Look again
            </ActionButton>
          }
        >
          <ul className="space-y-2">
            {data.channels.map((ch) => (
              <li key={`${ch.kind}:${ch.url}`} className="flex flex-wrap items-baseline gap-x-2.5 gap-y-1">
                <span className="marginal w-28 shrink-0">{CHANNEL_LABEL[ch.kind] ?? ch.kind}</span>
                <a
                  href={ch.url}
                  target="_blank"
                  rel="noreferrer"
                  className="min-w-0 break-all text-[13px] font-medium underline decoration-line underline-offset-2 hover:decoration-ink"
                >
                  {ch.label && ch.label !== CHANNEL_LABEL[ch.kind] ? ch.label : ch.url.replace(/^https?:\/\//, "")}
                </a>
                {ch.detail ? <span className="tnum text-[12px] text-ink-3">{ch.detail}</span> : null}
              </li>
            ))}
          </ul>
        </Section>
      ) : null}

      {/* ---------------------------------------------------------- 2. the hiring post */}
      <Section title="The hiring post" sub="Where we saw that they are hiring — the thing to show if anyone asks">
        <div className="flex flex-wrap items-start gap-x-6 gap-y-3">
          <div className="min-w-0 flex-1">
            {data.hiring_post ? (
              <p className="text-[13px] leading-relaxed">
                <a href={data.hiring_post.url} target="_blank" rel="noreferrer" className="font-medium underline decoration-line underline-offset-2 hover:decoration-ink">
                  {data.hiring_post.text ?? data.hiring_post.url}
                </a>
                <span className="block text-[12px] text-ink-3">
                  {data.hiring_post.by ? `posted by ${data.hiring_post.by}` : "the company itself"}
                  {data.hiring_post.source ? ` on ${SOURCE_LABEL[data.hiring_post.source] ?? data.hiring_post.source}` : ""}
                  {data.hiring_post.at ? ` · ${data.hiring_post.at.slice(0, 10)}` : ""}
                </span>
              </p>
            ) : (
              <p className="text-[13px] text-ink-3">No post on record yet.</p>
            )}
          </div>
          <div className="shrink-0">
            <HiringVerdict hiring={data.hiring} />
          </div>
        </div>
        {data.hiring.evidence && <Quote>{data.hiring.evidence}</Quote>}
        <div className="mt-3">
          <ActionButton busy={busy === "verify"} onClick={() => run("verify", `/api/companies/${data.id}/verify-hiring?fresh=true`)}>
            Re-check on their site
          </ActionButton>
        </div>
      </Section>

      {/* ---------------------------------------------------------- the research dossier, when one exists */}
      <Dossier companyId={data.id} />

      {/* ---------------------------------------------------------- interview prep */}
      <InterviewPrep companyId={data.id} />

      {/* ---------------------------------------------------------- the best bet here */}
      <Section title="Best bet here" sub="The role with the best odds of selecting you (India and Remote first), and why.">
        {data.best_role ? (
          <div className="flex flex-wrap items-start gap-x-6 gap-y-3">
            <div className="flex shrink-0 flex-col items-start gap-1">
              <span className="tnum text-2xl font-semibold">{data.best_role.score}</span>
              <BandChip band={data.best_role.band} />
            </div>
            <div className="min-w-0 flex-1">
              <Link href={`/roles/${data.best_role.id}`} className="text-[13px] font-medium hover:underline">
                {data.best_role.title}
              </Link>
              <span className="ml-2 text-xs text-ink-3">
                {data.best_role.market === "india" ? "India" : data.best_role.market === "remote" ? "Remote" : "On-site abroad"}
              </span>
              <ul className="mt-1.5 space-y-0.5 text-xs text-ink-2">
                {data.best_role.top_reasons.map((r, i) => <li key={i}>+ {r}</li>)}
                {data.best_role.main_blocker && <li className="text-ink-3">− {data.best_role.main_blocker}</li>}
              </ul>
            </div>
          </div>
        ) : (
          <p className="text-[13px] text-ink-3">No role scored here yet.</p>
        )}
      </Section>

      {/* ---------------------------------------------------------- 3. the roles */}
      <Section
        title={`Roles (${fresher.length} fresher · ${unknownLevel.length} level not stated · ${notFresher.length} not fresher)`}
        sub="Fresher only when the posting says so: 0–1 years, new grad, intern, junior. Not-fresher roles are kept so you can see they are hiring, not to apply to."
      >
        {data.jobs.length === 0 ? (
          <p className="text-[13px] text-ink-3">None scraped yet.</p>
        ) : (
          <ul className="divide-y divide-line">
            {[...fresher, ...unknownLevel, ...notFresher].slice(0, 20).map((j) => (
              <li key={j.id} className="flex items-center gap-3 py-2.5">
                <a href={j.url} target="_blank" rel="noreferrer" className={`truncate text-[13px] hover:underline ${j.fresher === "not_fresher" ? "text-ink-3" : ""}`}
                  title={j.fresher_why ?? undefined}>
                  {j.title}
                </a>
                {j.remote_anywhere && <span className="chip shrink-0">from anywhere</span>}
                {j.is_internship && <span className="chip shrink-0">intern</span>}
                {j.fresher === "fresher" && <span className="chip shrink-0" title={j.fresher_why ?? undefined}>fresher</span>}
                {j.fresher === "not_fresher" && (
                  <span className="chip shrink-0" title={j.fresher_why ?? undefined}>
                    {j.is_senior ? "senior" : (j.fresher_why ?? "not fresher").split(" — ")[0].replace(" and no new-grad statement", "")}
                  </span>
                )}
                <span className="ml-auto shrink-0 text-[12px] text-ink-3">{j.location ?? (j.remote ? "Remote" : "—")}</span>
                {j.pay_label && <span className="tnum shrink-0 text-[12px] text-ink-2">{j.pay_label}</span>}
                {j.score != null && <span className="tnum shrink-0 text-[12px] text-ink-2">{j.score}</span>}
              </li>
            ))}
          </ul>
        )}
      </Section>

      {/* ---------------------------------------------------------- 4. the leads */}
      <Section
        title={`Leads to reach (${leads.length})`}
        sub="People here we can actually write to, best referrer first. Drafts go to the Queue for your approval."
        action={
          <ActionButton busy={busy === "people"} onClick={() => run("people", `/api/companies/${data.id}/find-contacts`)}>
            <Users size={13} /> Find leads
          </ActionButton>
        }
      >
        {leads.length === 0 ? (
          <p className="text-[13px] text-ink-3">
            {data.people.length ? "People on file, but none with a usable address yet." : "Nobody found yet — press Find leads."}
          </p>
        ) : (
          <ul className="divide-y divide-line">
            {leads.slice(0, 15).map((p) => (
              <li key={p.id} className="flex flex-wrap items-center gap-x-3 gap-y-1 py-2.5">
                <span className="text-[13px] font-medium">{p.name ?? "unnamed"}</span>
                <span className="text-[12px] text-ink-3">{p.label ?? p.role_class}</span>
                <span className="tnum text-[12px] text-ink-2">{p.email}</span>
                <AffiliationBadge affiliation={p.affiliation} evidence={p.affiliation_evidence} />
                <span className="chip">{p.confidence}</span>
                <span className="ml-auto flex items-center gap-2">
                  {p.github && <a href={p.github} target="_blank" rel="noreferrer" title="GitHub" className="text-ink-3 hover:text-ink"><GitBranch size={13} /></a>}
                  {p.linkedin && (
                    <a href={p.linkedin} target="_blank" rel="noreferrer" title="Their public LinkedIn profile — message them there too"
                      className="rounded-sm border border-line px-1.5 py-0.5 text-[11px] text-ink-2 hover:border-ink hover:text-ink">
                      LinkedIn
                    </a>
                  )}
                  {/* a DM route, found never sent — the ask still goes through the queue */}
                  {p.x_handle && <a href={`https://x.com/${p.x_handle}`} target="_blank" rel="noreferrer" title="X — a DM route" className="font-mono text-[11px] text-ink-3 hover:text-ink">@{p.x_handle}</a>}
                  <ActionButton
                    busy={busy === `draft:${p.id}`}
                    onClick={() => run(`draft:${p.id}`, "/api/emails/draft", { contact_id: p.id, job_id: fresher[0]?.id ?? data.jobs[0]?.id ?? null })}
                  >
                    Draft email
                  </ActionButton>
                </span>
                {p.evidence && <span className="w-full text-[11.5px] text-ink-3">{p.evidence}</span>}
              </li>
            ))}
          </ul>
        )}
        {onLinkedIn.length > 0 && (
          <div className="mt-5">
            <h3 className="text-[12.5px] font-semibold">Message on LinkedIn ({onLinkedIn.length})</h3>
            <p className="mt-0.5 text-[11.5px] text-ink-3">No usable address yet, but their public profile is known: a connection note or message there works too.</p>
            <ul className="mt-2 divide-y divide-line">
              {onLinkedIn.map((p) => (
                <li key={p.id} className="flex flex-wrap items-center gap-x-3 gap-y-1 py-2">
                  <span className="text-[13px] font-medium">{p.name ?? "unnamed"}</span>
                  <span className="text-[12px] text-ink-3">{p.label ?? p.role_class}</span>
                  {p.role ? <span className="max-w-[28rem] truncate text-[11.5px] text-ink-3">{p.role}</span> : null}
                  <span className="ml-auto flex items-center gap-2">
                    {p.github && <a href={p.github} target="_blank" rel="noreferrer" title="GitHub" className="text-ink-3 hover:text-ink"><GitBranch size={13} /></a>}
                    {p.x_handle && <a href={`https://x.com/${p.x_handle}`} target="_blank" rel="noreferrer" title="X — a DM route" className="font-mono text-[11px] text-ink-3 hover:text-ink">@{p.x_handle}</a>}
                    <a href={p.linkedin ?? undefined} target="_blank" rel="noreferrer" title="Open their LinkedIn profile"
                      className="rounded-sm border border-line-strong px-2 py-0.5 text-[11px] font-medium text-ink hover:border-ink">
                      LinkedIn
                    </a>
                  </span>
                </li>
              ))}
            </ul>
          </div>
        )}
        {others.length > onLinkedIn.length && (
          <details className="mt-3">
            <summary className="cursor-pointer text-[12px] text-ink-3">{others.length - onLinkedIn.length} more on file with neither an address nor a LinkedIn profile</summary>
            <ul className="mt-2 divide-y divide-line">
              {others.filter((p) => !p.linkedin).slice(0, 20).map((p) => (
                <li key={p.id} className="flex items-center gap-3 py-2 text-[12.5px] text-ink-3">
                  <span>{p.name ?? "unnamed"}</span><span>{p.label ?? p.role_class}</span>
                  <span className="ml-auto">{p.email ?? "no address"}</span>
                </li>
              ))}
            </ul>
          </details>
        )}
      </Section>

      {/* ---------------------------------------------------------- warm paths (knowledge graph) */}
      <Section
        title="Warm paths"
        sub="Why a person here might answer you — read from their own profile, headline or repos, never inferred. Strongest first; the quote is the evidence."
      >
        <WarmPaths cid={data.id} />
      </Section>

      {/* ---------------------------------------------------------- similar companies (knowledge graph) */}
      <Section
        title="Similar companies"
        sub="If this one is a good bet, these are its neighbours in the graph: shared investors (a small fund counts more) and the skills their roles ask for."
      >
        <SimilarCompanies cid={data.id} />
      </Section>

      {/* ---------------------------------------------------------- 5. the story */}
      <Section
        title={data.story_evidence?.startsWith("http") ? "How they started" : "What they say they do"}
        sub={data.story_evidence?.startsWith("http")
          ? "Why they started, how and where it began, who — read from their own About page, never invented"
          : "From the YC directory. Their About page has not been read for the origin story yet — press the button."}
        action={
          <ActionButton busy={busy === "enrich"} onClick={() => run("enrich", `/api/companies/${data.id}/enrich?fresh=true`)}>
            Read their site again
          </ActionButton>
        }
      >
        {data.story ? (
          <>
            <p className="max-w-3xl text-[13px] leading-relaxed text-ink-2">{data.story}</p>
            {data.story_evidence && (
              <p className="mt-2 text-[11.5px] text-ink-3">
                read from{" "}
                {data.story_evidence.startsWith("http")
                  ? <a href={data.story_evidence} target="_blank" rel="noreferrer" className="underline underline-offset-2">{data.story_evidence.replace(/^https?:\/\//, "").slice(0, 60)}</a>
                  : data.story_evidence}
              </p>
            )}
          </>
        ) : (
          <p className="text-[13px] text-ink-3">Not read yet — nothing on their site or in the directory told the story.</p>
        )}
        <dl className="mt-4 flex flex-wrap gap-x-8 gap-y-2">
          <div><dt className="marginal">team</dt><dd className="tnum mt-0.5 text-[12.5px]">{data.team_size ? `${data.team_size} people` : "—"}</dd></div>
          <div><dt className="marginal">valuation</dt><dd className="tnum mt-0.5 text-[12.5px]">{money(fund.valuationUsdM) ? `${money(fund.valuationUsdM)} (stated)` : "not stated anywhere we read"}</dd></div>
          <div><dt className="marginal">investors</dt><dd className="mt-0.5 text-[12.5px]">{data.funding.investors.length ? data.funding.investors.join(", ") : "—"}</dd></div>
        </dl>
        {data.valuation_evidence && <Quote>{data.valuation_evidence}</Quote>}
      </Section>

      {/* ---------------------------------------------------------- 6. the money */}
      <Section
        title="Can they pay a fresher ₹30–40 L? — Pay Power"
        sub="The benchmark: they wrote the number (100) · deep pockets (85) · funded (65) · thin (30) · unknown (0). The sentence below is what decided it."
      >
        {data.pay_power?.band && (
          <div className="mb-4 flex flex-wrap items-center gap-x-4 gap-y-2">
            <span className={`tnum text-3xl font-semibold ${(data.pay_power.score ?? 0) >= 65 ? "" : "text-ink-3"}`}>
              {data.pay_power.score}
            </span>
            <div className="min-w-0">
              <p className="text-[13px] font-medium">{PP_BAND_LABEL[data.pay_power.band] ?? data.pay_power.band}</p>
              <p className="text-[12.5px] leading-relaxed text-ink-2">{data.pay_power.why}</p>
              {data.pay_power.per_head_usd_k ? (
                <p className="mt-0.5 text-[11.5px] text-ink-3">≈ ${data.pay_power.per_head_usd_k.toLocaleString()}k raised per person on the team</p>
              ) : null}
            </div>
          </div>
        )}
        <details className="mb-4 text-[12px] text-ink-2">
          <summary className="cursor-pointer select-none text-ink-3 hover:text-ink">How the score is decided</summary>
          <ul className="mt-2 space-y-1">
            {PP_BANDS.map(([band, score, rule]) => (
              <li key={band}><span className="tnum font-medium">{score}</span> <span className="font-medium">{band}</span> — {rule}</li>
            ))}
            <li className="text-ink-3">India needs the stated number to go above Thin. Hyped names and teams over 200 are out regardless.</li>
          </ul>
        </details>
        {data.pay_basis && PAY_BASIS_LABEL[data.pay_basis] && (
          <p className="mb-4 text-[12.5px] text-ink-2">
            <span className="font-medium text-ink">Can they pay? </span>{PAY_BASIS_LABEL[data.pay_basis]}
          </p>
        )}
        <dl className="grid gap-5 sm:grid-cols-3 [&>*]:min-w-0">
          <Evidence
            label="Full-time package"
            value={data.pay.ppo_lpa ? `₹${data.pay.ppo_lpa} LPA` : "Not stated"}
            quote={data.pay.ppo_evidence}
          />
          <Evidence
            label="Internship stipend"
            value={data.pay.stipend_inr_month ? `₹${data.pay.stipend_inr_month.toLocaleString()} / month` : "Not stated"}
            quote={data.pay.stipend_evidence}
          />
          <div>
            <dt className="text-[12px] text-ink-3">Funding</dt>
            <dd className="mt-1">
              {fund.stage || fund.amountUsdM || fund.announced ? (
                <FundingCell row={{ funding: data.funding, funding_round_label: data.funding_round_label, valuation_usd_m: data.valuation_usd_m }} />
              ) : (
                <span className="text-[15px] font-medium">Not stated</span>
              )}
            </dd>
            {data.funding.evidence && <Quote>{data.funding.evidence}</Quote>}
          </div>
        </dl>
        {data.underrated === false && data.hype_reason && (
          <p className="mt-4 rounded-md border border-line px-3 py-2 text-[12px] text-ink-2">{data.hype_reason}</p>
        )}
      </Section>

      {lastTask && (
        <p className="mt-4 text-[12px] text-ink-3">
          {lastTask.status === "running" ? <Loader2 size={12} className="mr-1 inline animate-spin" /> : null}
          {lastTask.name}: {lastTask.status}{lastTask.error ? ` — ${lastTask.error}` : ""}
        </p>
      )}
    </div>
  );
}

function HiringVerdict({ hiring }: { hiring: Detail["hiring"] }) {
  const map: Record<string, { icon: React.ReactNode; text: string; cls: string }> = {
    verified: { icon: <ShieldCheck size={15} />, text: "Proven on their own site", cls: "chip-solid" },
    role_missing: { icon: <ShieldQuestion size={15} />, text: "Hiring — but not this role", cls: "" },
    not_authorized: { icon: <ShieldAlert size={15} />, text: "Their site does not back it", cls: "chip-strike" },
    unreachable: { icon: <ShieldQuestion size={15} />, text: "Could not reach their site", cls: "" },
  };
  const v = map[hiring.status ?? ""] ?? { icon: <ShieldQuestion size={15} />, text: "Not checked yet", cls: "" };
  return <div className={`chip !h-auto !py-1.5 ${v.cls}`}>{v.icon} {v.text}</div>;
}

function Section({
  title, sub, action, children,
}: { title: string; sub?: string; action?: React.ReactNode; children: React.ReactNode }) {
  return (
    <section data-anim="sec" className="mt-6 plate px-4 py-3.5">
      <div className="flex items-start gap-3">
        <div className="min-w-0">
          <h2 className="text-sm font-semibold">{title}</h2>
          {sub && <p className="mt-1 text-xs leading-relaxed text-ink-3">{sub}</p>}
        </div>
        {action && <div className="ml-auto shrink-0">{action}</div>}
      </div>
      <div className="mt-4">{children}</div>
    </section>
  );
}

function Fact({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <div className="bg-surface px-3 py-2.5">
      <dt className="marginal">{label}</dt>
      <dd className="tnum mt-1 text-[14px] font-medium">{children}</dd>
    </div>
  );
}

function Evidence({ label, value, quote }: { label: string; value: string; quote: string | null }) {
  return (
    <div>
      <dt className="text-[12px] text-ink-3">{label}</dt>
      <dd className="tnum mt-1 text-[15px] font-medium">{value}</dd>
      {quote && <Quote>{quote}</Quote>}
    </div>
  );
}

/** Every number on this page can be traced to a sentence someone actually wrote. */
function Quote({ children }: { children: React.ReactNode }) {
  return (
    <p className="mt-2 border-l-2 border-line pl-3 text-[12px] leading-relaxed text-ink-3 italic [overflow-wrap:anywhere]">{children}</p>
  );
}

function OutLink({ href, icon, children }: { href: string; icon: React.ReactNode; children: React.ReactNode }) {
  return (
    <a
      href={href}
      target="_blank"
      rel="noreferrer"
      className="inline-flex h-8 cursor-pointer items-center gap-1.5 rounded-md border border-line px-3
        text-[12px] transition-colors hover:bg-surface-2"
    >
      {icon} {children}
    </a>
  );
}

function ActionButton({ busy, onClick, children }: { busy: boolean; onClick: () => void; children: React.ReactNode }) {
  return (
    <button
      onClick={onClick}
      disabled={busy}
      className="inline-flex h-8 cursor-pointer items-center gap-1.5 rounded-md border border-line bg-surface px-3
        text-[12px] font-medium transition-colors hover:bg-surface-2 disabled:cursor-wait disabled:opacity-60"
    >
      {busy ? <Loader2 size={13} className="animate-spin" /> : null}
      {children}
    </button>
  );
}


/* 2026-10-26, Tejmul: once the day's mails to a company have gone, its page says so in the
   corner — waiting for a reply, or answered — and a company picked as a send day's target
   says which day. Times arrive in UTC without a zone. */
function OutreachCorner({ o }: { o: NonNullable<Detail["outreach"]> }) {
  const day = (iso: string) => new Date(iso.length === 10 ? `${iso}T00:00:00` : `${iso}Z`)
    .toLocaleDateString("en-IN", { weekday: "short", day: "numeric", month: "short" });
  let text: string | null = null;
  if (o.replied > 0) text = `Replied · ${o.replied} of ${o.sent}`;
  else if (o.sent > 0) text = `Waiting for reply · ${o.sent} sent${o.last_sent_at ? `, last ${day(o.last_sent_at)}` : ""}`;
  else if (o.target_day) text = `Target for ${day(o.target_day)}${o.approved ? ` · ${o.approved} approved` : ""}`;
  if (!text) return null;
  return (
    <span className={`chip ml-auto ${o.replied > 0 ? "chip-solid" : ""}`} title="Cold mail to this company">
      {text}
    </span>
  );
}
