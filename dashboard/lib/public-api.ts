/*  The public job pages' data (2026-12-11, jobhunter/public_jobs.py): read on the server, never in the browser,
 *  straight from the API — /api/public/* is open without signing in and carries no people.
 *
 *  Each answer is kept for REVALIDATE seconds (Next's data cache), so a crawler reading 4,000 role pages never
 *  waits on a sleeping backend more than once per page per half hour.
 */

/* The one public address. A *.vercel.app value (a preview or a mis-set variable) is never used: canonical tags and
   the sitemaps must always name the real domain. */
const PRODUCTION_URL = "https://zonuly.tejmul.in";
const envUrl = (process.env.NEXT_PUBLIC_SITE_URL ?? "").replace(/\/+$/, "");
export const SITE_URL = envUrl && !/\.vercel\.app$/i.test(envUrl) ? envUrl : PRODUCTION_URL;

const API_ORIGIN = (
  process.env.ZONULY_API_ORIGIN ??
  (process.env.VERCEL === "1"
    ? "https://zonuly-api-50046893527.development.catalystappsail.in"
    : process.env.NEXT_PUBLIC_API_BASE ?? "http://127.0.0.1:8000")
).replace(/\/+$/, "");

export const REVALIDATE = 1800;

export type JobCard = {
  id: number;
  slug: string;
  title: string;
  company: string;
  location: string | null;
  pay: string | null;
  tags: string[];
  posted: string | null;
};

export type Category = { slug: string; title: string; blurb: string; count?: number };

export type JobDetail = JobCard & {
  description: string | null;
  apply_url: string;
  visa: string | null;
  company_info: { name: string; website: string | null; about: string | null };
  json_ld: Record<string, unknown> | null;
  related: JobCard[];
  categories: { slug: string; title: string }[];
};

export type Listing = { category: Category | null; total: number; items: JobCard[] };

/** GET an /api/public path; null on 404 (a closed role, an unknown page). Throws on anything else so Next keeps
 *  serving the last good page rather than caching an error. */
async function get<T>(path: string): Promise<T | null> {
  const res = await fetch(`${API_ORIGIN}${path}`, { next: { revalidate: REVALIDATE } });
  if (res.status === 404) return null;
  if (!res.ok) throw new Error(`${path}: HTTP ${res.status}`);
  return (await res.json()) as T;
}

export const publicIndex = () =>
  get<{ categories: Category[]; latest: JobCard[] }>("/api/public/index");

export const publicJob = (id: number) => get<JobDetail>(`/api/public/jobs/${id}`);

export function publicListing(cat: string | null, page = 1, q?: string, per = 50) {
  const p = new URLSearchParams({ limit: String(per), offset: String((page - 1) * per) });
  if (cat) p.set("cat", cat);
  if (q) p.set("q", q);
  return get<Listing>(`/api/public/jobs?${p}`);
}

export const publicSitemap = () =>
  get<{
    jobs: { slug: string; lastmod: string | null }[];
    categories: { slug: string; lastmod: string | null }[];
    latest?: string | null;
  }>("/api/public/sitemap");
