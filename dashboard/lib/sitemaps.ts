/*  The sitemaps (2026-12-11): /sitemap.xml is an index of /sitemaps/static.xml (home, /jobs, every browse page with
 *  roles) and /sitemaps/jobs-<n>.xml (the role pages, JOBS_PER_FILE each). One 800 KB file became small ones a
 *  crawler reads quickly; every lastmod is a real date (the newest role on the page), never the request time. */

import { publicSitemap, SITE_URL } from "@/lib/public-api";

export const JOBS_PER_FILE = 5000;

type Entry = { loc: string; lastmod?: string | null };
type Data = NonNullable<Awaited<ReturnType<typeof publicSitemap>>>;

const esc = (s: string) => s.replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;");
const lastmod = (d?: string | null) => (d ? `<lastmod>${esc(d)}</lastmod>` : "");

export function xml(body: string): Response {
  return new Response(`<?xml version="1.0" encoding="UTF-8"?>\n${body}`, {
    headers: {
      "Content-Type": "application/xml; charset=utf-8",
      // kept at Vercel's edge: Googlebot is answered from there, and the backend is asked at most hourly
      "Cache-Control": "public, max-age=600, s-maxage=3600, stale-while-revalidate=86400",
    },
  });
}

export const urlset = (entries: Entry[]) =>
  `<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n${entries
    .map((e) => `<url><loc>${esc(e.loc)}</loc>${lastmod(e.lastmod)}</url>`)
    .join("\n")}\n</urlset>`;

export const index = (entries: Entry[]) =>
  `<sitemapindex xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n${entries
    .map((e) => `<sitemap><loc>${esc(e.loc)}</loc>${lastmod(e.lastmod)}</sitemap>`)
    .join("\n")}\n</sitemapindex>`;

/** The roles and browse pages, or null when the backend cannot be read (the caller then answers 503, so a crawler
 *  retries rather than learning an empty list). Accepts the older answer, where categories were bare slugs. */
export async function sitemapData(): Promise<Data | null> {
  try {
    const d = await publicSitemap();
    if (!d) return null;
    const cats = (d.categories as unknown[]).map((c) =>
      typeof c === "string" ? { slug: c, lastmod: null } : (c as { slug: string; lastmod: string | null }),
    );
    return { ...d, categories: cats };
  } catch {
    return null;
  }
}

export const jobFiles = (d: Data) => Math.max(1, Math.ceil(d.jobs.length / JOBS_PER_FILE));

export const staticEntries = (d: Data): Entry[] => [
  { loc: SITE_URL },
  { loc: `${SITE_URL}/jobs`, lastmod: d.latest ?? null },
  ...d.categories.map((c) => ({ loc: `${SITE_URL}/jobs/${c.slug}`, lastmod: c.lastmod })),
];

export const jobEntries = (d: Data, n: number): Entry[] =>
  d.jobs
    .slice((n - 1) * JOBS_PER_FILE, n * JOBS_PER_FILE)
    .map((j) => ({ loc: `${SITE_URL}/jobs/${j.slug}`, lastmod: j.lastmod }));

export const unavailable = () =>
  new Response("sitemap temporarily unavailable", { status: 503, headers: { "Retry-After": "600" } });
