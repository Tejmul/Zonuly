"use client";

/*  Scrapers (master brief P8, 2026-12-06): every source that reports through scrape_run, one row
 *  each — its green / amber / red verdict and why, the last run, new items in 24 h and 7 days,
 *  unique companies in 7 days, errors, and a 14-day sparkline of new items. Worst first. A row
 *  opens to its last week of runs, with the first errors of each (GET /api/runs).
 *
 *  The verdicts are health.py's (config `health:`); this page decides nothing. The field-fill
 *  audit that used to be "Scraping health" is still at /health, under More.
 */

import Link from "next/link";
import { Fragment, useMemo, useState } from "react";
import { ChevronDown, ChevronRight, RefreshCw } from "lucide-react";
import { useApi, type RunsPayload, type SourceHealth, type SourcesHealth } from "@/lib/api";
import { relTime } from "@/lib/utils";
import { PageHead } from "@/components/shell";
import { Spark, Stat } from "@/components/charts";
import { ErrorNote, Loading } from "@/components/ui/primitives";
import { VERDICT_ORDER, VerdictPill } from "@/components/p8";

const nf = new Intl.NumberFormat("en-US");
const n = (v: number | null | undefined) => (v === null || v === undefined ? "—" : nf.format(v));
const FILTERS = ["all", "red", "amber", "green", "grey"] as const;
type Filter = (typeof FILTERS)[number];

export default function ScrapersPage() {
  const { data, error, status, loading, reload } = useApi<SourcesHealth>("/api/sources/health");
  const [filter, setFilter] = useState<Filter>("all");
  const [kind, setKind] = useState<string>("all");
  const [open, setOpen] = useState<string | null>(null);

  const kinds = useMemo(() => Array.from(new Set((data?.sources ?? []).map((s) => s.kind))).sort(), [data]);
  const rows = useMemo(() => {
    const all = (data?.sources ?? []).filter((s) => (filter === "all" || s.status === filter) && (kind === "all" || s.kind === kind));
    return [...all].sort((a, b) => (VERDICT_ORDER[a.status] ?? 9) - (VERDICT_ORDER[b.status] ?? 9) || a.source.localeCompare(b.source));
  }, [data, filter, kind]);

  const head = (
    <PageHead
      title="Scrapers"
      description="Every source, worst first: its verdict and why, the last run, what it found, and its errors. Open a row for its runs."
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
          <p className="text-[14px] font-medium">This server does not report source health yet</p>
          <p className="mx-auto mt-2 max-w-[54ch] text-[12.5px] text-ink-3">It will appear once the API is restarted on the new code.</p>
        </div>
      </>
    );
  }
  if (error && !data) return <>{head}<div className="plate"><ErrorNote message={error} onRetry={reload} /></div></>;
  if (!data) return <>{head}<div className="plate"><Loading label="Reading every source" rows={10} /></div></>;

  const c = data.counts ?? { red: 0, amber: 0, green: 0, grey: 0 };
  const total = data.sources.length;
  const new24 = data.sources.reduce((a, s) => a + (s.new_24h ?? 0), 0);
  const runs7 = data.sources.reduce((a, s) => a + (s.runs_7d ?? 0), 0);
  const err7 = data.sources.reduce((a, s) => a + (s.errors_7d ?? 0), 0);

  return (
    <div className="flex flex-col gap-4">
      {head}

      <section className="plate">
        <div className="grid grid-cols-2 divide-line sm:grid-cols-5 sm:divide-x">
          <div className="p-4">
            <p className="marginal">Overall</p>
            <div className="mt-2"><VerdictPill status={data.overall} /></div>
            <p className="mt-1.5 text-[11.5px] text-ink-3">checked {relTime(data.at)}</p>
          </div>
          <Stat label="Red" value={c.red} hint={`of ${nf.format(total)} sources`} />
          <Stat label="Amber" value={c.amber} />
          <Stat label="New items, 24 h" value={new24} hero />
          <Stat label="Runs, 7 days" value={runs7} hint={`${nf.format(err7)} with errors`} />
        </div>
        {data.pipeline?.length ? (
          <ul className="flex flex-wrap gap-x-5 gap-y-1.5 border-t border-line px-4 py-2.5 text-[12px]">
            {data.pipeline.map((p) => (
              <li key={p.key} className="flex items-center gap-2">
                <VerdictPill status={p.status} />
                <span className="text-ink-2">{p.title}</span>
                {p.fix ? <span className="text-ink-3">· {p.fix}</span> : null}
              </li>
            ))}
          </ul>
        ) : null}
      </section>

      <section className="plate">
        <div className="flex flex-wrap items-center gap-2 border-b border-line px-4 py-2.5">
          <div role="group" aria-label="Filter by verdict" className="flex flex-wrap gap-1">
            {FILTERS.map((f) => (
              <button
                key={f}
                type="button"
                onClick={() => setFilter(f)}
                aria-pressed={filter === f}
                className={`h-7 cursor-pointer rounded-md px-2.5 text-[12px] ${filter === f ? "bg-surface-2 font-medium text-ink" : "text-ink-2 hover:text-ink"}`}
              >
                {f === "all" ? `All ${total}` : f === "grey" ? `Not reported ${c.grey}` : `${f[0].toUpperCase()}${f.slice(1)} ${c[f]}`}
              </button>
            ))}
          </div>
          {kinds.length > 1 ? (
            <label className="ml-auto flex items-center gap-2 text-[12px] text-ink-3">
              Kind
              <select value={kind} onChange={(e) => setKind(e.target.value)} className="h-7 rounded-md border border-line bg-surface px-2 text-[12px] text-ink">
                <option value="all">all</option>
                {kinds.map((k) => <option key={k} value={k}>{k}</option>)}
              </select>
            </label>
          ) : null}
        </div>
        <div className="overflow-x-auto">
          <table className="w-full min-w-[980px] text-[12.5px]">
            <thead>
              <tr className="border-b border-line text-left text-[11px] tracking-wide text-ink-3 uppercase">
                <th className="px-4 py-2 font-medium">Source</th>
                <th className="px-2 py-2 font-medium">Status</th>
                <th className="px-2 py-2 font-medium">Last run</th>
                <th className="px-2 py-2 text-right font-medium">New 24 h</th>
                <th className="px-2 py-2 text-right font-medium">New 7 d</th>
                <th className="px-2 py-2 text-right font-medium">Unique cos 7 d</th>
                <th className="px-2 py-2 text-right font-medium">Errors 7 d</th>
                <th className="px-4 py-2 font-medium">New items, 14 days</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-line">
              {rows.map((s) => (
                <Fragment key={s.source}>
                  <SourceRow s={s} open={open === s.source} onToggle={() => setOpen(open === s.source ? null : s.source)} />
                  {open === s.source ? (
                    <tr>
                      <td colSpan={8} className="bg-surface-2/40 px-4 py-3"><Runs source={s.source} /></td>
                    </tr>
                  ) : null}
                </Fragment>
              ))}
            </tbody>
          </table>
        </div>
        {!rows.length ? <p className="px-4 py-6 text-[12.5px] text-ink-3">No source matches this filter.</p> : null}
      </section>

      <p className="text-[11.5px] text-ink-3">
        Verdicts come from <code>jobhunter/health.py</code> (config <code>health:</code>). How full each company field is, and what
        the guardrails refused, is the hourly audit at{" "}
        <Link href="/health" className="underline decoration-line underline-offset-2 hover:text-ink">Scraping health</Link>.
      </p>
    </div>
  );
}

function SourceRow({ s, open, onToggle }: { s: SourceHealth; open: boolean; onToggle: () => void }) {
  const series = s.new_items_14d ?? [];
  const errRate = s.error_rate ?? null;
  return (
    <tr className="align-top">
      <td className="px-4 py-2">
        <button type="button" onClick={onToggle} aria-expanded={open} className="flex cursor-pointer items-start gap-1.5 text-left">
          {open ? <ChevronDown size={14} className="mt-0.5 shrink-0 text-ink-3" /> : <ChevronRight size={14} className="mt-0.5 shrink-0 text-ink-3" />}
          <span>
            <span className="tnum block font-medium">{s.source}</span>
            <span className="block text-[11px] text-ink-3">{s.kind}{s.expected_every_h ? ` · every ${fmtHours(s.expected_every_h)}` : ""}</span>
          </span>
        </button>
      </td>
      <td className="max-w-[22rem] px-2 py-2">
        <VerdictPill status={s.status} />
        {s.reasons?.length ? <p className="mt-1 text-[11.5px] text-ink-2">{s.reasons.join(" · ")}</p> : null}
        {s.fix && s.status !== "green" ? <p className="mt-0.5 text-[11px] text-ink-3">What to do: {s.fix}</p> : null}
      </td>
      <td className="px-2 py-2 whitespace-nowrap">
        <span className="block">{relTime(s.last_started_at)}</span>
        <span className="block text-[11px] text-ink-3">{s.last_status ?? "never ran"}{s.avg_duration_s ? ` · ~${fmtSecs(s.avg_duration_s)}` : ""}</span>
      </td>
      <td className="tnum px-2 py-2 text-right">{n(s.new_24h)}</td>
      <td className="tnum px-2 py-2 text-right">{n(s.new_items_7d)}</td>
      <td className="tnum px-2 py-2 text-right">{n(s.unique_companies_7d)}</td>
      <td className="tnum px-2 py-2 text-right">
        {n(s.errors_7d)}
        <span className="block text-[11px] text-ink-3">
          {s.runs_7d ? `of ${nf.format(s.runs_7d)} runs` : "no runs"}{errRate ? ` · ${(errRate * 100).toFixed(0)}%` : ""}
        </span>
      </td>
      <td className="px-4 py-2">
        <Spark
          values={series.map((d) => d.new)}
          labels={series.map((d) => d.day)}
          ariaLabel={`${s.source}: new items per day for 14 days, ${series.map((d) => d.new).join(", ")}`}
        />
      </td>
    </tr>
  );
}

function Runs({ source }: { source: string }) {
  const { data, error } = useApi<RunsPayload>(`/api/runs?source=${encodeURIComponent(source)}&since_hours=168&limit=20`);
  if (error && !data) return <p className="text-[12px] text-ink-3">Could not read its runs: {error}</p>;
  if (!data) return <p className="text-[12px] text-ink-3">Reading its runs…</p>;
  if (!data.runs.length) return <p className="text-[12px] text-ink-3">No run in the last 7 days.</p>;
  return (
    <div className="overflow-x-auto">
      <p className="mb-2 text-[11.5px] text-ink-3">The last {data.runs.length} run{data.runs.length === 1 ? "" : "s"} in 7 days, newest first.</p>
      <table className="w-full text-[12px]">
        <thead>
          <tr className="text-left text-[10.5px] tracking-wide text-ink-3 uppercase">
            <th className="py-1 pr-3 font-medium">Started</th>
            <th className="py-1 pr-3 font-medium">Status</th>
            <th className="py-1 pr-3 text-right font-medium">Took</th>
            <th className="py-1 pr-3 text-right font-medium">Fetched</th>
            <th className="py-1 pr-3 text-right font-medium">New</th>
            <th className="py-1 pr-3 text-right font-medium">Updated</th>
            <th className="py-1 pr-3 text-right font-medium">Cos</th>
            <th className="py-1 pr-3 text-right font-medium">Errors</th>
            <th className="py-1 font-medium">First errors</th>
          </tr>
        </thead>
        <tbody className="divide-y divide-line">
          {data.runs.map((r) => {
            const sample = Array.isArray(r.error_sample) ? r.error_sample.join(" · ") : r.error_sample;
            return (
              <tr key={r.id}>
                <td className="py-1 pr-3 whitespace-nowrap" title={r.started_at ?? undefined}>{relTime(r.started_at)}</td>
                <td className="py-1 pr-3">{r.status}</td>
                <td className="tnum py-1 pr-3 text-right">{r.duration_s != null ? fmtSecs(r.duration_s) : "—"}</td>
                <td className="tnum py-1 pr-3 text-right">{nf.format(r.fetched)}</td>
                <td className="tnum py-1 pr-3 text-right">{nf.format(r.new_items)}</td>
                <td className="tnum py-1 pr-3 text-right">{nf.format(r.updated_items)}</td>
                <td className="tnum py-1 pr-3 text-right">{nf.format(r.unique_admitted_companies)}</td>
                <td className="tnum py-1 pr-3 text-right">{nf.format(r.errors)}</td>
                <td className="max-w-[28rem] py-1 text-ink-3"><span className="block truncate" title={sample ?? undefined}>{sample || "—"}</span></td>
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}

function fmtHours(h: number) {
  if (h < 1) return `${Math.round(h * 60)} min`;
  if (h < 48) return `${Math.round(h)} h`;
  return `${Math.round(h / 24)} d`;
}

function fmtSecs(s: number) {
  if (s < 60) return `${Math.round(s)}s`;
  if (s < 3600) return `${Math.round(s / 60)}m`;
  return `${(s / 3600).toFixed(1)}h`;
}
