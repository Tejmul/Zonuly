/*  /jobs/<slug> — one public role ("27454-backend-engineer-at-kraken") or one browse page ("remote-jobs-india").
 *  A role page carries Google's JobPosting data; a closed role answers 404, so search engines drop it.
 */

import Link from "next/link";
import { notFound, permanentRedirect } from "next/navigation";
import type { Metadata } from "next";
import { JobList } from "../job-list";
import { publicJob, publicListing, SITE_URL, type JobDetail, type Listing } from "@/lib/public-api";

export const revalidate = 1800;
const PER = 50;

type Params = { params: Promise<{ slug: string }>; searchParams: Promise<{ page?: string }> };

const roleId = (slug: string) => (/^\d+/.test(slug) ? Number(slug.match(/^\d+/)![0]) : null);
const pageNo = (p?: string) => Math.max(1, Math.min(200, Number.parseInt(p ?? "1", 10) || 1));
/* JSON inside <script>: "<" escaped so a posting can never close the tag */
const ldJson = (v: unknown) => JSON.stringify(v).replace(/</g, "\\u003c");

export async function generateMetadata({ params, searchParams }: Params): Promise<Metadata> {
  const { slug } = await params;
  const id = roleId(slug);
  if (id !== null) {
    const job = await publicJob(id);
    if (!job) return { title: "Role closed", robots: { index: false } };
    const where = job.location ? ` (${job.location})` : "";
    const text = (job.description ?? "").replace(/\s+/g, " ").trim();
    return {
      title: `${job.title} at ${job.company}${where}`,
      description: `${job.title} at ${job.company}${where}${job.pay ? `, ${job.pay}` : ""}. ${text}`.slice(0, 158),
      alternates: { canonical: `${SITE_URL}/jobs/${job.slug}` },
      openGraph: { title: `${job.title} at ${job.company}`, type: "website", url: `${SITE_URL}/jobs/${job.slug}` },
    };
  }
  const { page } = await searchParams;
  const n = pageNo(page);
  const list = await publicListing(slug, n, undefined, PER);
  if (!list?.category) return { title: "Not found", robots: { index: false } };
  return {
    title: n > 1 ? `${list.category.title} — page ${n}` : list.category.title,
    description: `${list.total.toLocaleString()} open roles. ${list.category.blurb}`.slice(0, 158),
    alternates: { canonical: `${SITE_URL}/jobs/${slug}${n > 1 ? `?page=${n}` : ""}` },
  };
}

export default async function Page({ params, searchParams }: Params) {
  const { slug } = await params;
  const id = roleId(slug);
  if (id !== null) {
    const job = await publicJob(id);
    if (!job) notFound();
    if (job.slug !== slug) permanentRedirect(`/jobs/${job.slug}`);   // a renamed role keeps one address
    return <Role job={job} />;
  }
  const { page } = await searchParams;
  const n = pageNo(page);
  const list = await publicListing(slug, n, undefined, PER);
  if (!list?.category) notFound();
  return <Browse slug={slug} list={list} page={n} />;
}

function Role({ job }: { job: JobDetail }) {
  const url = `${SITE_URL}/jobs/${job.slug}`;
  const crumbs = {
    "@context": "https://schema.org",
    "@type": "BreadcrumbList",
    itemListElement: [
      { "@type": "ListItem", position: 1, name: "Jobs", item: `${SITE_URL}/jobs` },
      ...(job.categories[0]
        ? [{ "@type": "ListItem", position: 2, name: job.categories[0].title, item: `${SITE_URL}/jobs/${job.categories[0].slug}` }]
        : []),
      { "@type": "ListItem", position: job.categories[0] ? 3 : 2, name: job.title, item: url },
    ],
  };
  const paragraphs = (job.description ?? "").split(/\n\s*\n/).map((p) => p.trim()).filter(Boolean);

  return (
    <article className="space-y-8">
      {job.json_ld && (
        <script type="application/ld+json" dangerouslySetInnerHTML={{ __html: ldJson({ ...job.json_ld, url }) }} />
      )}
      <script type="application/ld+json" dangerouslySetInnerHTML={{ __html: ldJson(crumbs) }} />

      <nav className="text-[12.5px] text-ink-muted" aria-label="Breadcrumb">
        <Link href="/jobs" className="hover:text-ink">Jobs</Link>
        {job.categories[0] && (
          <>
            {" / "}
            <Link href={`/jobs/${job.categories[0].slug}`} className="hover:text-ink">{job.categories[0].title}</Link>
          </>
        )}
      </nav>

      <header>
        <h1 className="font-display text-[28px] leading-tight font-semibold tracking-[-0.02em] sm:text-[34px]">
          {job.title}
        </h1>
        <p className="mt-2 text-[15px] text-ink-2">
          {job.company}
          {job.location ? ` · ${job.location}` : ""}
          {job.pay ? ` · ${job.pay}` : ""}
        </p>
        <p className="mt-3 flex flex-wrap gap-1.5 text-[12px] text-ink-muted">
          {job.tags.map((t) => (
            <span key={t} className="rounded border border-line px-1.5 py-0.5">{t}</span>
          ))}
          {job.posted && <span className="px-1 py-0.5">Posted {job.posted}</span>}
        </p>
        {job.visa && <p className="mt-3 text-[13.5px] text-ink-2">Visa route: {job.visa}</p>}
        <div className="mt-5 flex flex-wrap gap-2">
          <a
            href={job.apply_url}
            rel="nofollow noopener"
            target="_blank"
            className="inline-flex h-10 items-center rounded-md bg-ink px-4 text-[14px] font-medium text-on-ink"
          >
            Apply on {job.company}&apos;s site
          </a>
          <Link
            href="/login?mode=signup"
            className="inline-flex h-10 items-center rounded-md border border-line-strong px-4 text-[14px] font-medium hover:bg-surface-2"
          >
            Find who at {job.company} could refer you
          </Link>
        </div>
      </header>

      <section className="max-w-3xl space-y-3 text-[14.5px] leading-relaxed text-ink-2">
        <h2 className="text-[17px] font-semibold text-ink">About the role</h2>
        {paragraphs.map((p, i) => (
          <p key={i} className="whitespace-pre-line">{p}</p>
        ))}
      </section>

      {job.company_info.about && (
        <section className="max-w-3xl space-y-2 text-[14.5px] leading-relaxed text-ink-2">
          <h2 className="text-[17px] font-semibold text-ink">About {job.company}</h2>
          <p>{job.company_info.about}</p>
          {job.company_info.website && (
            <p>
              <a href={job.company_info.website} rel="nofollow noopener" target="_blank" className="underline">
                {job.company_info.website.replace(/^https?:\/\//, "")}
              </a>
            </p>
          )}
        </section>
      )}

      {job.related.length > 0 && (
        <section>
          <h2 className="mb-3 text-[17px] font-semibold">Similar roles</h2>
          <JobList items={job.related} />
        </section>
      )}

      {job.categories.length > 0 && (
        <nav className="flex flex-wrap gap-2 text-[13px]" aria-label="More roles like this">
          {job.categories.map((c) => (
            <Link key={c.slug} href={`/jobs/${c.slug}`} className="rounded-md border border-line px-3 py-1.5 hover:border-ink">
              {c.title}
            </Link>
          ))}
        </nav>
      )}
    </article>
  );
}

function Browse({ slug, list, page }: { slug: string; list: Listing; page: number }) {
  const cat = list.category!;
  const pages = Math.max(1, Math.ceil(list.total / PER));
  return (
    <div className="space-y-6">
      <nav className="text-[12.5px] text-ink-muted" aria-label="Breadcrumb">
        <Link href="/jobs" className="hover:text-ink">Jobs</Link>
      </nav>
      <header>
        <h1 className="font-display text-[28px] leading-tight font-semibold tracking-[-0.02em] sm:text-[34px]">
          {cat.title}
        </h1>
        <p className="mt-3 max-w-2xl text-[15px] leading-relaxed text-ink-2">
          {list.total.toLocaleString()} open roles. {cat.blurb}
        </p>
      </header>
      <JobList items={list.items} />
      {pages > 1 && (
        <nav className="flex items-center justify-between text-[13.5px]" aria-label="Pages">
          {page > 1 ? (
            <Link href={`/jobs/${slug}${page > 2 ? `?page=${page - 1}` : ""}`} className="underline">← Newer</Link>
          ) : <span />}
          <span className="text-ink-muted">Page {page} of {pages}</span>
          {page < pages ? (
            <Link href={`/jobs/${slug}?page=${page + 1}`} className="underline">Older →</Link>
          ) : <span />}
        </nav>
      )}
    </div>
  );
}
