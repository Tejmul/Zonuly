"use client";

/*  Pieces shared by the P8 pages (master brief 2026-12): Today, Scrapers, Funnel, Opportunities
 *  and Apply. Pay in US dollars, the green / amber / red word, the eligibility tag with its
 *  evidence, and one role card with the Apply page's three buttons.
 *
 *  The buttons are the only writes on these pages. On the public instance they are not offered
 *  (components/access.tsx); the API refuses them there anyway (403).
 */

import Link from "next/link";
import { useCallback, useState } from "react";
import { ExternalLink } from "lucide-react";
import { api, type ApplyCard, type Verdict } from "@/lib/api";
import { useAccess } from "@/components/access";

/* ------------------------------------------------------------------ money */

const k = (usd: number) => (usd >= 1000 ? `$${Math.round(usd / 1000)}k` : `$${Math.round(usd)}`);

/** "$60k–$90k", "$75k", "from $60k", "up to $90k", or null when nothing is stated. */
export function usdRange(min?: number | null, max?: number | null): string | null {
  if (min == null && max == null) return null;
  if (min == null) return `up to ${k(max!)}`;
  if (max == null) return `from ${k(min)}`;
  const lo = Math.min(min, max), hi = Math.max(min, max);
  return k(lo) === k(hi) ? k(lo) : `${k(lo)}–${k(hi)}`;
}

/** Pay, large: the figure (or "not stated"), and "(inferred)" when it was not on the posting. */
export function PayBig({
  min, max, source, text, upside, size = "lg",
}: {
  min?: number | null; max?: number | null; source?: string | null;
  /** a pre-formatted figure from the API, used when min/max are both null */
  text?: string | null; upside?: boolean; size?: "lg" | "md";
}) {
  const figure = usdRange(min, max) ?? (text && text !== "not stated" ? text : null);
  return (
    <div className="min-w-0">
      <p className={`tnum leading-none font-medium tracking-[-0.02em] ${size === "lg" ? "text-[26px]" : "text-[19px]"} ${figure ? "text-ink" : "text-ink-3"}`}>
        {figure ?? "not stated"}
      </p>
      <p className="mt-1 text-[11px] text-ink-3">
        {figure ? (source === "inferred" ? "a year · inferred, not on the posting" : "a year · stated on the posting") : "the posting gives no pay"}
        {upside ? " · $100k+ upside" : ""}
      </p>
    </div>
  );
}

/* ------------------------------------------------------------------ verdicts */

const VERDICT_CLASS: Record<Verdict, string> = {
  // black and white: the loudest fill is the worst state, the word always present
  red: "pill pill-good",
  amber: "pill pill-warn",
  green: "pill pill-note",
  grey: "pill pill-muted",
};
const VERDICT_WORD: Record<Verdict, string> = { red: "red", amber: "amber", green: "green", grey: "not reported" };
export const VERDICT_ORDER: Record<string, number> = { red: 0, amber: 1, grey: 2, green: 3 };

export function VerdictPill({ status }: { status: string | null | undefined }) {
  const s = (status ?? "grey") as Verdict;
  return <span className={VERDICT_CLASS[s] ?? "pill pill-muted"}>{VERDICT_WORD[s] ?? status}</span>;
}

/* ------------------------------------------------------------------ eligibility */

export const ELIGIBILITY_LABEL: Record<string, string> = {
  india_explicit: "Hires in India",
  worldwide: "Hires worldwide",
  timezone_band: "Timezone band",
  unknown: "Eligibility unclear",
  region_locked: "Region-locked",
  visa_route: "Visa route",
};

export function EligibilityTag({ label, why }: { label: string | null | undefined; why?: string | null }) {
  const l = label ?? "unknown";
  return (
    <div className="min-w-0">
      <span className={`chip ${l === "india_explicit" || l === "worldwide" ? "chip-solid" : l === "region_locked" ? "chip-strike" : ""}`}>
        {ELIGIBILITY_LABEL[l] ?? l}
      </span>
      {why ? <p className="mt-1 truncate text-[11.5px] text-ink-3" title={why}>&ldquo;{why}&rdquo;</p> : null}
    </div>
  );
}

/* ------------------------------------------------------------------ dates */

export function postedLine(c: Pick<ApplyCard, "posted_at" | "posted_days">): string {
  if (!c.posted_at) return "posting date not given";
  const d = new Date(c.posted_at);
  const date = Number.isNaN(d.getTime()) ? c.posted_at.slice(0, 10) : d.toLocaleDateString("en-GB", { day: "numeric", month: "short" });
  if (c.posted_days == null) return `posted ${date}`;
  return `posted ${date} · ${c.posted_days === 0 ? "today" : `${c.posted_days}d ago`}`;
}

export const STATUS_WORD: Record<string, string> = {
  suggested: "to do",
  applied: "applied",
  skipped: "skipped",
  not_eligible: "not eligible",
  referral_requested: "referral asked",
  replied: "replied",
  interview: "interview",
  offer: "offer",
  rejected: "rejected",
  closed: "closed",
};

/* ------------------------------------------------------------------ marking */

export type Mark = "applied" | "skipped" | "not_eligible";
const MARKS: { status: Mark; label: string }[] = [
  { status: "applied", label: "Applied" },
  { status: "skipped", label: "Skip" },
  { status: "not_eligible", label: "Not eligible" },
];

/** POST /api/apply/{id}: the card the API returns replaces the one on screen. */
export function useApplyMarks(onChanged?: () => void) {
  const [updated, setUpdated] = useState<Record<number, ApplyCard>>({});
  const [busy, setBusy] = useState<number | null>(null);
  const [error, setError] = useState<string | null>(null);
  const mark = useCallback(async (id: number, status: Mark) => {
    setBusy(id);
    setError(null);
    try {
      const card = await api.post<ApplyCard>(`/api/apply/${id}`, { status });
      setUpdated((u) => ({ ...u, [id]: card }));
      onChanged?.();
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(null);
    }
  }, [onChanged]);
  const view = useCallback((c: ApplyCard) => updated[c.id] ?? c, [updated]);
  return { mark, busy, error, view };
}

/* ------------------------------------------------------------------ the card */

export function RoleCard({
  card: c,
  compact = false,
  busy = false,
  onMark,
}: {
  card: ApplyCard;
  compact?: boolean;
  busy?: boolean;
  onMark?: (status: Mark) => void;
}) {
  const { publicInstance } = useAccess();
  const linkNote = c.apply_url_status === null || c.apply_url_status === undefined
    ? null
    : c.apply_url_status === 0
      ? "link not checked (the site refuses automated checks)"
      : c.apply_url_status >= 400
        ? `link answered ${c.apply_url_status}`
        : null;

  return (
    <article className={`plate flex flex-col gap-3 ${compact ? "px-3.5 py-3" : "px-4 py-4"}`}>
      <header className="flex items-start justify-between gap-3">
        <div className="min-w-0">
          <p className="text-[11.5px] text-ink-3">
            {c.rank != null ? <span className="tnum mr-1.5">#{c.rank}</span> : null}
            {c.company_id ? (
              <Link href={`/companies/${c.company_id}`} className="font-medium text-ink-2 hover:text-ink hover:underline">
                {c.company ?? "Unknown company"}
              </Link>
            ) : (
              <span className="font-medium text-ink-2">{c.company ?? "Unknown company"}</span>
            )}
          </p>
          <h3 className={`mt-0.5 font-semibold leading-snug text-ink ${compact ? "text-[13.5px]" : "text-[15px]"}`}>
            {c.role ?? "Role no longer listed"}
          </h3>
          {c.location ? <p className="mt-0.5 truncate text-[11.5px] text-ink-3" title={c.location}>{c.location}</p> : null}
        </div>
        <span className={`chip shrink-0 ${c.status === "applied" ? "chip-solid" : ""}`}>
          {c.closed && c.status !== "closed" ? "closed" : STATUS_WORD[c.status] ?? c.status}
        </span>
      </header>

      <div className={`grid gap-3 ${compact ? "grid-cols-1" : "sm:grid-cols-[minmax(0,10rem)_minmax(0,1fr)]"}`}>
        <PayBig min={c.pay_min_usd} max={c.pay_max_usd} source={c.pay_source} text={c.pay} upside={c.upside} size={compact ? "md" : "lg"} />
        <EligibilityTag label={c.eligibility} why={c.eligibility_why} />
      </div>

      <p className="text-[12px] leading-relaxed text-ink-2">
        {c.reason ?? "No reason recorded"}
        <span className="text-ink-3"> · {postedLine(c)}</span>
      </p>

      <footer className="flex flex-wrap items-center gap-2">
        {c.apply_url ? (
          <a href={c.apply_url} target="_blank" rel="noopener noreferrer" className="btn-ink h-8 px-3 text-[12.5px]">
            Apply here <ExternalLink size={12} />
          </a>
        ) : (
          <span className="text-[12px] text-ink-3">No apply link</span>
        )}
        {!publicInstance && onMark
          ? MARKS.map((m) => (
              <button
                key={m.status}
                type="button"
                disabled={busy || c.status === m.status}
                onClick={() => onMark(m.status)}
                className={`h-8 cursor-pointer rounded-lg border px-3 text-[12.5px] font-medium transition-colors disabled:cursor-default disabled:opacity-50 ${
                  c.status === m.status ? "border-ink bg-surface-2 text-ink" : "border-line text-ink-2 hover:border-line-strong hover:text-ink"
                }`}
                aria-pressed={c.status === m.status}
              >
                {m.label}
              </button>
            ))
          : null}
        {linkNote ? <span className="text-[11px] text-ink-3">{linkNote}</span> : null}
        {c.closed ? <span className="text-[11px] text-ink-3">the board no longer lists this role</span> : null}
      </footer>

      {!compact && (c.applied_at || c.people_queued_at) ? (
        <p className="text-[11px] text-ink-3">
          {c.applied_at ? `Applied ${c.applied_at.slice(0, 10)}. ` : ""}
          {c.people_done_at ? "People search done." : c.people_queued_at ? "People search queued (free channels only)." : ""}
        </p>
      ) : null}
    </article>
  );
}
