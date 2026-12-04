"use client";

/*  Who approves an email, said in the words of the mode the API is in (review issue 12,
 *  2026-12-05). outreach.review_mode is "manual" (you click Approve on each exact draft; the
 *  rules may only reject) or "auto" (the rules approve). Every page that says who approves says
 *  it through this, so the Dashboard and the Docs can never claim the other mode. Until /api/health
 *  answers it says the safe thing: manual is the default.
 */

import { useApi, type Health } from "@/lib/api";

export function useReviewMode(): "manual" | "auto" {
  const { data } = useApi<Health>("/api/health");
  const m = data?.review_mode;
  return m && !("error" in m) && m.mode === "auto" ? "auto" : "manual";
}

/** One sentence: who approves, now. */
export function ReviewModeSentence() {
  const mode = useReviewMode();
  return mode === "manual" ? (
    <>Review mode is <strong>manual</strong>: nothing is sent until you click Approve on that exact draft — an
      edit after approving needs a new Approve. The review rules (<code>outreach/autoreview.py</code>) may only
      reject a draft, every rejection and its reason in <code>logs/autoreview.log</code>.</>
  ) : (
    <>Review mode is <strong>auto</strong>: every cold draft is approved or rejected by written rules
      (<code>outreach/autoreview.py</code>), every verdict and its reason in <code>logs/autoreview.log</code>; you can
      still edit, approve or reject in the Queue.</>
  );
}

/** The refusals that hold in both modes, for the guarantees. */
export function ReviewModeRefusals() {
  return (
    <>In either mode the sender refuses a lead whose name is quarantined, an address that is not proved, a role
      that is not a fresher role, and a company whose description is marked missing.</>
  );
}
