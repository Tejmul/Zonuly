"use client";

/*  The user's round picture (2026-12-12, his ask: "dont show any email show a small profile icon where user add
 *  image"). Their picture if they added one on the Profile page, else the first letter of their name, else a plain
 *  person icon — never the email address. */

import { UserRound } from "lucide-react";
import { avatarUrl, type Profile } from "@/lib/reports";
import { cn } from "@/lib/utils";

export function Avatar({ profile, size = 28, className }: { profile?: Profile | null; size?: number; className?: string }) {
  const initial = profile?.name?.trim().charAt(0).toUpperCase();
  return (
    <span
      className={cn("inline-flex shrink-0 items-center justify-center overflow-hidden rounded-full border border-line-strong bg-surface-2 text-ink-2", className)}
      style={{ width: size, height: size, fontSize: Math.round(size * 0.42) }}
    >
      {profile?.avatar ? (
        // eslint-disable-next-line @next/next/no-img-element -- a private picture behind sign-in
        <img src={avatarUrl(profile.avatar)} alt="" className="h-full w-full object-cover" />
      ) : initial ? (
        <span className="font-medium">{initial}</span>
      ) : (
        <UserRound size={Math.round(size * 0.55)} />
      )}
    </span>
  );
}
