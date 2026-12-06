"use client";

/*  Opportunities (master brief P8, 2026-12-06): companies by the pay-first company score (P7,
 *  jobhunter/company_score.py), best first. Pay large — the best open role's pay in US dollars,
 *  or "not stated" — then the score and what it is made of, and the tags.
 *
 *      company_score = 100 × (0.60·P' + 0.25·C' + 0.15·R') × G × F
 *
 *  P pay, C conversion, R remote-from-India, each 0–1, each pulled toward a prior by how much
 *  evidence it had (k); G a gate (0 when there is no open fresher engineering role, or the
 *  "company" is a job board), F a small bonus for a recent raise. GET /api/opportunities.
 */

import Link from "next/link";
import { useMemo, useState } from "react";
import { ExternalLink, RefreshCw } from "lucide-react";
import { useApi, type Opportunity, type OpportunitiesPayload } from "@/lib/api";
import { PageHead } from "@/components/shell";
import { ErrorNote, Loading } from "@/components/ui/primitives";
import { ELIGIBILITY_LABEL, PayBig, usdRange } from "@/components/p8";

const LIMITS = [25, 50, 100, 200];
const PARTS: { key: "P" | "C" | "R"; k: "kP" | "kC" | "kR"; label: string; weight: number; ramp: string }[] = [
  { key: "P", k: "kP", label: "Pay", weight: 0.6, ramp: "var(--data-1)" },
  { key: "C", k: "kC", label: "Conversion", weight: 0.25, ramp: "var(--data-2)" },
  { key: "R", k: "kR", label: "Remote from India", weight: 0.15, ramp: "var(--data-3)" },
];

export default function OpportunitiesPage() {
  const [limit, setLimit] = useState(50);
  const [q, setQ] = useState("");
  const [tag, setTag] = useState<string | null>(null);
  const { data, error, status, loading, reload } = useApi<OpportunitiesPayload>(`/api/opportunities?limit=${limit}&min_score=0`);

  const tags = useMemo(() => {
    const m = new Map<string, number>();
    for (const c of data?.companies ?? []) for (const t of c.tags) m.set(t, (m.get(t) ?? 0) + 1);
    return [...m.entries()].sort((a, b) => b[1] - a[1]);
  }, [data]);
  const rows = useMemo(() => {
    const needle = q.trim().toLowerCase();
    return (data?.companies ?? []).filter((c) => (!tag || c.tags.includes(tag)) && (!needle || c.name.toLowerCase().includes(needle)
      || (c.best_role?.title ?? "").toLowerCase().includes(needle)));
  }, [data, q, tag]);

  const head = (
    <PageHead
      title="Opportunities"
      description="Companies by the pay-first score, best first: the best open role's pay, what the score is made of, and why."
      action={
        <button type="button" onClick={() => void reload()} disabled={loading} className="inline-flex h-9 cursor-pointer items-center gap-1.5 rounded-lg border border-line px-3 text-[12.5px] text-ink-2 hover:text-ink disabled:opacity-50">
          <RefreshCw size={13} className={loading ? "animate-spin" : ""} /> Refresh
        </button>
      }
    />
  );

  if (status === 404) {
    return (
      <>
        {head}
        <div className="plate px-6 py-14 text-center">
          <p className="text-[14px] font-medium">This server does not report opportunities yet</p>
          <p className="mx-auto mt-2 max-w-[54ch] text-[12.5px] text-ink-3">It will appear once the API is restarted on the new code.</p>
        </div>
      </>
    );
  }
  if (error && !data) return <>{head}<div className="plate"><ErrorNote message={error} onRetry={reload} /></div></>;
  if (!data) return <>{head}<div className="plate"><Loading label="Ranking companies" rows={8} /></div></>;

  return (
    <div className="flex flex-col gap-4">
      {head}

      <section className="plate flex flex-wrap items-center gap-2 px-4 py-2.5">
        <input
          value={q}
          onChange={(e) => setQ(e.target.value)}
          placeholder="Find a company or role"
          aria-label="Find a company or role"
          className="h-8 w-56 rounded-md border border-line bg-surface px-2.5 text-[12.5px] outline-none placeholder:text-ink-3 focus:border-line-strong"
        />
        <div role="group" aria-label="Filter by tag" className="flex flex-wrap gap-1">
          <button type="button" onClick={() => setTag(null)} aria-pressed={tag === null}
            className={`h-7 cursor-pointer rounded-md px-2.5 text-[12px] ${tag === null ? "bg-surface-2 font-medium text-ink" : "text-ink-2 hover:text-ink"}`}>
            All {data.companies.length}
          </button>
          {tags.map(([t, count]) => (
            <button key={t} type="button" onClick={() => setTag(tag === t ? null : t)} aria-pressed={tag === t}
              className={`h-7 cursor-pointer rounded-md px-2.5 text-[12px] ${tag === t ? "bg-surface-2 font-medium text-ink" : "text-ink-2 hover:text-ink"}`}>
              {t} {count}
            </button>
          ))}
        </div>
        <label className="ml-auto flex items-center gap-2 text-[12px] text-ink-3">
          Show
          <select value={limit} onChange={(e) => setLimit(Number(e.target.value))} className="h-7 rounded-md border border-line bg-surface px-2 text-[12px] text-ink">
            {LIMITS.map((l) => <option key={l} value={l}>top {l}</option>)}
          </select>
        </label>
      </section>

      {rows.length ? (
        <ol className="flex flex-col gap-3">
          {rows.map((c) => <Row key={c.id} c={c} rank={data.companies.indexOf(c) + 1} />)}
        </ol>
      ) : (
        <div className="plate px-6 py-10 text-center text-[12.5px] text-ink-3">
          {data.companies.length ? "No company matches this filter." : "No company has a score above 0 yet. The score is computed by the tick's recompute step."}
        </div>
      )}

      <p className="text-[11.5px] leading-relaxed text-ink-3">
        Score = 100 × (0.60 · pay + 0.25 · conversion + 0.15 · remote) × gate × freshness. Each part is 0 to 1; with little
        evidence (a low &ldquo;evidence&rdquo; figure) it is pulled toward a prior, so a company with no pay data is neither
        top nor bottom. Pay is US dollars a year; &ldquo;inferred&rdquo; means it was not on the posting. Scoring version{" "}
        <code>{data.version}</code>.
      </p>
    </div>
  );
}

function Row({ c, rank }: { c: Opportunity; rank: number }) {
  const r = c.best_role;
  const why = c.why ?? {};
  const payWhy = typeof why.pay === "object" && why.pay ? why.pay : null;
  const conv = (why.conversion ?? {}) as Record<string, unknown>;
  const host = c.website ? c.website.replace(/^https?:\/\//, "").replace(/\/.*$/, "") : null;

  return (
    <li className="plate grid gap-4 px-4 py-4 lg:grid-cols-[minmax(0,1.1fr)_minmax(0,1fr)_minmax(0,1fr)]">
      {/* who, and the tags */}
      <div className="min-w-0">
        <p className="text-[11.5px] text-ink-3"><span className="tnum">#{rank}</span>{host ? ` · ${host}` : ""}</p>
        <Link href={`/companies/${c.id}`} className="text-[15px] font-semibold hover:underline">{c.name}</Link>
        <div className="mt-2 flex flex-wrap gap-1.5">
          {c.tags.map((t) => <span key={t} className={`chip ${t.startsWith("upside") ? "chip-solid" : ""}`}>{t}</span>)}
          {c.not_employer ? <span className="chip chip-strike" title={c.not_employer}>not an employer</span> : null}
        </div>
        {c.not_employer ? <p className="mt-1.5 text-[11.5px] text-ink-3">{c.not_employer}</p> : null}
        {why.gate ? <p className="mt-1.5 text-[11.5px] text-ink-3">Gate: {why.gate}</p> : null}
      </div>

      {/* pay, large, and the role it comes from */}
      <div className="min-w-0">
        {r ? (
          <>
            <PayBig min={r.pay_min_usd} max={r.pay_max_usd} source={r.pay_source} upside={c.tags.some((t) => t.startsWith("upside"))} />
            <p className="mt-2 text-[12.5px] font-medium leading-snug">
              {r.url ? (
                <a href={r.url} target="_blank" rel="noopener noreferrer" className="inline-flex items-start gap-1 hover:underline">
                  {r.title} <ExternalLink size={11} className="mt-1 shrink-0 text-ink-3" />
                </a>
              ) : r.title}
            </p>
            <p className="mt-0.5 truncate text-[11.5px] text-ink-3" title={r.location ?? undefined}>{r.location ?? "location not stated"}</p>
            {r.remote_policy ? (
              <p className="mt-1 text-[11.5px] text-ink-2" title={r.remote_policy_why ?? undefined}>
                {ELIGIBILITY_LABEL[r.remote_policy] ?? r.remote_policy}
                {r.remote_policy_why ? <span className="text-ink-3"> · &ldquo;{r.remote_policy_why.slice(0, 90)}{r.remote_policy_why.length > 90 ? "…" : ""}&rdquo;</span> : null}
              </p>
            ) : null}
          </>
        ) : (
          <>
            <PayBig min={null} max={null} />
            <p className="mt-2 text-[12px] text-ink-3">No open role on record.</p>
          </>
        )}
        {payWhy?.usd ? (
          <p className="mt-1 text-[11px] text-ink-3">
            Scored on {usdRange(payWhy.usd, payWhy.usd)}{payWhy.k != null ? ` · evidence ${payWhy.k}` : ""}
          </p>
        ) : null}
      </div>

      {/* the score and its parts */}
      <div className="min-w-0">
        <div className="flex items-baseline justify-between gap-3">
          <span className="marginal">Score</span>
          <span className="tnum text-[26px] leading-none font-medium tracking-[-0.02em]">{c.score != null ? c.score.toFixed(1) : "—"}</span>
        </div>
        <ul className="mt-2 flex flex-col gap-1.5">
          {PARTS.map((p) => {
            const v = c.parts?.[p.key];
            const k = c.parts?.[p.k];
            return (
              <li key={p.key}>
                <div className="flex items-baseline justify-between gap-2 text-[11.5px]">
                  <span className="text-ink-2">{p.label} <span className="text-ink-3">× {p.weight.toFixed(2)}</span></span>
                  <span className="tnum text-ink">
                    {v == null ? "—" : v.toFixed(2)}
                    <span className="ml-1.5 text-ink-3">evidence {k == null ? "—" : k.toFixed(1)}</span>
                  </span>
                </div>
                <span className="bar-track mt-0.5 block h-[7px] w-full" aria-hidden>
                  <span className="bar-mark block h-full" style={{ width: `${Math.max(0, Math.min(1, v ?? 0)) * 100}%`, background: p.ramp }} />
                </span>
              </li>
            );
          })}
        </ul>
        <p className="tnum mt-2 text-[11.5px] text-ink-2">
          × gate {c.parts?.G == null ? "—" : c.parts.G.toFixed(2)} × freshness {c.parts?.F == null ? "—" : c.parts.F.toFixed(2)}
        </p>
        <Conversion conv={conv} />
      </div>
    </li>
  );
}

function Conversion({ conv }: { conv: Record<string, unknown> }) {
  const lines: string[] = [];
  if (typeof conv.fresher_roles_open === "number") lines.push(`${conv.fresher_roles_open} fresher role${conv.fresher_roles_open === 1 ? "" : "s"} open`);
  if (conv.intern_program) lines.push("intern program");
  if (typeof conv.hiring_velocity === "number") lines.push(`hiring velocity ${conv.hiring_velocity}`);
  if (typeof conv.raise_recency_days === "number") lines.push(`raised ${conv.raise_recency_days} days ago`);
  if (typeof conv.conversion_tag === "string" && conv.conversion_tag) lines.push(`“${conv.conversion_tag}”`);
  if (!lines.length) return null;
  return <p className="mt-1 text-[11px] leading-relaxed text-ink-3">Conversion: {lines.join(" · ")}</p>;
}
