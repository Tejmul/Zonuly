"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { useEffect, useState } from "react";
import {
  Activity, Banknote, BookOpen, Briefcase, Building2, Calendar, ChevronDown, ChevronRight, Filter, Gauge, Globe, GraduationCap, Inbox, LayoutGrid,
  Mail, MessageSquare, MessageSquareWarning, MessagesSquare, Network, PanelLeft, Send, Settings, Star, Sun, Users, Workflow,
} from "lucide-react";
import { ThemeToggle } from "@/components/theme";
import { AccountMenu } from "@/components/sign-in-gate";
import { SearchBox } from "@/components/search-box";
import { useAccess } from "@/components/access";
import { useSidebar } from "@/components/frame";
import { Logo } from "@/components/logo";
import { useApi, type GmailSetup } from "@/lib/api";
import { useIsAdmin } from "@/components/admin-only";

type NavLink = { href: string; label: string; icon: typeof Sun; operatorOnly?: boolean; adminOnly?: boolean; also?: string[] };

// 2026-12-06 (master brief P8): five pages first — what to look at each morning, in that order.
// Everything that was in the menu before is still there, under "More".
// 2026-12-12 (his ask: "Today, Scrapers, and Funnel, these three things should be only shown to the admin, not to
// users"): a user's main menu is Opportunities, Apply and Report a problem; the admin (ZONULY_ADMIN_EMAILS) sees all.
const PRIMARY: NavLink[] = [
  { href: "/today", label: "Today", icon: Sun, adminOnly: true },
  // every source's verdict, last run, new items and errors (scrape_run, health.py)
  { href: "/scrapers", label: "Scrapers", icon: Gauge, adminOnly: true },
  { href: "/funnel", label: "Funnel", icon: Filter, adminOnly: true },
  // companies by the pay-first score (company_score.py) and, its second tab, Best bets (2026-12-12: one menu item,
  // "mix the Opportunity section and Best Bet sections so that the user can see")
  { href: "/opportunities", label: "Opportunities", icon: Banknote, also: ["/best-bets"] },
  // Today's 10 and the Applied / Skip / Not eligible buttons
  { href: "/apply", label: "Apply", icon: Briefcase },
  // 2026-12-12: the problem box as a page of its own, so nobody has to find the floating button
  { href: "/report", label: "Report a problem", icon: MessageSquareWarning },
];

// The order is the workflow: find companies (list or map) → the people at them →
// approve the drafts → watch what comes back. Roles live inside each company page.
const MORE: NavLink[] = [
  { href: "/dashboard", label: "Dashboard", icon: LayoutGrid },
  { href: "/companies", label: "Companies", icon: Building2 },
  { href: "/upskill", label: "Upskill", icon: GraduationCap },
  // The hand-picked list — a page of its own so it is never one filter among seven
  { href: "/lists/india-star", label: "★ India", icon: Star },
  { href: "/atlas", label: "Atlas", icon: Globe },
  // the knowledge graph as a map: what is complete, what is still being filled (graphmap.py)
  { href: "/graph", label: "Graph", icon: Network },
  { href: "/leads", label: "Leads", icon: Users },
  // the Slack/Discord rooms where a role is posted before it is listed (communities.py).
  // Found publicly and ranked; joining is his, by hand — the page says so.
  { href: "/communities", label: "Communities", icon: MessagesSquare },
  { href: "/queue", label: "Queue", icon: Inbox, operatorOnly: true },
  // The send pipeline end to end. 2026-11-12, after launch: the cold-email pages (queue,
  // outreach, calendar, tracker) are the operator's own outbox and leave the public site.
  { href: "/outreach", label: "Outreach", icon: Workflow, operatorOnly: true },
  // how each email would be written, before anything is drafted (outreach/proposal) — names real people
  { href: "/outreach/proposal", label: "Email proposal", icon: Mail, operatorOnly: true },
  // Replies is real inbound mail from real people; the public instance refuses it, so
  // the tab is not offered there rather than leading to a 403.
  { href: "/replies", label: "Replies", icon: MessageSquare, operatorOnly: true },
  { href: "/calendar", label: "Calendar", icon: Calendar, operatorOnly: true },
  { href: "/tracker", label: "Tracker", icon: Send, operatorOnly: true },
  // the hourly audit: is the scraping still filling fields, and is every channel answering?
  { href: "/health", label: "Scraping health", icon: Activity },
  // how all of it works — its own frame at /docs, with a sidebar and search
  { href: "/docs", label: "Docs", icon: BookOpen },
];

const LINKS: NavLink[] = [...PRIMARY, ...MORE];

// 2026-12-12 (his ask: "why are you even segregating it? … It should be the same thing"): a user's menu is one list,
// no "Main menu" / "More", in his order. The admin's menu above stays as it is ("Do not make any changes in the
// admin's order").
const USER_ORDER = [
  "/dashboard", "/companies", "/apply", "/opportunities", "/upskill", "/lists/india-star", "/atlas", "/graph", "/leads",
  "/communities", "/report", "/docs",
];
const PRIMARY_HREFS = new Set(PRIMARY.map((l) => l.href));

/* How many drafts wait for the user (2026-10-16: "I don't see any notification").
   Polled every minute, and at once when a review action anywhere fires the
   "zonuly:review-changed" event (app/(app)/outreach/_review). */
type ReviewCount = { waiting: number; approved_unsent: number; auto_approved_unsent: number };

function useReviewCount() {
  const { publicInstance } = useAccess();
  const path = usePathname();
  const { data, reload } = useApi<ReviewCount>(publicInstance ? null : "/api/outreach/review/count");
  useEffect(() => {
    if (publicInstance) return;
    const t = setInterval(() => void reload(), 60_000);
    const on = () => void reload();
    window.addEventListener("zonuly:review-changed", on);
    return () => {
      clearInterval(t);
      window.removeEventListener("zonuly:review-changed", on);
    };
  }, [publicInstance, reload]);
  // a page change is a cheap moment to refresh
  useEffect(() => {
    if (!publicInstance) void reload();
  }, [path, publicInstance, reload]);
  return data;
}

function QueueBadge({ count }: { count: ReviewCount | null }) {
  if (!count || count.waiting <= 0) return null;
  return (
    <span
      className="tnum ml-auto rounded-full bg-ink px-1.5 py-px text-[11px] font-semibold leading-4 text-on-ink"
      title={`${count.waiting} draft${count.waiting === 1 ? "" : "s"} waiting for your review`}
      aria-label={`${count.waiting} waiting for your review`}
    >
      {count.waiting}
    </span>
  );
}

function useLinks() {
  const path = usePathname();
  const { publicInstance } = useAccess();
  const isAdmin = useIsAdmin();
  const links = LINKS.filter((l) => !(l.operatorOnly && publicInstance) && !(l.adminOnly && !isAdmin)).map((l) => ({
    ...l,
    primary: PRIMARY_HREFS.has(l.href),
    // /companies/12 belongs to the atlas, so the atlas tab stays lit there
    // a deeper link of its own ("/outreach/proposal") wins over its parent ("/outreach")
    active: path === l.href || (path.startsWith(l.href + "/") && !LINKS.some((o) => o.href.startsWith(l.href + "/") && path.startsWith(o.href)))
      || (l.href === "/companies" && path.startsWith("/companies"))
      || (l.also ?? []).some((a) => path === a || path.startsWith(a + "/")),
  }));
  if (!isAdmin) {
    const byHref = new Map(links.map((l) => [l.href, l]));
    const flat = USER_ORDER.map((h) => byHref.get(h)).filter((l): l is (typeof links)[number] => Boolean(l));
    return { primary: flat, more: [] as typeof links, inMore: false, flat: true };
  }
  const primary = links.filter((l) => l.primary);
  const more = links.filter((l) => !l.primary);
  return { primary, more, inMore: more.some((l) => l.active) || path.startsWith("/settings"), flat: false };
}

/** "More" opens by itself on arriving at one of its own pages; otherwise it stays as the
 *  visitor left it while the app is open. */
function useMoreOpen(inMore: boolean): [boolean, () => void] {
  const [s, setS] = useState<{ chosen: boolean | null; inMore: boolean }>({ chosen: null, inMore });
  // arriving on a More page clears an earlier "closed" (state adjusted during render, not in an effect)
  if (s.inMore !== inMore) setS({ chosen: inMore ? null : s.chosen, inMore });
  const open = s.chosen ?? inMore;
  return [open, () => setS((x) => ({ ...x, chosen: !(x.chosen ?? x.inMore) }))];
}

type ShownLink = ReturnType<typeof useLinks>["primary"][number];

function SideLink({ l, review }: { l: ShownLink; review: ReviewCount | null }) {
  const Icon = l.icon;
  return (
    <Link
      href={l.href}
      aria-current={l.active ? "page" : undefined}
      className={`flex h-9 cursor-pointer items-center gap-2.5 rounded-lg px-2.5 text-[13.5px] font-medium transition-colors duration-150 ${
        l.active ? "bg-surface-2 text-ink" : "text-ink-2 hover:bg-surface-2 hover:text-ink"
      }`}
    >
      <Icon size={16} strokeWidth={1.8} className="shrink-0" />
      {l.label}
      {l.href === "/queue" ? <QueueBadge count={review} /> : null}
    </Link>
  );
}

function RowLink({ l, review }: { l: ShownLink; review: ReviewCount | null }) {
  return (
    <Link
      href={l.href}
      aria-current={l.active ? "page" : undefined}
      className={`shrink-0 cursor-pointer rounded-md px-3 py-1.5 text-[13px] transition-colors duration-150 ${
        l.active ? "bg-surface-2 font-medium text-ink" : "text-ink-2 hover:text-ink"
      }`}
    >
      {l.label}
      {l.href === "/queue" && review && review.waiting > 0 ? (
        <span className="tnum ml-1.5 rounded-full bg-ink px-1.5 text-[11px] font-semibold text-on-ink">{review.waiting}</span>
      ) : null}
    </Link>
  );
}

/* 2026-09-20: the nav moved from a row across the top to a sidebar, after the
   NextAdmin reference. On a laptop the sidebar holds the nine sections with icons
   and the sending status; below `lg` the same links go back to a scrolling row,
   because a 390px phone has no room for a column.
   2026-09-22: the hamburger in the top bar hides the sidebar so the page can be seen
   whole; black and white only — the active item is a grey pill with ink text. */

export function Sidebar() {
  const { primary, more, inMore, flat } = useLinks();
  const [moreOpen, toggleMore] = useMoreOpen(inMore);
  const review = useReviewCount();
  const onSettings = usePathname().startsWith("/settings");
  const { publicInstance } = useAccess();
  const { open } = useSidebar();
  const gmail = useApi<GmailSetup>(publicInstance ? null : "/api/gmail/status");
  // three states, not two: connected-but-dry-run is the normal state before launch, and
  // it used to read as "not connected" because only a live send mode counted
  const connected = !!gmail.data?.authorized;
  const live = gmail.data?.send_mode === "gmail" && connected;

  if (!open) return null;

  return (
    <aside className="sticky top-0 hidden h-dvh w-[236px] shrink-0 flex-col gap-6 overflow-y-auto border-r border-line bg-surface px-3.5 py-5 lg:flex">
      <Logo size={18} className="px-1.5 text-[15px]" />
      <nav aria-label="Sections" className="flex flex-col gap-0.5">
        {flat ? null : <div className="marginal px-2.5 pb-2">Main menu</div>}
        {primary.map((l) => <SideLink key={l.href} l={l} review={review} />)}
        {flat ? null : <>
        <button
          type="button"
          onClick={toggleMore}
          aria-expanded={moreOpen}
          aria-controls="nav-more"
          className="mt-3 flex h-8 cursor-pointer items-center gap-1.5 rounded-lg px-2.5 text-left hover:bg-surface-2"
        >
          {moreOpen ? <ChevronDown size={13} className="text-ink-3" /> : <ChevronRight size={13} className="text-ink-3" />}
          <span className="marginal">More</span>
          {!moreOpen ? <QueueBadge count={review} /> : null}
        </button>
        <div id="nav-more" className={`${moreOpen ? "flex" : "hidden"} flex-col gap-0.5`}>
          {more.map((l) => <SideLink key={l.href} l={l} review={review} />)}
        {/* Settings is the operator's own setup — Gmail, config, his resume — so not on the public site */}
        {!publicInstance && <Link
          href="/settings"
          aria-current={onSettings ? "page" : undefined}
          className={`mt-2 flex h-9 cursor-pointer items-center gap-2.5 rounded-lg px-2.5 text-[13.5px] font-medium transition-colors ${
            onSettings ? "bg-surface-2 text-ink" : "text-ink-2 hover:bg-surface-2 hover:text-ink"
          }`}
        >
          <Settings size={16} strokeWidth={1.8} className="shrink-0" />
          Settings
        </Link>}
        </div>
        </>}
      </nav>

      {!publicInstance ? (
        <div className="mt-auto rounded-xl border border-line p-3.5">
          <h3 className="flex items-center gap-2 text-[13px] font-semibold">
            <Mail size={14} className="text-ink-2" />
            {live ? "Sending is live" : connected ? "Gmail connected · dry run" : "Gmail not connected"}
          </h3>
          <p className="mt-1 mb-3 text-[12px] leading-relaxed text-ink-2">
            {live
              ? `Approved emails leave from ${gmail.data?.address ?? "your Gmail"} inside the daily cap.`
              : connected
                ? `Signed in as ${gmail.data?.address ?? "your Gmail"}; replies are read back. Nothing leaves the machine until you switch sending to live.`
                : "Drafts are written and gated, but nothing leaves the machine until Gmail is connected."}
          </p>
          <Link href="/settings" className="btn-ink w-full">
            {connected ? "Sending settings" : "Connect Gmail"}
          </Link>
        </div>
      ) : null}
    </aside>
  );
}

export function AppNav() {
  const { primary, more, inMore, flat } = useLinks();
  const [moreOpen, toggleMore] = useMoreOpen(inMore);
  const review = useReviewCount();
  const { open, toggle } = useSidebar();
  const { publicInstance } = useAccess();

  return (
    <header className="sticky top-0 z-30 border-b border-line bg-paper/85 backdrop-blur-md">
      <div className="px-4 sm:px-6">
        <div className="flex h-14 items-center gap-3 sm:gap-4">
          <button
            type="button"
            onClick={toggle}
            aria-pressed={open}
            aria-label={open ? "Hide the menu" : "Show the menu"}
            title={open ? "Hide the menu" : "Show the menu"}
            className="hidden h-9 w-9 shrink-0 cursor-pointer place-items-center rounded-md border border-line text-ink-2 transition-colors hover:bg-surface-2 hover:text-ink lg:grid"
          >
            <PanelLeft size={15} />
          </button>
          <Logo size={18} className={`shrink-0 text-[13px] ${open ? "lg:hidden" : ""}`} />
          <div className="min-w-0 flex-1">
            <SearchBox />
          </div>
          <div className="ml-auto flex shrink-0 items-center gap-2">
            {!publicInstance && (
              <Link
                href="/settings"
                className={`cursor-pointer rounded-md px-2 py-1.5 text-[13px] text-ink-2 transition-colors hover:text-ink sm:px-3 ${open ? "lg:hidden" : ""}`}
              >
                Settings
              </Link>
            )}
            <AccountMenu />
            <ThemeToggle />
          </div>
        </div>

        {/* Below lg — or whenever the sidebar is hidden — the sections are a row of
            their own: sharing the top bar with the search field gave every link too
            little room. */}
        <nav
          aria-label="Sections"
          className={`scrollbar-none -mx-4 flex items-center gap-1 overflow-x-auto px-4 pb-2 ${open ? "lg:hidden" : ""}`}
        >
          {primary.map((l) => <RowLink key={l.href} l={l} review={review} />)}
          {flat ? null : <button
            type="button"
            onClick={toggleMore}
            aria-expanded={moreOpen}
            aria-controls="row-more"
            className="ml-1 flex shrink-0 cursor-pointer items-center gap-1 rounded-md border border-line px-2.5 py-1 text-[13px] text-ink-2 hover:text-ink"
          >
            More {moreOpen ? <ChevronDown size={13} /> : <ChevronRight size={13} />}
            {!moreOpen && review && review.waiting > 0 ? (
              <span className="tnum ml-1 rounded-full bg-ink px-1.5 text-[11px] font-semibold text-on-ink">{review.waiting}</span>
            ) : null}
          </button>}
        </nav>
        {moreOpen && !flat ? (
          <nav
            id="row-more"
            aria-label="More sections"
            className={`scrollbar-none -mx-4 flex items-center gap-1 overflow-x-auto border-t border-line px-4 py-1.5 ${open ? "lg:hidden" : ""}`}
          >
            {more.map((l) => <RowLink key={l.href} l={l} review={review} />)}
          </nav>
        ) : null}
      </div>
    </header>
  );
}
