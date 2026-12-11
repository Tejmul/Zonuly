import type { Metadata } from "next";

/* 2026-12-11: its own title, and kept out of search results (robots.ts also closes it to crawlers) */
export const metadata: Metadata = {
  title: "Sign in",
  robots: { index: false, follow: true },
  alternates: { canonical: "/login" },      // its own address, not the home page's (inherited from the root layout)
};

export default function LoginLayout({ children }: { children: React.ReactNode }) {
  return children;
}
