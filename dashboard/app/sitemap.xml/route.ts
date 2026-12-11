/*  /sitemap.xml — the index: /sitemaps/static.xml and /sitemaps/jobs-1.xml … (lib/sitemaps.ts) */

import { SITE_URL } from "@/lib/public-api";
import { index, jobFiles, JOBS_PER_FILE, sitemapData, unavailable, xml } from "@/lib/sitemaps";

export const revalidate = 3600;

export async function GET() {
  const d = await sitemapData();
  if (!d) return unavailable();
  const newestCat = d.categories.map((c) => c.lastmod).filter(Boolean).sort().at(-1) ?? d.latest ?? null;
  const files = Array.from({ length: jobFiles(d) }, (_, i) => i + 1);
  return xml(
    index([
      { loc: `${SITE_URL}/sitemaps/static.xml`, lastmod: newestCat },
      ...files.map((n) => {
        const slice = d.jobs.slice((n - 1) * JOBS_PER_FILE, n * JOBS_PER_FILE).map((j) => j.lastmod).filter(Boolean).sort();
        return { loc: `${SITE_URL}/sitemaps/jobs-${n}.xml`, lastmod: slice.at(-1) ?? null };
      }),
    ]),
  );
}
