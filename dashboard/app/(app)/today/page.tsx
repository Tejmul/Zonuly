"use client";

/*  Today (master brief P8, 2026-12-06): the first page of the morning.
 *
 *  Top-down, the order he reads it: is anything broken (red / amber, worst first, each with what
 *  to do), how much is new since yesterday, Today's 10 (compact; the full cards and buttons are on
 *  Apply), the latest CSV and its bounce rate, and the high-pay companies first seen in 24 hours.
 *  One call: GET /api/today.
 */

import Link from "next/link";
import { useRef } from "react";
import { useGSAP } from "@gsap/react";
import { AlertTriangle, ArrowRight, CheckCircle2, RefreshCw } from "lucide-react";
import { API_BASE, useApi, type BounceRate, type ScrapeRun, type TodayPayload } from "@/lib/api";
import { useAccess } from "@/components/access";
import { relTime } from "@/lib/utils";
import { rise } from "@/components/anim";
import { PageHead } from "@/components/shell";
import { Stat } from "@/components/charts";
import { ErrorNote, Loading } from "@/components/ui/primitives";
import { RoleCard, VerdictPill, useApplyMarks, usdRange } from "@/components/p8";

const nf = new Intl.NumberFormat("en-US");

export default function TodayPage() {
  const root = useRef<HTMLDivElement>(null);
  const { data, error, status, loading, reload } = useApi<TodayPayload>("/api/today");
  const marks = useApplyMarks(() => void reload());

  useGSAP(() => { if (data) rise("[data-anim]", { stagger: 0.04 }); }, { scope: root, dependencies: [!!data] });

  const head = (
    <PageHead
      title="Today"
      description="What is broken, what is new since yesterday, the ten roles to apply to this morning, and the last CSV."
      action={
        <button type="button" onClick={() => void reload()} disabled={loading} className="inline-flex h-9 cursor-pointer items-center gap-1.5 rounded-lg border border-line px-3 text-[12.5px] text-ink-2 hover:text-ink disabled:opacity-50">
          <RefreshCw size={13} className={loading ? "animate-spin" : ""} /> Refresh
        </button>
      }
    />
  );

  if (status === 404) return <>{head}<NotYet /></>;
  if (error && !data) return <>{head}<div className="plate"><ErrorNote message={error} onRetry={reload} /></div></>;
  if (!data) return <>{head}<div className="plate"><Loading label="Reading today" rows={8} /></div></>;

  const t = data;
  const cards = (t.today10?.cards ?? []).map(marks.view);
  const counts = t.today10?.counts ?? {};

  return (
    <div ref={root} className="flex flex-col gap-4">
      {head}
      <Broken t={t} />

      <section data-anim className="plate">
        <div className="grid grid-cols-2 divide-line sm:grid-cols-4 sm:divide-x">
          <Stat label="New roles today" value={t.roles?.new_today ?? "—"} hero hint="first seen since midnight" />
          <Stat label="New companies, 24 h" value={t.new_companies_24h} />
          <Stat label="Open roles" value={t.roles?.open ?? "—"} hint={t.roles ? `${nf.format(t.roles.closed)} closed by the board poll` : undefined} />
          <Stat
            label="Apply list"
            value={counts.suggested ?? 0}
            hint={`to do · ${nf.format(counts.applied ?? 0)} applied · ${nf.format(counts.skipped ?? 0)} skipped`}
          />
        </div>
      </section>

      {/* ------------------------------------------------ Today's 10 */}
      <section data-anim className="plate">
        <div className="flex flex-wrap items-baseline justify-between gap-3 border-b border-line px-4 py-3">
          <div>
            <h2 className="text-[13.5px] font-semibold">Today&rsquo;s 10</h2>
            <p className="text-[12px] text-ink-3">
              {t.apply_list?.title ?? "The roles to apply to this morning"} · open this morning, fresher software, can hire from India.
            </p>
          </div>
          <Link href="/apply" className="inline-flex items-center gap-1 text-[12.5px] font-medium text-ink-2 hover:text-ink">
            Open Apply <ArrowRight size={13} />
          </Link>
        </div>
        {marks.error ? <p className="border-b border-line px-4 py-2 text-[12px] text-ink">Could not mark it: {marks.error}</p> : null}
        {cards.length ? (
          <div className="grid gap-3 p-3 md:grid-cols-2 xl:grid-cols-3">
            {cards.map((c) => (
              <RoleCard key={c.id} card={c} compact busy={marks.busy === c.id} onMark={(s) => void marks.mark(c.id, s)} />
            ))}
          </div>
        ) : (
          <p className="px-4 py-6 text-[12.5px] text-ink-3">
            No list for today yet. It is built each morning; to build one now:{" "}
            <code className="tnum rounded bg-surface-2 px-1.5 py-0.5 text-[12px]">python scripts/run.py today10 run</code>
          </p>
        )}
      </section>

      <div className="grid gap-4 lg:grid-cols-2">
        <Csv today={t.csv_today ?? null} latest={t.csv_latest ?? null} bounce={t.bounce_rate} batch={t.bounce_batch ?? null} />
        <HighPay rows={t.new_high_pay_companies ?? []} />
      </div>

      {t.metrics ? (
        <p data-anim className="text-[11.5px] text-ink-3">
          {nf.format(t.metrics.people_with_address ?? 0)} people with a proved address at{" "}
          {nf.format(t.metrics.companies_with_address ?? 0)} companies · {nf.format(t.metrics.companies_complete ?? 0)} complete
          companies of {nf.format(t.metrics.companies_tracked ?? 0)} tracked · as of {relTime(t.at)}
        </p>
      ) : null}
    </div>
  );
}

function NotYet() {
  return (
    <div className="plate px-6 py-14 text-center">
      <p className="text-[14px] font-medium">This server does not report Today yet</p>
      <p className="mx-auto mt-2 max-w-[54ch] text-[12.5px] leading-relaxed text-ink-3">It will appear once the API is restarted on the new code.</p>
    </div>
  );
}

/* ------------------------------------------------------------------ red / amber first */

function Broken({ t }: { t: TodayPayload }) {
  const broken = t.broken ?? [];
  const c = t.source_counts ?? { red: 0, amber: 0, green: 0, grey: 0 };
  const bad = t.overall === "red" || t.overall === "amber";
  return (
    <section data-anim role={t.overall === "red" ? "alert" : undefined} className={`plate px-4 py-3.5 ${t.overall === "red" ? "border-ink" : ""}`}>
      <div className="flex flex-wrap items-start gap-3">
        {bad ? <AlertTriangle size={16} className="mt-0.5 shrink-0 text-ink" /> : <CheckCircle2 size={16} className="mt-0.5 shrink-0 text-ink-2" />}
        <div className="min-w-0 flex-1">
          <p className="flex flex-wrap items-center gap-2 text-[13px] font-medium">
            <VerdictPill status={t.overall} />
            {broken.length === 0
              ? "Nothing is red or amber."
              : `${broken.length} thing${broken.length === 1 ? "" : "s"} need${broken.length === 1 ? "s" : ""} a look, worst first`}
          </p>
          {broken.length ? (
            <ul className="mt-2 divide-y divide-line">
              {broken.map((b) => (
                <li key={b.what} className="grid gap-x-3 gap-y-0.5 py-2 sm:grid-cols-[auto_minmax(0,12rem)_minmax(0,1fr)]">
                  <VerdictPill status={b.status} />
                  <span className="tnum truncate text-[12.5px] font-medium" title={b.what}>{b.what}</span>
                  <span className="text-[12.5px] text-ink-2">
                    {b.why ?? b.title ?? ""}
                    {b.fix ? <span className="block text-[11.5px] text-ink-3">What to do: {b.fix}</span> : null}
                  </span>
                </li>
              ))}
            </ul>
          ) : null}
        </div>
        <div className="text-right">
          <p className="marginal">Sources</p>
          <p className="tnum mt-1 text-[12.5px]">
            {c.red} red · {c.amber} amber · {c.green} green{c.grey ? ` · ${c.grey} not reported` : ""}
          </p>
          <Link href="/scrapers" className="mt-1 inline-block text-[12px] text-ink-2 underline decoration-line underline-offset-2 hover:text-ink">
            Every scraper
          </Link>
        </div>
      </div>
    </section>
  );
}

/* ------------------------------------------------------------------ the CSV */

/** Where the run says it wrote the file, if it says. Today the export run records rows, not
 *  the path, so this is usually null and the page says where the files go instead. */
function csvPath(r: ScrapeRun | null): string | null {
  const d = r?.detail as Record<string, unknown> | null | undefined;
  if (!d) return null;
  const pick = (o: unknown): string | null => {
    if (!o || typeof o !== "object") return null;
    const p = (o as Record<string, unknown>).path;
    return typeof p === "string" ? p : null;
  };
  return pick(d) ?? pick(d.write) ?? pick(d.summary) ?? pick((d.summary as Record<string, unknown> | undefined)?.write);
}

function csvRows(r: ScrapeRun | null): number | null {
  const s = (r?.detail as Record<string, unknown> | null | undefined)?.summary as Record<string, unknown> | undefined;
  return typeof s?.rows === "number" ? s.rows : null;
}

function pctOf(b?: BounceRate) {
  if (!b || b.rate === null || b.rate === undefined) return "—";
  return `${(b.rate * 100).toFixed(1)}%`;
}

function bounceHint(b: BounceRate | undefined) {
  if (!b || !b.reported) return "no results imported";
  const word = b.level === "red" ? " · red: over 5%" : b.level === "amber" ? " · amber: over 3%" : "";
  return `${nf.format(b.bounced)} of ${nf.format(b.reported)} reported${word}`;
}

function Csv({ today, latest, bounce, batch }: { today: ScrapeRun | null; latest: ScrapeRun | null; bounce: TodayPayload["bounce_rate"]; batch: string | null }) {
  const r = latest;
  const path = csvPath(r);
  const rows = csvRows(r);
  const v = bounce?.verified, f = bounce?.found;
  const { publicInstance } = useAccess();
  return (
    <section data-anim className="plate">
      <div className="border-b border-line px-4 py-3">
        <h2 className="text-[13.5px] font-semibold">The latest CSV</h2>
        <p className="text-[12px] text-ink-3">The 7-column sheet for his n8n flow. ZoNuLy writes it and never sends.</p>
      </div>
      <div className="px-4 py-3">
        {r ? (
          <>
            <p className="text-[13px]">
              <span className="font-medium">{r.source}</span>
              <span className="text-ink-3"> · {relTime(r.finished_at ?? r.started_at)} · {r.status}</span>
              {rows !== null ? <span className="text-ink-3"> · {nf.format(rows)} row{rows === 1 ? "" : "s"}</span> : null}
            </p>
            <p className="mt-1 text-[12px] text-ink-3">{today ? "Written today." : "None written today yet."}</p>
            {path ? (
              <p className="mt-2 text-[12px]">
                File: <code className="tnum break-all rounded bg-surface-2 px-1.5 py-0.5 text-[11.5px]">{path}</code>
                {publicInstance ? null : (
                  <>
                    {" "}
                    <a className="underline underline-offset-2" href={`${API_BASE}/api/csv/latest`}>Download</a>
                  </>
                )}
              </p>
            ) : (
              <p className="mt-2 text-[12px] text-ink-3">
                The run does not record the file name; the files are in{" "}
                <code className="tnum rounded bg-surface-2 px-1.5 py-0.5 text-[11.5px]">data/csv_generated/</code>.
              </p>
            )}
          </>
        ) : (
          <p className="text-[12.5px] text-ink-3">
            No CSV written yet:{" "}
            <code className="tnum rounded bg-surface-2 px-1.5 py-0.5 text-[12px]">python scripts/run.py csv make</code>
          </p>
        )}
      </div>
      <div className="grid grid-cols-2 divide-x divide-line border-t border-line">
        <Stat label={`Bounce rate, verified${batch ? ` · ${batch}` : ""}`} value={pctOf(v)} hint={bounceHint(v)} tone={v?.level} />
        <Stat label={`Bounce rate, found${batch ? ` · ${batch}` : ""}`} value={pctOf(f)} hint={bounceHint(f)} tone={f?.level} />
      </div>
      <p className="border-t border-line px-4 py-2 text-[11.5px] text-ink-3">
        From his n8n result sheets, for the newest batch with results. Amber above 3%, red above 5%. A dash means no result has been imported for that kind of address yet.
      </p>
    </section>
  );
}

/* ------------------------------------------------------------------ high pay, new */

function HighPay({ rows }: { rows: NonNullable<TodayPayload["new_high_pay_companies"]> }) {
  return (
    <section data-anim className="plate">
      <div className="border-b border-line px-4 py-3">
        <h2 className="text-[13.5px] font-semibold">New high-pay companies, 24 h</h2>
        <p className="text-[12px] text-ink-3">First seen in the last day, with a stated pay at or above the target. Best pay first.</p>
      </div>
      {rows.length ? (
        <ul className="divide-y divide-line">
          {rows.slice(0, 12).map((c) => (
            <li key={c.id} className="grid grid-cols-[minmax(0,1fr)_auto] items-baseline gap-3 px-4 py-2">
              <span className="min-w-0 truncate">
                <Link href={`/companies/${c.id}`} className="text-[13px] font-medium hover:underline">{c.name}</Link>
                <span className="ml-2 text-[11.5px] text-ink-3">{c.first_seen_source ?? ""}</span>
              </span>
              <span className="tnum text-[14px] font-medium">{usdRange(c.best_pay_usd, c.best_pay_usd) ?? "—"}</span>
            </li>
          ))}
        </ul>
      ) : (
        <p className="px-4 py-6 text-[12.5px] text-ink-3">None in the last 24 hours.</p>
      )}
      {rows.length > 12 ? <p className="border-t border-line px-4 py-2 text-[11.5px] text-ink-3">and {rows.length - 12} more</p> : null}
    </section>
  );
}
