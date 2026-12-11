"use client";

/*  Opportunities and Best bets are one menu item (2026-12-12, his ask: "mix the Opportunity section and Best Bet
 *  sections so that the user can see"): both pages carry these two tabs, and the menu's Opportunities stays lit on
 *  either. */

import Link from "next/link";
import { usePathname } from "next/navigation";
import { cn } from "@/lib/utils";

const TABS = [
  { href: "/opportunities", label: "Companies by pay", hint: "Companies by the pay-first score: the best open role's pay" },
  { href: "/best-bets", label: "Best bets", hint: "Where an offer is most likely, and every role by its selection odds" },
];

export function OpportunityTabs() {
  const path = usePathname();
  return (
    <nav aria-label="Opportunities" className="mb-5 inline-flex rounded-sm border border-line p-0.5">
      {TABS.map((t) => {
        const on = path === t.href || path.startsWith(t.href + "/");
        return (
          <Link key={t.href} href={t.href} title={t.hint} aria-current={on ? "page" : undefined}
            className={cn("h-8 rounded-sm px-3.5 text-[13px] leading-8 transition-colors",
              on ? "bg-ink font-medium text-on-ink" : "text-ink-2 hover:text-ink")}>
            {t.label}
          </Link>
        );
      })}
    </nav>
  );
}
