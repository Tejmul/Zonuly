/*  The public job pages' frame (2026-12-11): readable without signing in, by people and by search engines.
 *  A plain header and footer — none of the signed-in shell, which reads the visitor's session and private data.
 */

import Link from "next/link";
import type { Metadata } from "next";
import { Logo } from "@/components/logo";
import { ThemeToggle } from "@/components/theme";

export const metadata: Metadata = {
  title: { default: "Software jobs for freshers and early-career engineers", template: "%s · ZoNuLy jobs" },
};

export default function JobsLayout({ children }: { children: React.ReactNode }) {
  return (
    <div className="flex min-h-dvh flex-col bg-paper text-ink">
      <header className="border-b border-line">
        <nav className="mx-auto flex max-w-5xl items-center justify-between gap-4 px-5 py-3.5" aria-label="Main">
          <Logo size={18} className="text-[13px]" />
          <div className="flex items-center gap-1 text-[13px]">
            <Link href="/jobs" className="rounded-md px-3 py-2 font-medium opacity-80 hover:opacity-100">
              Jobs
            </Link>
            <Link href="/jobs/remote-jobs-india" className="hidden rounded-md px-3 py-2 font-medium opacity-80 hover:opacity-100 sm:inline">
              Remote
            </Link>
            <Link href="/jobs/visa-sponsorship-jobs" className="hidden rounded-md px-3 py-2 font-medium opacity-80 hover:opacity-100 sm:inline">
              Visa sponsorship
            </Link>
            <Link href="/login?mode=signup" className="ml-1 rounded-md border border-line-strong px-3.5 py-2 font-medium hover:bg-surface-2">
              Find a referrer
            </Link>
            <ThemeToggle />
          </div>
        </nav>
      </header>
      <main className="mx-auto w-full max-w-5xl flex-1 px-5 py-8">{children}</main>
      <footer className="border-t border-line">
        <div className="mx-auto flex max-w-5xl flex-wrap items-center justify-between gap-3 px-5 py-5 text-[12.5px] text-ink-muted">
          <span>
            Every role is read from the company&apos;s own job board and links straight to its application. ZoNuLy
            then finds who there could refer you.
          </span>
          <span className="flex gap-4">
            <Link href="/" className="hover:text-ink">About ZoNuLy</Link>
            <Link href="/jobs" className="hover:text-ink">All jobs</Link>
          </span>
        </div>
      </footer>
    </div>
  );
}
