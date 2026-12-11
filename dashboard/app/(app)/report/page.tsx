"use client";

/*  Report a problem — the menu's way in to the problem box (2026-12-12, his ask: "i could not see the report a problem
 *  option or a page can you make one"). The same form as the bottom-right button (components/problem-box.tsx); the
 *  report says which page the user came from. */

import Link from "next/link";
import { lastPage, ReportForm, useCanReport } from "@/components/problem-box";
import { PageHead } from "@/components/shell";
import { Empty, Panel } from "@/components/ui/primitives";

export default function ReportPage() {
  const { me, canReport } = useCanReport();
  return (
    <div className="max-w-2xl">
      <PageHead
        title="Report a problem"
        description="Something broken, confusing, or missing? Tell us — a screenshot helps. We'll email you when it's resolved."
      />
      {me && !canReport ? (
        <Empty title="Sign in to send a report." />
      ) : (
        <Panel className="px-5 py-5">
          <ReportForm active page={lastPage} roomy />
        </Panel>
      )}
      <p className="mt-4 text-[12.5px] text-ink-3">
        Your reports and where each one stands are on your <Link href="/profile" className="underline underline-offset-2">Profile</Link>.
      </p>
    </div>
  );
}
