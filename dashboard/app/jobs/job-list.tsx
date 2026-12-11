/*  A list of public roles: one line each, the title linking to the role's own page. Server-rendered, so a crawler
 *  reads every link in the HTML. */

import Link from "next/link";
import type { JobCard } from "@/lib/public-api";

export function JobList({ items }: { items: JobCard[] }) {
  if (!items.length) return <p className="py-8 text-[14px] text-ink-muted">No open roles here right now.</p>;
  return (
    <ul className="divide-y divide-line border-y border-line">
      {items.map((j) => (
        <li key={j.id} className="py-3.5">
          <Link href={`/jobs/${j.slug}`} className="group block">
            <h3 className="text-[15px] font-medium leading-snug group-hover:underline">{j.title}</h3>
            <p className="mt-1 text-[13px] text-ink-2">
              {j.company}
              {j.location ? ` · ${j.location}` : ""}
              {j.pay ? ` · ${j.pay}` : ""}
            </p>
            {(j.tags.length > 0 || j.posted) && (
              <p className="mt-1.5 flex flex-wrap gap-1.5 text-[11.5px] text-ink-muted">
                {j.tags.map((t) => (
                  <span key={t} className="rounded border border-line px-1.5 py-0.5">{t}</span>
                ))}
                {j.posted && <span className="px-1 py-0.5">Posted {j.posted}</span>}
              </p>
            )}
          </Link>
        </li>
      ))}
    </ul>
  );
}
