"use client";

/*  Reports — the team's side of the problem box (2026-12-12). Every report, newest first: who sent it, from which
 *  page, what they wrote, their screenshots. "Working on it" shows the user that status on their Profile; "Resolved"
 *  emails them once ("Thanks for telling us about this. The issue you reported has been resolved.") with the note,
 *  if any. A mail that failed says so, and Resolve again retries it. The API admits admins only
 *  (ZONULY_ADMIN_EMAILS); this page just says so to anyone else.
 *  The new-report email links to /admin/reports#r<id> ("Mark resolved"): that report is shown whatever the tab,
 *  scrolled to once the list has loaded, and outlined. */

import { useEffect, useState } from "react";
import { useApi } from "@/lib/api";
import { useMe } from "@/lib/auth";
import { imageUrl, setStatus, type AdminReport, type ReportStatus } from "@/lib/reports";
import { relTime } from "@/lib/utils";
import { PageHead } from "@/components/shell";
import { Badge, Button, Empty, ErrorNote, Loading, Panel, Textarea } from "@/components/ui/primitives";
import { cn } from "@/lib/utils";

type Payload = { counts: Record<ReportStatus, number>; reports: AdminReport[] };

const TABS: { value: ReportStatus | "all"; label: string }[] = [
  { value: "new", label: "New" },
  { value: "working", label: "Working on it" },
  { value: "resolved", label: "Resolved" },
  { value: "all", label: "All" },
];

export default function AdminReportsPage() {
  const { data: me } = useMe();
  const isAdmin = Boolean(me?.user?.admin) || me?.auth_required === false;
  const [tab, setTab] = useState<ReportStatus | "all">("new");
  const all = useApi<Payload>(isAdmin ? "/api/reports/admin" : null);
  // the report the email linked to (#r<id>); read once, on the client
  const [focus] = useState(() => (typeof window === "undefined" ? null : /^#r(\d+)$/.exec(window.location.hash)?.[1] ?? null));
  const loaded = Boolean(all.data);
  useEffect(() => {
    if (focus && loaded) document.getElementById(`r${focus}`)?.scrollIntoView({ block: "center" });
  }, [focus, loaded]);

  if (me && !isAdmin) {
    return <Empty title="Only the ZoNuLy team can open this page." hint="To tell us about a problem, use Report a problem at the bottom-right." />;
  }
  const shown = (all.data?.reports ?? []).filter((r) => tab === "all" || r.status === tab || r.id === focus);
  const total = all.data?.reports.length ?? 0;

  return (
    <div className="max-w-4xl">
      <PageHead title="Reports" description="Problems and suggestions sent from the Report a problem box." />
      <div className="mb-4 flex flex-wrap gap-1.5">
        {TABS.map((t) => (
          <button key={t.value} type="button" onClick={() => setTab(t.value)}
            className={cn("rounded-full border px-3 py-1 text-[12.5px] transition-colors",
              tab === t.value ? "border-ink bg-ink text-on-ink" : "border-line text-ink-2 hover:border-line-strong")}>
            {t.label} <span className="opacity-70">{t.value === "all" ? total : all.data?.counts[t.value] ?? 0}</span>
          </button>
        ))}
      </div>
      {all.error ? <Panel><ErrorNote message={all.error} onRetry={() => void all.reload()} /></Panel>
        : all.loading && !all.data ? <Panel><Loading rows={4} /></Panel>
        : !shown.length ? <Panel><Empty title={tab === "new" ? "Nothing new." : "Nothing here."} /></Panel>
        : (
          <div className="space-y-3">
            {shown.map((r) => (
              <Card key={`${r.id}:${r.note ?? ""}`} r={r} focused={r.id === focus} onChange={() => void all.reload()} />
            ))}
          </div>
        )}
    </div>
  );
}

function Card({ r, focused, onChange }: { r: AdminReport; focused: boolean; onChange: () => void }) {
  const [note, setNote] = useState(r.note ?? "");
  const [busy, setBusy] = useState<ReportStatus | null>(null);
  const [error, setError] = useState<string | null>(null);

  async function move(status: ReportStatus) {
    setBusy(status);
    setError(null);
    try {
      const out = await setStatus(r.id, status, note);
      if (out.mail_error) setError(`Saved, but the email to ${r.email} did not go: ${out.mail_error}`);
      onChange();
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(null);
    }
  }

  return (
    <Panel id={`r${r.id}`} className={cn("px-4 py-3.5", focused && "ring-2 ring-ink")}>
      <div className="flex flex-wrap items-center gap-2 text-[12px] text-ink-3">
        <span className="font-mono text-ink-2">#{r.id}</span>
        <Badge>{r.kind_label}</Badge>
        <Badge className={r.status === "resolved" ? "border-ink text-ink" : undefined}>{r.status_text}</Badge>
        <span>{relTime(r.created_at)}</span>
        {r.page ? <a href={r.page} className="font-mono underline-offset-2 hover:underline">{r.page}</a> : null}
      </div>
      <div className="mt-1.5 text-[13px] text-ink-2">
        {r.name ? <span className="text-ink">{r.name}</span> : null}{r.name ? " · " : null}
        <a href={`mailto:${r.email}`} className="underline-offset-2 hover:underline">{r.email}</a>
      </div>
      <p className="mt-2 whitespace-pre-wrap text-sm text-ink">{r.message}</p>
      {r.images ? (
        <div className="mt-2.5 flex flex-wrap gap-2">
          {Array.from({ length: r.images }, (_, i) => (
            <a key={i} href={imageUrl(r.id, i)} target="_blank" rel="noreferrer"
              className="block h-24 w-36 overflow-hidden rounded-sm border border-line hover:border-line-strong">
              {/* eslint-disable-next-line @next/next/no-img-element -- a private screenshot behind sign-in */}
              <img src={imageUrl(r.id, i)} alt={`Screenshot ${i + 1}`} className="h-full w-full object-cover" />
            </a>
          ))}
        </div>
      ) : null}
      {!r.images && r.screenshots_emailed ? (
        <p className="mt-2 text-[12px] text-ink-3">
          {r.screenshots_emailed} screenshot{r.screenshots_emailed === 1 ? "" : "s"} — attached to the new-report email (storage refused them).
        </p>
      ) : null}
      <div className="mt-3 space-y-2 border-t border-line pt-3">
        <Textarea rows={2} value={note} onChange={(e) => setNote(e.target.value)} maxLength={2000}
          placeholder="Note for the user (optional, goes in the resolved email)" className="text-[13px]" />
        <div className="flex flex-wrap items-center gap-2">
          <Button size="sm" variant="quiet" disabled={busy !== null || r.status === "working"}
            onClick={() => void move("working")}>{busy === "working" ? "Saving…" : "Working on it"}</Button>
          <Button size="sm" variant="primary" disabled={busy !== null || (r.status === "resolved" && Boolean(r.emailed_at))}
            onClick={() => void move("resolved")}>
            {busy === "resolved" ? "Sending…" : r.status === "resolved" && !r.emailed_at ? "Retry the email" : "Resolved · email the user"}
          </Button>
          {r.status === "resolved" ? null : (
            <Button size="sm" variant="ghost" disabled={busy !== null || r.status === "new"} onClick={() => void move("new")}>
              Back to new
            </Button>
          )}
          <span className="text-[11.5px] text-ink-3">
            {r.emailed_at ? `Emailed ${relTime(r.emailed_at)}` : r.mail_error ? `Email failed: ${r.mail_error}` : null}
          </span>
        </div>
        {error ? <div role="alert" className="text-[12px] text-ink">{error}</div> : null}
      </div>
    </Panel>
  );
}
