import { OpportunityTabs } from "@/components/opportunity-tabs";

/* 2026-12-12: Opportunities and Best bets are one menu item, two tabs. */
export default function Layout({ children }: { children: React.ReactNode }) {
  return (
    <>
      <OpportunityTabs />
      {children}
    </>
  );
}
