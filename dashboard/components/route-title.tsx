"use client";

/*  One tab title per page in the signed-in app (2026-12-11: every page was "ZoNuLy — the referral atlas").
 *  These pages are behind sign-in and closed to crawlers (app/robots.ts), so the title is for the reader's tabs
 *  and history; the public pages set theirs on the server. */

import { usePathname } from "next/navigation";
import { useEffect } from "react";

const TITLES: Record<string, string> = {
  dashboard: "Dashboard", today: "Today", apply: "Apply", atlas: "Atlas", "best-bets": "Best bets",
  calendar: "Calendar", communities: "Communities", companies: "Companies", funnel: "Funnel", graph: "Graph",
  health: "Health", leads: "Leads", lists: "Lists", opportunities: "Opportunities", outreach: "Outreach",
  queue: "Queue", replies: "Replies", roles: "Roles", scrapers: "Scrapers", settings: "Settings",
  tracker: "Tracker", upskill: "Upskill", accounts: "Accounts",
};

export function RouteTitle() {
  const path = usePathname();
  useEffect(() => {
    const first = path.split("/").filter(Boolean)[0] ?? "";
    const name = TITLES[first];
    if (name) document.title = `${name} · ZoNuLy`;
  }, [path]);
  return null;
}
