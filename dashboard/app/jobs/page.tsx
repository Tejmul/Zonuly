/*  /jobs — every public role and the browse pages (2026-12-11). With ?q= it is a search over them. */

import Link from "next/link";
import type { Metadata } from "next";
import { JobList } from "./job-list";
import { publicIndex, publicListing, SITE_URL } from "@/lib/public-api";

export const revalidate = 1800;

export const metadata: Metadata = {
  title: { absolute: "Software jobs for freshers: remote, visa-sponsored, India · ZoNuLy" },
  description:
    "Fresher and early-career software jobs read from company job boards: remote jobs you can do from India, roles " +
    "with visa sponsorship, internships and jobs in India, Germany, the UK and more — each with a way to find a referrer.",
  alternates: { canonical: `${SITE_URL}/jobs` },
};

export default async function JobsIndex({ searchParams }: { searchParams: Promise<{ q?: string }> }) {
  const { q } = await searchParams;
  const query = (q ?? "").trim().slice(0, 80);
  const [index, found] = await Promise.all([publicIndex(), query ? publicListing(null, 1, query) : null]);
  const cats = (index?.categories ?? []).filter((c) => (c.count ?? 0) > 0);

  return (
    <div className="space-y-10">
      <section>
        <h1 className="font-display text-[30px] leading-tight font-semibold tracking-[-0.02em] sm:text-[38px]">
          Software jobs for freshers and early-career engineers
        </h1>
        <p className="mt-3 max-w-2xl text-[15px] leading-relaxed text-ink-2">
          Open roles read from each company&apos;s own job board — remote jobs you can do from India, roles with a real
          visa route, internships and entry-level jobs at funded companies. Every role links to its application.
        </p>
        <form action="/jobs" className="mt-5 flex max-w-xl gap-2" role="search">
          <label htmlFor="q" className="sr-only">Search jobs</label>
          <input
            id="q"
            name="q"
            defaultValue={query}
            placeholder="Role, company or place — e.g. backend remote"
            className="h-10 flex-1 rounded-md border border-line-strong bg-surface px-3 text-[14px] outline-none focus:border-ink"
          />
          <button className="h-10 rounded-md bg-ink px-4 text-[14px] font-medium text-on-ink">Search</button>
        </form>
      </section>

      {found && (
        <section>
          <h2 className="mb-3 text-[17px] font-semibold">
            {found.total.toLocaleString()} role{found.total === 1 ? "" : "s"} for “{query}”
          </h2>
          <JobList items={found.items} />
        </section>
      )}

      <section>
        <h2 className="mb-3 text-[17px] font-semibold">Browse</h2>
        <ul className="grid gap-2 sm:grid-cols-2 lg:grid-cols-3">
          {cats.map((c) => (
            <li key={c.slug}>
              <Link
                href={`/jobs/${c.slug}`}
                className="flex items-baseline justify-between gap-3 rounded-md border border-line px-3.5 py-3 hover:border-ink"
              >
                <span className="text-[14px] font-medium">{c.title}</span>
                <span className="tnum text-[12.5px] text-ink-muted">{(c.count ?? 0).toLocaleString()}</span>
              </Link>
            </li>
          ))}
        </ul>
      </section>

      {!found && (
        <section>
          <h2 className="mb-3 text-[17px] font-semibold">Newest roles</h2>
          <JobList items={index?.latest ?? []} />
        </section>
      )}
    </div>
  );
}
