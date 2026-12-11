/*  /sitemaps/static.xml and /sitemaps/jobs-<n>.xml (lib/sitemaps.ts). Anything else, or a jobs file past the last
 *  one, answers 404. */

import { jobEntries, jobFiles, sitemapData, staticEntries, unavailable, urlset, xml } from "@/lib/sitemaps";

export const revalidate = 3600;

export async function GET(_req: Request, ctx: { params: Promise<{ name: string }> }) {
  const { name } = await ctx.params;
  const jobs = /^jobs-(\d+)\.xml$/.exec(name);
  if (name !== "static.xml" && !jobs) return new Response("not found", { status: 404 });
  const d = await sitemapData();
  if (!d) return unavailable();
  if (name === "static.xml") return xml(urlset(staticEntries(d)));
  const n = Number(jobs![1]);
  if (n < 1 || n > jobFiles(d)) return new Response("not found", { status: 404 });
  return xml(urlset(jobEntries(d, n)));
}
