"use client";

/*  Apply (master brief P6 + P8, 2026-12-06): Today's 10 as cards. Each: the company, the cleaned
 *  role title, pay in US dollars (or "not stated"), the eligibility tag with the line of the
 *  posting that proves it, when it was posted, one line of why it was picked, an Apply here link,
 *  and Applied / Skip / Not eligible. Apply first, then ask for a referral: Applied queues the
 *  company's free people search.
 *
 *  GET /api/apply (the live list, one day, or a status), POST /api/apply/{id} for the buttons.
 *  The buttons are not offered on the public instance, and the API refuses them there.
 *
 *  Refresh (2026-12-08): on his own instance, POST /api/apply/refresh — the untouched cards are
 *  refreshed away, a new set is picked, and the list is pushed to GitHub (a background task,
 *  polled at /api/tasks/{id}). On the public instance it re-reads the list, which comes from
 *  that push.
 */

import { useCallback, useMemo, useState } from "react";
import { RefreshCw } from "lucide-react";
import { api, useApi, type ApplyCard, type ApplyPayload, type Task } from "@/lib/api";
import { useAccess } from "@/components/access";
import { PageHead } from "@/components/shell";
import { ErrorNote, Loading } from "@/components/ui/primitives";
import { RoleCard, STATUS_WORD, useApplyMarks } from "@/components/p8";

const nf = new Intl.NumberFormat("en-US");

const VIEWS: { key: string; label: string; status: string }[] = [
  { key: "todo", label: "To do", status: "" },
  { key: "applied", label: "Applied", status: "applied,referral_requested,replied,interview,offer,rejected" },
  { key: "skipped", label: "Skipped", status: "skipped" },
  { key: "not_eligible", label: "Not eligible", status: "not_eligible" },
  { key: "closed", label: "Closed", status: "closed" },
];
type RefreshResult = {
  busy?: boolean;
  why?: string;
  refreshed_away?: number;
  picked?: number;
  publish?: { pushed?: boolean; error?: string; skipped?: string };
};

function refreshLine(r: RefreshResult): string {
  if (r.busy) return "A refresh is already running.";
  if (!r.picked) return r.why ? `Kept the list: ${r.why}.` : "No new role passed the rules; the list is unchanged.";
  const pub = r.publish;
  const pushed = pub?.pushed ? "pushed to GitHub" : `not pushed to GitHub (${pub?.error ?? pub?.skipped ?? "unknown"})`;
  return `${r.picked} new role${r.picked === 1 ? "" : "s"} in place of ${r.refreshed_away ?? 0} · ${pushed}.`;
}

const COUNT_ORDER = ["suggested", "applied", "referral_requested", "replied", "interview", "offer", "rejected", "skipped", "not_eligible", "closed"];

export default function ApplyPage() {
  const { publicInstance } = useAccess();
  const [view, setView] = useState("todo");
  const [day, setDay] = useState("");
  const v = VIEWS.find((x) => x.key === view) ?? VIEWS[0];
  const params = new URLSearchParams({ limit: "100" });
  if (v.status) params.set("status", v.status);
  if (day) params.set("day", day);
  const { data, error, status, loading, reload } = useApi<ApplyPayload>(`/api/apply?${params.toString()}`);
  const marks = useApplyMarks();
  const [refreshing, setRefreshing] = useState(false);
  const [refreshNote, setRefreshNote] = useState<{ text: string; bad: boolean } | null>(null);

  // his instance: other roles in place of the untouched ones, then the list goes to GitHub.
  // The public instance only re-reads (the API refuses the POST there).
  const refresh = useCallback(async () => {
    if (publicInstance) {
      void reload();
      return;
    }
    setRefreshing(true);
    setRefreshNote(null);
    try {
      const { task_id } = await api.post<{ task_id: string }>("/api/apply/refresh");
      let task = await api.get<Task>(`/api/tasks/${task_id}`);
      while (task.status === "running") {
        await new Promise((r) => setTimeout(r, 2000));
        task = await api.get<Task>(`/api/tasks/${task_id}`);
      }
      if (task.status === "error") {
        setRefreshNote({ text: `Refresh failed: ${task.error ?? "unknown error"}`, bad: true });
      } else {
        const r = (task.result ?? {}) as RefreshResult;
        setRefreshNote({ text: refreshLine(r), bad: Boolean(r.picked && !r.publish?.pushed) });
      }
      setView("todo");
      setDay("");
      await reload();
    } catch (e) {
      setRefreshNote({ text: `Refresh failed: ${e instanceof Error ? e.message : String(e)}`, bad: true });
    } finally {
      setRefreshing(false);
    }
  }, [publicInstance, reload]);
  const spinning = loading || refreshing;

  const cards = useMemo(() => (data?.cards ?? []).map(marks.view), [data, marks.view]);
  // the counts move with the buttons, without refetching the list (a marked card stays on screen
  // until the view is changed, so a wrong click can be put right where it was made)
  const counts = useMemo(() => {
    const out: Record<string, number> = { ...(data?.counts ?? {}) };
    for (const c of data?.cards ?? []) {
      const now = marks.view(c);
      if (now.status !== c.status) {
        out[c.status] = Math.max(0, (out[c.status] ?? 0) - 1);
        out[now.status] = (out[now.status] ?? 0) + 1;
      }
    }
    return out;
  }, [data, marks]);

  const head = (
    <PageHead
      title="Apply"
      description={
        <>
          Today&rsquo;s 10: open this morning, fresher software, can hire from India, pay at or above the floor or not stated, one
          role a company. Apply first, then ask for a referral{publicInstance ? "." : " — Applied queues the free people search for that company."}
        </>
      }
      action={
        <button
          type="button"
          onClick={() => void refresh()}
          disabled={spinning}
          title={publicInstance ? "Read the latest list" : "New roles in place of the untouched ones, then push the list to GitHub"}
          className="inline-flex h-9 cursor-pointer items-center gap-1.5 rounded-lg border border-line px-3 text-[12.5px] text-ink-2 hover:text-ink disabled:opacity-50"
        >
          <RefreshCw size={13} className={spinning ? "animate-spin" : ""} /> {refreshing ? "Finding new roles…" : "Refresh"}
        </button>
      }
    />
  );

  if (status === 404) {
    return (
      <>
        {head}
        <div className="plate px-6 py-14 text-center">
          <p className="text-[14px] font-medium">This server does not report the apply list yet</p>
          <p className="mx-auto mt-2 max-w-[54ch] text-[12.5px] text-ink-3">It will appear once the API is restarted on the new code.</p>
        </div>
      </>
    );
  }

  return (
    <div className="flex flex-col gap-4">
      {head}

      <section className="plate">
        <div className="flex flex-wrap items-center gap-2 border-b border-line px-4 py-2.5">
          <div role="tablist" aria-label="Which roles" className="flex flex-wrap gap-1">
            {VIEWS.map((x) => (
              <button
                key={x.key}
                type="button"
                role="tab"
                aria-selected={view === x.key}
                onClick={() => setView(x.key)}
                className={`h-7 cursor-pointer rounded-md px-2.5 text-[12px] ${view === x.key ? "bg-surface-2 font-medium text-ink" : "text-ink-2 hover:text-ink"}`}
              >
                {x.label}
              </button>
            ))}
          </div>
          <label className="ml-auto flex items-center gap-2 text-[12px] text-ink-3">
            Day
            <input
              type="date"
              value={day}
              onChange={(e) => setDay(e.target.value)}
              className="h-7 rounded-md border border-line bg-surface px-2 text-[12px] text-ink"
            />
            {day ? <button type="button" onClick={() => setDay("")} className="cursor-pointer text-ink-2 underline underline-offset-2 hover:text-ink">any day</button> : null}
          </label>
        </div>
        <p className="tnum flex flex-wrap gap-x-4 gap-y-1 px-4 py-2 text-[12px] text-ink-2">
          {COUNT_ORDER.filter((k) => (counts[k] ?? 0) > 0 || k === "suggested" || k === "applied").map((k) => (
            <span key={k}><span className="font-medium text-ink">{nf.format(counts[k] ?? 0)}</span> {STATUS_WORD[k] ?? k}</span>
          ))}
          {data?.today ? <span className="ml-auto text-ink-3">today is {data.today} (IST)</span> : null}
        </p>
      </section>

      {refreshNote ? (
        <p role="status" className={`plate px-4 py-2.5 text-[12.5px] ${refreshNote.bad ? "border-ink" : "text-ink-2"}`}>{refreshNote.text}</p>
      ) : null}

      {marks.error ? (
        <p role="alert" className="plate border-ink px-4 py-2.5 text-[12.5px]">Could not mark it: {marks.error}</p>
      ) : null}

      {error && !data ? (
        <div className="plate"><ErrorNote message={error} onRetry={reload} /></div>
      ) : !data ? (
        <div className="plate"><Loading label="Reading the apply list" rows={6} /></div>
      ) : cards.length ? (
        <div className="grid gap-3 lg:grid-cols-2">
          {cards.map((c: ApplyCard) => (
            <RoleCard key={c.id} card={c} busy={marks.busy === c.id} onMark={(s) => void marks.mark(c.id, s)} />
          ))}
        </div>
      ) : (
        <div className="plate px-6 py-12 text-center">
          <p className="text-[13.5px] font-medium">{view === "todo" ? "Nothing left to do on the list" : `No role marked ${v.label.toLowerCase()}`}{day ? ` on ${day}` : ""}</p>
          {view === "todo" ? (
            <p className="mx-auto mt-2 max-w-[60ch] text-[12.5px] text-ink-3">
              The list is built each morning. To build one now:{" "}
              <code className="tnum rounded bg-surface-2 px-1.5 py-0.5 text-[12px]">python scripts/run.py today10 run</code>
            </p>
          ) : null}
        </div>
      )}

      {publicInstance ? (
        <p className="text-[11.5px] text-ink-3">Read-only here: the Applied, Skip and Not eligible buttons are only on the operator&rsquo;s own instance.</p>
      ) : null}
    </div>
  );
}
