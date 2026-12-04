"use client";

/*  "Pipeline stopped. Last data: <date>" — on every page (review issue 11, 2026-12-05).
 *
 *  The review found the site showing weeks-old numbers with nothing saying so. /api/health
 *  reports when the last role was scraped and the last audit ran (api.freshness); when either
 *  is older than a day this banner sits at the top of every page, the app's, the docs' and the
 *  landing page's alike (it is mounted once, in the root layout). On the public site the date is
 *  the published snapshot's.
 */

import { useApi, type Health } from "@/lib/api";

function when(iso: string | null): string {
  if (!iso) return "never";
  const d = new Date(iso);
  return Number.isNaN(d.getTime()) ? iso.slice(0, 10)
    : d.toLocaleString("en-IN", { day: "numeric", month: "short", year: "numeric", hour: "2-digit", minute: "2-digit" });
}

export function StaleBanner() {
  const { data } = useApi<Health>("/api/health");
  const f = data?.freshness;
  if (!f || "error" in f || !f.stale) return null;
  return (
    <div role="status" className="border-b border-line bg-surface-2">
      <p className="mx-auto max-w-[1480px] px-6 py-2 text-[12.5px] text-ink">
        <strong className="font-semibold">Pipeline stopped.</strong> Last data: {when(f.last_data)}
        <span className="text-ink-3">
          {" "}· last scrape {when(f.last_scrape)} · last audit {when(f.last_audit)} — nothing newer than {f.threshold_hours} h.
        </span>
      </p>
    </div>
  );
}
