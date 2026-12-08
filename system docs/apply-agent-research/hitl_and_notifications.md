# Human-in-the-loop pause/resume for the apply agent, and free phone notification channels

Context for the report writer: the target app is Python 3.12 + FastAPI (:8000) + SQLite on an 8 GB Mac, launchd as the
only scheduler, a Next.js dashboard, and also a public instance (zonuly.tejmul.in). $0 budget, no new heavy infra,
no local model. Research date 2026-12-09. Tool-call budget was ~15, so some sub-questions are left as gaps.

## Q1. Durable HITL patterns — which adds the least weight?

### Takeaway
Every framework option (LangGraph interrupt, OpenAI Agents SDK RunState, Pydantic AI deferred tools, DBOS recv) still
needs the app to persist something and resume it with a key; none removes the need for a "pending question" table.
For a small FastAPI + SQLite + launchd app, a hand-rolled status column in SQLite (needs_answer → ready → filled →
awaiting_review → submitted) is the lightest and fits the existing tick model; DBOS is the lightest "real" durable
engine (a pip library on SQLite), Temporal is the heaviest (a separate server process).

### Cited Findings
**LangGraph `interrupt()` + checkpointer**
- `interrupt()` inside a node pauses execution, saves state through the checkpointer and returns a JSON-serializable payload to the caller; you resume by invoking again with `Command(resume=...)`, whose value becomes the return value of `interrupt()` — [LangGraph interrupts docs](https://docs.langchain.com/oss/python/langgraph/interrupts)
- Requires a checkpointer and a `thread_id`; the same `thread_id` must be reused to resume ("persistent cursor"); a `SqliteSaver` is available from `langgraph.checkpoint.sqlite`, e.g. `SqliteSaver(sqlite3.connect("tool-approval.db", check_same_thread=False))` — [LangGraph interrupts docs](https://docs.langchain.com/oss/python/langgraph/interrupts)
- On resume "the runtime restarts the entire node from the beginning", so code before the interrupt runs again; "Side effects called before interrupt must be idempotent"; do not wrap `interrupt()` in a bare try/except; interrupt order must be stable (index-based matching); avoid `while True` loops with interrupt inside one node — [LangGraph interrupts docs](https://docs.langchain.com/oss/python/langgraph/interrupts)
- Parallel branches that interrupt at once are resumed with a map of interrupt id → value (`Command(resume=resume_map)`) — [LangGraph interrupts docs](https://docs.langchain.com/oss/python/langgraph/interrupts)

**OpenAI Agents SDK (Python)**
- Tools marked `needs_approval=True` (or an async predicate) pause the run; `result.interruptions` lists `ToolApprovalItem`s; `result.to_state()` gives a `RunState`; `state.approve()/reject()` then `Runner.run(agent, state)` resumes — [OpenAI Agents SDK HITL](https://openai.github.io/openai-agents-python/human_in_the_loop/)
- `RunState` serializes with `to_json()/to_string()` and restores with `from_json()/from_string()` "possibly in a different process"; serialized state includes app context, so treat it as sensitive — [OpenAI Agents SDK HITL](https://openai.github.io/openai-agents-python/human_in_the_loop/)
- Long-running approvals guidance: keep the snapshot server-side and send reviewers only opaque IDs; never accept replacement state from the client; make each resume "an atomic, owner-checked transition so a snapshot can't be resumed twice"; approval doesn't guarantee exactly-once, use idempotency keys; store a version marker with the state — [OpenAI Agents SDK HITL](https://openai.github.io/openai-agents-python/human_in_the_loop/)
- Note: this SDK's approval model is about approving tool calls, not about asking a free-text question; a "question" would have to be modelled as a tool whose arguments carry the question.

**Pydantic AI deferred tools**
- `requires_approval=True` on a tool, or raise `ApprovalRequired` inside it; output type must include `DeferredToolRequests`; resume with a new run passing `deferred_tool_results=DeferredToolResults(...)` plus the original `message_history` — [Pydantic AI deferred tools](https://pydantic.dev/docs/ai/tools-toolsets/deferred-tools/)
- The app must persist state: pending requests "can't be rebuilt from the message history"; docs say store the conversation (`ConversationTypeAdapter.dump_json()`), keyed by `conversation_id` — [Pydantic AI deferred tools](https://pydantic.dev/docs/ai/tools-toolsets/deferred-tools/)
- Durable waiting is delegated to engines (Temporal, AWS Lambda durable functions, Absurd); and "approval is not an access-control boundary" — authenticate the endpoint — [Pydantic AI deferred tools](https://pydantic.dev/docs/ai/tools-toolsets/deferred-tools/)

**DBOS (durable execution library)**
- A workflow can wait on `DBOS.recv()` for a message sent with `DBOS.send(workflow_id, message, topic)`; recv returns None on timeout; DBOS's own docs show a human-approval step implemented this way — [DBOS docs (Python programming guide)](https://docs.dbos.dev/python/programming-guide); [DBOS notifications (Mintlify mirror)](https://www.mintlify.com/dbos-inc/dbos-transact-py/guides/notifications)
- DBOS uses SQLite by default with no configuration, but recommends Postgres for production; `recv` must not be called inside a step or outside a workflow — [DBOS prompting guide](https://docs.dbos.dev/python/prompting); [DBOS on PyPI](https://pypi.org/pypi/dbos)
- A `suspend` option (so a waiting workflow doesn't hold memory) requires DBOS Transact Enterprise — [DBOS notifications (Mintlify mirror, unverified against docs.dbos.dev)](https://www.mintlify.com/dbos-inc/dbos-transact-py/guides/notifications)

**Temporal**
- `temporal server start-dev` is in-memory by default; `--db-filename` makes it persist to a SQLite file; the dev server is "not intended for production use" — [Temporal CLI server reference](https://docs.temporal.io/cli/server); one user reported startup timeouts with the SQLite file on a slow disk — [Temporal community thread](https://community.temporal.io/t/dev-server-fails-to-start-error-context-deadline-exceeded/10707)

### Inferences
- Weight ranking for this app (lightest first): (1) hand-rolled SQLite state machine — zero new deps, matches launchd ticks, crash-safe by construction because every step re-reads status; (2) DBOS — one pip package on SQLite, but its workflows must run inside a long-lived process, which conflicts with "launchd runs short ticks"; (3) LangGraph + SqliteSaver — adds langgraph + langchain-core, and the "node restarts from the top" rule means browser actions before the interrupt replay on resume; (4) OpenAI Agents SDK / Pydantic AI — only help if the agent loop itself is built on them, and they still leave persistence and the notifier to you; (5) Temporal — a second always-on server process on an 8 GB machine, not justified.
- The real pause point for form filling is not mid-browser-session: since the browser may be closed and resume may be hours later, the robust design is "extract all questions first, store them, close the browser; refill from scratch once all answers exist". That makes framework checkpointing of the browser state pointless — the durable state is just (application_id, status, list of question_ids) plus the answer bank.
- Suggested tables (inference): `apply_job(id, role_id, status, blocked_on_count, filled_snapshot_path, reviewed_at, submitted_at)`, `apply_question(id, apply_job_id, field_label, field_type, options_json, canonical_question_id)`, `answer_bank(canonical_question_id, canonical_text, answer, answer_type, scope [global|company|role], created_at, source=human|resume|derived)`, `pending_ask(canonical_question_id, channel, message_id, asked_at, answered_at)`. A job flips needs_answer → ready when its blocked_on_count reaches 0 (computed by a join, or a trigger on answer_bank insert). Status transitions should be atomic UPDATE … WHERE status = 'x' (the same "owner-checked transition" OpenAI recommends against double resume).

### Gaps
- Hatchet was not researched (budget); it requires a server (Postgres-backed) per general knowledge, so likely heavier than DBOS — unverified.
- I did not verify DBOS's behaviour on SQLite under concurrent writers (the existing jobhunter.db already has many writers) — it should use its own SQLite file, not jobhunter.db.
- LangGraph package name `langgraph-checkpoint-sqlite` not confirmed from the page fetched.

## Q2. Batching and deduping questions; answer-bank prior art

### Takeaway
The best-documented commercial answer bank (Simplify Copilot) reuses a saved answer only on an *exact* question match,
stores answers per browser (older FAQ), and warns that reused answers may contain stale company names/dates. Semantic
dedupe ("Willing to relocate?" vs "Open to relocation?") is not documented by any vendor I could verify — it would be
our own addition.

### Cited Findings
- Simplify: Copilot fills a saved answer "when the exact same application question appears again"; AI-generated answers can also be saved and reused when the exact same question appears; you update a saved answer by editing it the next time that question appears — [Simplify help: Answer application questions with Copilot](https://help.simplify.jobs/articles/7306766); [Simplify help: essay questions](https://help.simplify.jobs/articles/7306766-answering-essay-questions-with-copilot)
- Simplify older FAQ: custom-question answers are "automatically saved in this browser only" — [Simplify: Saving Custom Questions](https://help.simplify.jobs/article/18-saving-custom-questions) (older page; may be out of date)
- Simplify advises checking reused answers because they may contain old company names, dates and other details — [Simplify help](https://help.simplify.jobs/articles/7306766)

### Inferences
- Batch flow (inference): (1) for every queued application, open the form, extract all fields (label, type, options, required) and close the browser; (2) resolve each field against facts (resume/profile) and the answer bank; (3) cluster the unresolved questions across all applications; (4) ask the user once per cluster; (5) on answer, write to the bank and flip every job whose last blocker cleared to `ready`; (6) fill + snapshot + review.
- Dedupe without a local model (CLAUDE.md forbids Ollama): cheap first pass = normalise text (lowercase, strip punctuation/company name, synonyms map such as relocate/relocation) + option-set equality for select/radio fields; second pass = one OpenRouter LLM call that maps new questions to existing `canonical_question_id`s or proposes a new canonical question, behind the existing ledger. Embeddings via an API are possible but an LLM clustering call per batch is simpler at this volume.
- Store answer *scope* and *type*: "Are you authorised to work in X?" is country-scoped; "Why do you want to work at {company}?" is company-scoped and must never be reused verbatim (exactly Simplify's stale-company-name warning). Yes/No + select fields should store the canonical value and map to each form's option labels at fill time.
- Question text with interpolated values (salary expectations, notice period) should be stored as structured facts (number + currency) rather than prose.

### Gaps
- Jobright, LazyApply, and similar tools: no verifiable public documentation on how they store or match answers was found within budget.
- No public evidence that any vendor does semantic (non-exact) matching; absence not proven.

## Q3. Free notification + two-way reply channels without a public webhook

### Takeaway
Telegram is the clear fit: the bot pulls replies with `getUpdates` long polling (an outbound request from the Mac, no
public URL), supports inline buttons and a ForceReply text prompt, and is free. ntfy is good for one-way alerts but its
reply path (http action button) needs a server the phone can reach, and public ntfy.sh topics are only protected by the
topic name. Web Push from the dashboard PWA works on iOS 16.4+ only when installed to the Home Screen and needs the
public instance as the reply target. WhatsApp costs money; Pushover is a one-time $4.99 per platform and one-way.

### Cited Findings
**Telegram Bot API**
- `getUpdates`: "Use this method to receive incoming updates using long polling"; `timeout` = "Timeout in seconds for long polling. Defaults to 0, i.e. usual short polling"; an update is confirmed "as soon as getUpdates is called with an offset higher than its update_id"; "This method will not work if an outgoing webhook is set up"; updates "will not be kept longer than 24 hours" — [Telegram Bot API](https://core.telegram.org/bots/api)
- Inline button `callback_data`: "1-64 bytes"; after a press "Telegram clients will display a progress bar until you call answerCallbackQuery" — [Telegram Bot API](https://core.telegram.org/bots/api)
- ForceReply: "Upon receiving a message with this object, Telegram clients will display a reply interface to the user"; useful to "create user-friendly step-by-step interfaces without having to sacrifice privacy mode" — [Telegram Bot API](https://core.telegram.org/bots/api)
- Download limit for files the bot receives: "The maximum file size to download is 20 MB" — [Telegram Bot API](https://core.telegram.org/bots/api)
- Common pattern for the 64-byte limit: store the real payload server-side and put a short key in `callback_data` (python-telegram-bot's `arbitrary_callback_data` does this) — [python-telegram-bot discussion #3122](https://github.com/python-telegram-bot/python-telegram-bot/discussions/3122); [Telegram bug tracker thread](https://bugs.telegram.org/c/10668/2)

**ntfy**
- Up to three action buttons per notification; types view, broadcast (Android only), http, copy; the http action "sends HTTP POST/GET/PUT request when the action button is tapped", default POST, with optional `body` and `headers` — [ntfy publish docs](https://docs.ntfy.sh/publish/)
- Attachments on ntfy.sh: max 15 MB, 100 MB total per visitor, expire after 3 hours — [ntfy publish docs](https://docs.ntfy.sh/publish/)
- Privacy: "Because there is no sign-up, the topic is essentially a password" — [ntfy publish docs](https://docs.ntfy.sh/publish/); "If you don't have ACLs set up, the topic name is your password"; ntfy.sh logs "contain topic names and IP addresses"; for sensitive messages, "run your own server"; messages cached 12h by default — [ntfy FAQ](https://docs.ntfy.sh/faq/)
- FAQ does not mention end-to-end encryption — [ntfy FAQ](https://docs.ntfy.sh/faq/)
- iOS: "The iOS is very bare bones and quite frankly a little buggy"; instant delivery is "Android only" — [ntfy FAQ](https://docs.ntfy.sh/faq/)
- Free limits: ntfy.sh is free "without signup"; default rate limit "60 requests as a burst, and then 1 request per 10 seconds" — [ntfy FAQ](https://docs.ntfy.sh/faq/). Conflict: the FAQ says "I may also offer paid plans in the future", while third-party listings show paid tiers (Supporter ~$5–6/mo with reserved topics) and say reserved topics are paid-only — [Toolradar ntfy pricing](https://toolradar.com/tools/ntfy/pricing); the FAQ is likely stale. A "250 messages/day" free figure appears only in a third-party review and is unverified — [ntfy terms](https://docs.ntfy.sh/terms/)

**Web Push (PWA) on iOS**
- iOS/iPadOS 16.4+: a web app "that has been added to the Home Screen" can request permission; manifest `display` must be standalone or fullscreen; permission request must be "in response to direct user interaction"; "You do not need to be a member of the Apple Developer Program"; push servers should allow `*.push.apple.com`; standards-based Push API + Notifications API + Service Workers — [WebKit blog: Web Push for Web Apps on iOS and iPadOS](https://webkit.org/blog/13878/web-push-for-web-apps-on-ios-and-ipados/)

**Pushover**
- One-time $4.99 per platform (iOS, Android, Desktop), 30-day trial per platform, no subscription for individuals — [Pushover pricing](https://pushover.net/pricing); [Pushover support: cost](https://support.pushover.net/i8-cost)

**WhatsApp Cloud API**
- Per-message billing for template messages since 2025-07-01; non-template (free-form) messages free only within the 24-hour customer-service window since 2024-11-01 — [Meta: Pricing on the WhatsApp Business Platform](https://developers.facebook.com/docs/whatsapp/pricing)
- Third parties report service messages in the window become billable from 2026-10-01; not confirmed on Meta's page — [WATI](https://support.wati.io/en/articles/16954666-whatsapp-business-platform-api-pricing-changes-service-messages-and-click-to-message-ads); [Freshdesk](https://support.freshdesk.com/support/solutions/articles/50000011590-whatsapp-pricing-model); contested in [Meta developer community](https://developers.facebook.com/community/threads/1328420532772816/)

### Inferences
- Ranking for "ask a question on the phone, get the answer back, $0, no public webhook from the home Mac":
  1. **Telegram bot, long polling** — two-way, free, outbound-only. Use inline keyboards for yes/no/select questions (callback_data = short `pending_ask` id), ForceReply for free-text answers (match the reply's `reply_to_message.message_id` to the stored ask). A launchd job (or the FastAPI process) calls `getUpdates?timeout=50` in a loop; because unconfirmed updates persist up to 24 h, a Mac that sleeps for a few hours still gets the answers on wake — but anything older than 24 h is lost, so the bot should re-ask unanswered questions daily. Restrict the bot to one `chat_id` (the user's) and ignore all others.
  2. **Web Push to the dashboard PWA + answer page on the public instance** — free, native-feeling, the reply is a form on zonuly.tejmul.in, which the local Mac then pulls. Works only after installing the PWA to the Home Screen on iOS; more code (VAPID keys, service worker, subscription storage).
  3. **ntfy (self-host or ntfy.sh)** — fine for one-way "3 questions waiting" pings with a `view` action opening the dashboard; the `http` action needs an endpoint reachable from the phone (the public instance, not the home Mac). Never put question text that reveals personal data into a public ntfy.sh topic.
  4. **Email** (existing Zoho SMTP no-reply@tejmul.in for sign-in codes) — free and already wired, but parsing replies means IMAP polling an inbox; slower UX.
  5. **Pushover** — $4.99 one-time, one-way; **WhatsApp** — paid per message, business verification; **Discord** — not researched (gateway bots also connect outbound, so they would work without a public URL, but unverified here).
- Whichever channel, the notification should carry only a question and an opaque id; the answer is written back to the local `answer_bank` by the poller, never via a third party storing the resume.

### Gaps
- Telegram Bot API rate limits (commonly cited ~30 msg/s global, 1 msg/s per chat) were not found in the fetched portion of the docs — unverified.
- Discord bot / webhook two-way details not researched.
- Web Push action buttons on iOS Safari (whether `actions` in `showNotification` are honoured) not confirmed; the WebKit post does not mention them.
- Email reply parsing approaches (IMAP IDLE, Gmail API push) not researched.
- ntfy iOS with a self-hosted server: older docs describe relaying via ntfy.sh (`upstream-base-url`) for instant iOS delivery; not confirmed in the FAQ fetched.

## Q4. Review-before-submit UX

### Takeaway
No prior-art source was gathered within budget; recommendations below are design inferences consistent with the
agent-SDK guidance on reviewing exact arguments and preventing double execution.

### Cited Findings
- Show reviewers the arguments the action will actually receive (Pydantic AI exposes `validated_args` for approval UIs) — [Pydantic AI deferred tools](https://pydantic.dev/docs/ai/tools-toolsets/deferred-tools/)
- Make each resume an atomic, owner-checked transition so it can't run twice; use idempotency keys for side effects — [OpenAI Agents SDK HITL](https://openai.github.io/openai-agents-python/human_in_the_loop/)
- Telegram can send the review screenshot as a photo with inline Approve/Edit buttons (inline keyboards + callback queries) — [Telegram Bot API](https://core.telegram.org/bots/api)

### Inferences
- Review payload per application: (a) a full-page screenshot of the filled form taken just before the submit click; (b) a table of field → value → source (resume / answer bank #id / human on date / generated), with generated and newly-human-answered values highlighted; (c) the resume file and cover note attached. One-tap Approve submits; Edit opens the dashboard page for that job.
- This mirrors the project's existing outreach rule (manual review, approved_by "human" + hash of the draft): store a hash of the field values + screenshot at review time and refuse to submit if the re-filled form differs from what was approved (forms can change between fill and submit, or the page may need re-filling after a browser restart).
- Because the browser may be closed between fill and approval, "submit" will usually mean re-open, re-fill from stored values, compare hash to the approved one, then click submit — so filling must be deterministic from the stored values.
- Batch the review: one daily digest ("7 applications ready") with per-item approve, rather than seven separate pings.

### Gaps
- No sourced prior art (Simplify, Jobright, LazyApply, browser-agent products) on their review screens was collected.

## Q5. Security

### Takeaway
The main leak risks are (1) a public ntfy.sh topic, whose name is the only secret and which the operator logs, and
(2) serialized agent state, which contains app context. Keep resume data local, send only questions and opaque ids,
lock the bot to one chat id, and keep tokens in .env.

### Cited Findings
- ntfy.sh topic name acts as the password without ACLs; server logs contain topic names and IPs; self-host for sensitive data — [ntfy FAQ](https://docs.ntfy.sh/faq/); [ntfy publish docs](https://docs.ntfy.sh/publish/)
- Serialized RunState includes approvals, pending tool calls, arguments and app context — "treat it as sensitive"; send reviewers only opaque IDs — [OpenAI Agents SDK HITL](https://openai.github.io/openai-agents-python/human_in_the_loop/)
- "Approval is not an access-control boundary" — authenticate the endpoint and enforce authorization in the tool — [Pydantic AI deferred tools](https://pydantic.dev/docs/ai/tools-toolsets/deferred-tools/)
- Telegram bots in privacy mode only receive commands, replies to their messages and mentions — [Telegram Bot API](https://core.telegram.org/bots/api)

### Inferences
- Telegram: bot token in `.env` (same as the X cookies today), never in the repo; accept updates only from the stored owner `chat_id`; callback_data = random short id, not the question or answer; messages pass through Telegram's servers (not end-to-end encrypted for bots), so questions should avoid salary numbers, addresses, phone numbers where possible — or say "Question #42 waiting — answer in dashboard".
- If an answer page is on the public instance, it must sit behind the existing sign-in lock (email code), and the local Mac should pull answers from it rather than the public box pushing into the Mac.
- Keep the answer bank in the local SQLite DB (it inherits the nightly single backup); do not copy it to the public instance's snapshot unless the user asks.

### Gaps
- Telegram's own data-retention terms for bot messages not researched.
