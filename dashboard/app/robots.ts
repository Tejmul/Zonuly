/*  /robots.txt (2026-12-11): the landing page and the public job pages are for every crawler, AI search included;
 *  the signed-in app is not (it only redirects a crawler to the sign-in page). */

import type { MetadataRoute } from "next";
import { SITE_URL } from "@/lib/public-api";

const PRIVATE = [
  "/apply", "/atlas", "/best-bets", "/calendar", "/communities", "/companies", "/dashboard", "/funnel", "/graph",
  "/health", "/leads", "/lists", "/opportunities", "/outreach", "/queue", "/replies", "/roles", "/scrapers",
  "/settings", "/today", "/tracker", "/upskill", "/docs", "/login", "/zapi/",
];

/* AI search and answer engines, named so the intent is plain: they may read the public pages */
const AI_CRAWLERS = [
  "GPTBot", "OAI-SearchBot", "ChatGPT-User", "ClaudeBot", "Claude-SearchBot", "Claude-User", "PerplexityBot",
  "Perplexity-User", "Google-Extended", "Applebot-Extended", "Bingbot", "DuckAssistBot",
];

export default function robots(): MetadataRoute.Robots {
  return {
    rules: [
      { userAgent: "*", allow: ["/", "/jobs"], disallow: PRIVATE },
      { userAgent: AI_CRAWLERS, allow: ["/", "/jobs", "/llms.txt"], disallow: PRIVATE },
    ],
    sitemap: `${SITE_URL}/sitemap.xml`,
    host: SITE_URL,
  };
}
