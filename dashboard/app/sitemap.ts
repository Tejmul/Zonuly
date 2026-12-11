/*  /sitemap.xml (2026-12-11): the landing page, the job index, every browse page with roles and every public role.
 *  Rebuilt hourly; a role that closes drops out (and its page answers 404). */

import type { MetadataRoute } from "next";
import { publicSitemap, SITE_URL } from "@/lib/public-api";

export const revalidate = 3600;

export default async function sitemap(): Promise<MetadataRoute.Sitemap> {
  const now = new Date();
  const base: MetadataRoute.Sitemap = [
    { url: SITE_URL, lastModified: now, changeFrequency: "weekly", priority: 1 },
    { url: `${SITE_URL}/jobs`, lastModified: now, changeFrequency: "hourly", priority: 0.9 },
  ];
  let data: Awaited<ReturnType<typeof publicSitemap>> = null;
  try {
    data = await publicSitemap();
  } catch {
    return base;          // the backend asleep at build time: the next hourly rebuild lists the roles
  }
  if (!data) return base;
  return [
    ...base,
    ...data.categories.map((c) => ({
      url: `${SITE_URL}/jobs/${c}`, lastModified: now, changeFrequency: "daily" as const, priority: 0.8,
    })),
    ...data.jobs.map((j) => ({
      url: `${SITE_URL}/jobs/${j.slug}`,
      lastModified: j.lastmod ? new Date(j.lastmod) : now,
      changeFrequency: "weekly" as const,
      priority: 0.6,
    })),
  ];
}
