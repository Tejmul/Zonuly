"use client";

/*  Funnel (master brief P8, 2026-12-06): discovered → live board → open engineering role →
 *  fresher → India-eligible → pay ok → has contact → in CSV → applied → referral asked, as nested
 *  company counts (metrics.funnel, GET /api/funnel). The steps are drawn as the API sends them,
 *  by label, so a renamed or added step needs no change here. A step whose definition is still
 *  provisional says so under its bar, in the API's own words.
 */

import { RefreshCw } from "lucide-react";
import { useApi, type FunnelPayload } from "@/lib/api";
import { PageHead } from "@/components/shell";
import { Funnel, Stat, TableView } from "@/components/charts";
import { ErrorNote, Loading } from "@/components/ui/primitives";

const nf = new Intl.NumberFormat("en-US");

export default function FunnelPage() {
  const { data, error, status, loading, reload } = useApi<FunnelPayload>("/api/funnel");

  const head = (
    <PageHead
      title="Funnel"
      description="Companies, step by step from discovered to a referral asked. Each step counts only the companies that passed every step above it."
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
          <p className="text-[14px] font-medium">This server does not report the funnel yet</p>
          <p className="mx-auto mt-2 max-w-[54ch] text-[12.5px] text-ink-3">It will appear once the API is restarted on the new code.</p>
        </div>
      </>
    );
  }
  if (error && !data) return <>{head}<div className="plate"><ErrorNote message={error} onRetry={reload} /></div></>;
  if (!data) return <>{head}<div className="plate"><Loading label="Counting the funnel" rows={10} /></div></>;

  const steps = data.steps ?? [];
  if (!steps.length) return <>{head}<div className="plate px-6 py-10 text-center text-[12.5px] text-ink-3">The API returned no steps.</div></>;

  const first = steps[0];
  const last = steps[steps.length - 1];
  // the step that loses the most, as a share of what reached it
  const worst = steps.slice(1).reduce<(typeof steps)[number] | null>(
    (w, s) => (s.drop_pct !== null && (w === null || (w.drop_pct ?? -1) < s.drop_pct) ? s : w), null);
  const worstIdx = worst ? steps.indexOf(worst) : -1;

  return (
    <div className="flex flex-col gap-4">
      {head}

      <section className="plate">
        <div className="grid grid-cols-1 divide-line sm:grid-cols-3 sm:divide-x">
          <Stat label={first.label} value={first.count} hint="the top of the funnel" />
          <Stat label={last.label} value={last.count} hero hint="the bottom of the funnel" />
          <Stat
            label="Biggest drop"
            value={worst ? `${worst.drop_pct!.toFixed(0)}%` : "—"}
            hint={worst ? `${steps[worstIdx - 1]?.label ?? "previous step"} → ${worst.label}` : "no drop reported"}
          />
        </div>
      </section>

      <div className="grid gap-4 xl:grid-cols-[minmax(0,1.4fr)_minmax(0,1fr)]">
        <section className="plate px-4 py-4">
          <h2 className="text-[13.5px] font-semibold">Step by step</h2>
          <p className="mt-0.5 mb-3 text-[12px] text-ink-3">Bars are a share of the first step; what each step loses is written between it and the one before.</p>
          <Funnel
            unit="companies"
            stages={steps.map((s) => ({
              label: s.label,
              value: s.count,
              explain: s.provisional ? `Provisional: ${s.provisional}` : "",
            }))}
          />
          <TableView caption="Companies at each funnel step" rows={steps.map((s) => ({ label: s.label, value: s.count }))} unit=" companies" />
        </section>

        <section className="plate">
          <div className="border-b border-line px-4 py-3">
            <h2 className="text-[13.5px] font-semibold">Drop at each step</h2>
            <p className="text-[12px] text-ink-3">Share of the companies that reached the step before and did not pass this one.</p>
          </div>
          <ol className="divide-y divide-line">
            {steps.map((s, i) => (
              <li key={s.key} className="grid grid-cols-[1.5rem_minmax(0,1fr)_5rem_4rem] items-baseline gap-2 px-4 py-2 text-[12.5px]">
                <span className="tnum text-ink-3">{i + 1}</span>
                <span className="min-w-0">
                  <span className={`block truncate ${i === worstIdx ? "font-semibold" : ""}`} title={s.label}>{s.label}</span>
                  {s.provisional ? <span className="block text-[11px] text-ink-3">provisional</span> : null}
                </span>
                <span className="tnum text-right">{nf.format(s.count)}</span>
                <span className="tnum text-right text-ink-3">{s.drop_pct === null ? "—" : `−${s.drop_pct.toFixed(1)}%`}</span>
              </li>
            ))}
          </ol>
        </section>
      </div>
    </div>
  );
}
