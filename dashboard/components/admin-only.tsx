"use client";

/*  The admin's pages (2026-12-12, his ask: "Today, Scrapers, and Funnel … should be only shown to the admin, not to
 *  users"). The admin is ZONULY_ADMIN_EMAILS (/api/auth/me says `admin`); on a laptop with no sign-in, the one local
 *  user is. The menu leaves these pages out for everyone else, and a user who opens one by its address is pointed to
 *  the pages that are theirs. */

import Link from "next/link";
import { useMe } from "@/lib/auth";

export function useIsAdmin(): boolean {
  const { data: me } = useMe();
  return Boolean(me?.user?.admin) || me?.auth_required === false;
}

export function AdminOnly({ children }: { children: React.ReactNode }) {
  const { data: me } = useMe();
  const isAdmin = useIsAdmin();
  if (!me) return null;                          // who is asking is not known yet: show nothing rather than flash
  if (isAdmin) return <>{children}</>;
  return (
    <div className="mx-auto max-w-md px-6 py-20 text-center">
      <p className="text-[14px] font-medium text-ink">This page is for the ZoNuLy team.</p>
      <p className="mt-2 text-[13px] leading-relaxed text-ink-3">
        Your places are <Link href="/opportunities" className="underline underline-offset-2">Opportunities</Link> and{" "}
        <Link href="/apply" className="underline underline-offset-2">Apply</Link>.
      </p>
    </div>
  );
}
