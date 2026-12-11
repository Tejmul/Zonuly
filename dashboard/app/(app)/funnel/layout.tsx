import { AdminOnly } from "@/components/admin-only";

/* 2026-12-12: an admin's page — users do not see it in the menu, and opening it by address points them elsewhere. */
export default function Layout({ children }: { children: React.ReactNode }) {
  return <AdminOnly>{children}</AdminOnly>;
}
