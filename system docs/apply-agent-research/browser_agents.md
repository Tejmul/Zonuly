# Browser-automation agents and job-application bots for an "Apply" agent (research notes, 2026-12-09)

Scope note: a mid-task update from the user said the model is **not** limited to free models. Claude (Anthropic API, including computer use), Claude Agent SDK + Playwright MCP, or any API may be used. These notes therefore weight the **mechanics** most heavily: reaching the form, filling every field type, uploading the resume, multi-step pages, pausing for a human, and submitting. Free-tier limits are kept only as a cost footnote.

Repo metadata (stars, licence, language, last push, latest release) was pulled live with `gh api repos/<owner>/<repo>` on 2026-12-09. It is cited as the GitHub repo URL.

## 1. General browser agents: maturity, licence, how they drive the page, model needs, HITL

### Takeaway
Four tools are actively maintained and open source: browser-use (Python, MIT, 123k stars), Playwright MCP (TS, Apache-2.0, 40.8k stars), Stagehand (TS + Python, MIT, 26k stars) and Skyvern (Python, AGPL-3.0, 23.6k stars). Of these, **Playwright MCP is the most direct fit**. It reads the page as an accessibility-tree snapshot and has dedicated `browser_file_upload`, `browser_select_option`, `browser_fill_form` and `browser_handle_dialog` tools. It plugs straight into Claude Code or the Claude Agent SDK, which is exactly how ApplyPilot already applies to jobs. LaVague is effectively dead (no push since 2025-01). Agent-E is low-activity.

### Cited findings

**Live repo snapshot (2026-12-09)**

| Tool | Stars | Licence | Lang | Last push | Latest release |
|---|---|---|---|---|---|
| browser-use | 123,068 | MIT | Python | 2026-12-08 | 1.0.12 (2026-12-08) — [repo](https://github.com/browser-use/browser-use) |
| Playwright MCP | 40,784 | Apache-2.0 | TS | 2026-12-07 | v0.0.86 (2026-11-18) — [repo](https://github.com/microsoft/playwright-mcp) |
| vercel-labs/agent-browser | 55,884 | Apache-2.0 | Rust | 2026-12-08 | v0.45.0 (2026-11-25) — [repo](https://github.com/vercel-labs/agent-browser) |
| Stagehand | 26,288 | MIT | TS | 2026-12-08 | 3.7.4 (2026-11-18) — [repo](https://github.com/browserbase/stagehand) |
| Skyvern | 23,646 | AGPL-3.0 | Python | 2026-12-08 | v1.0.58 (2026-11-15) — [repo](https://github.com/Skyvern-AI/skyvern) |
| Nanobrowser | 14,512 | Apache-2.0 | TS (Chrome ext.) | 2026-12-04 | v0.3.0 (2026-10-15) — [repo](https://github.com/nanobrowser/nanobrowser) |
| LaVague | 6,403 | Apache-2.0 | Python | **2025-01-21 (stale)** | none — [repo](https://github.com/lavague-ai/LaVague) |
| browser-use/workflow-use | 4,279 | AGPL-3.0 | Python | 2026-12-06 | v0.2.11 (2025-11-19) — [repo](https://github.com/browser-use/workflow-use) |
| AgentQL (tinyfish-io) | 1,520 | MIT | Python | 2026-12-01 | none — [repo](https://github.com/tinyfish-io/agentql) |
| Agent-E (EmergenceAI) | 1,259 | MIT | Python | 2026-05-04 | none — [repo](https://github.com/EmergenceAI/Agent-E) |

**browser-use (Python)**
- v1.x describes itself as "one persistent REPL, the browser-harness helpers and raw Chrome DevTools Protocol (CDP)". The model writes Python that runs against Chrome. `mode='ultrafast'` "acts on accessibility-tree ids". Screenshots are used by the judge unless `use_vision=False`. — [browser-use README](https://github.com/browser-use/browser-use)
- LLMs: `ChatOpenAI` with `base_url` for any OpenAI-compatible server, `ChatAnthropic`, `ChatGoogle`, and any Pydantic AI model string (e.g. `groq:llama-3.3-70b-versatile`). The default `bu-4.0` and `ChatBrowserUse` are paid gateways. — [README](https://github.com/browser-use/browser-use)
- File upload: files are passed via `Agent(task, workspace=...)` and set with `upload_file(selector, path)`. — [README](https://github.com/browser-use/browser-use)
- Dropdowns: the docs list `get_dropdown_options(index)` and `select_dropdown_option(index, option_value)`. — [tessl registry copy of browser-use docs](https://tessl.io/registry/tessl/pypi-browser-use/files/docs/browser-actions.md)
- Open issue: an upload fails with an error when attaching to a file input, in both the API and manual chat session. I found no resolution. — [mirror of browser-use issue #11](https://kzserverkenguru.duckdns.org/browser-use/browser-use-python/issues/11) (low-quality mirror; treat as anecdotal)
- Human in the loop: not a built-in state machine. The official docs show a custom `@tools.action` `ask_human(question)` that calls `input()` and returns the answer as the action result. — [browser-use custom tools docs](https://docs.browser-use.com/open-source/customize/tools/add.md), [basics](https://docs.browser-use.com/open-source/customize/tools/basics.md). Human approval for sensitive steps appears in the README only as an **enterprise** add-on. — [README](https://github.com/browser-use/browser-use)
- Telemetry is on by default. Turn it off with `ANONYMIZED_TELEMETRY=false`. — [README](https://github.com/browser-use/browser-use)
- Default `Browser()` is a paid cloud browser ($0.06/browser-hour). Use `Browser('chromium')` or `Browser('chrome')` to run locally. — [README](https://github.com/browser-use/browser-use)

**Playwright MCP (Microsoft)**
- It drives the page through "structured accessibility snapshots, bypassing the need for screenshots or visually-tuned models". Vision and coordinate clicks are opt-in via `--caps vision`. — [playwright-mcp README](https://github.com/microsoft/playwright-mcp)
- Form tools:
  - `browser_file_upload` takes absolute paths; "If omitted, file chooser is cancelled".
  - `browser_select_option` takes a `values` array.
  - `browser_fill_form` takes a `fields` array to "Fill multiple form fields".
  - `browser_handle_dialog` handles dialogs.
  - `browser_find` is "cheaper than capturing the whole snapshot".
  - Source: [README](https://github.com/microsoft/playwright-mcp); [file-upload tool doc](https://playwright.dev/mcp/tools/file-upload)
- Browser state:
  - The default profile is persistent, so cookies and logins survive between runs.
  - `--isolated` discards state on close.
  - Extension mode attaches to a running Chrome or Edge.
  - Microsoft states it "is **not** a security boundary".
  - Requires Node 20+.
  - The README says "CLI invocations are more token-efficient" than MCP.
  - Source: [README](https://github.com/microsoft/playwright-mcp)

**Stagehand (Browserbase)**
- Primitives are `act`, `observe` and `extract`, using "hybrid accessibility-tree trimming". Actions can be cached, and "self-healing" refreshes an action when the site changes. A Python SDK installs with `pip install stagehand`; its parity with the TS SDK is not stated. Local runs need Chrome. MIT. — [Stagehand README](https://github.com/browserbase/stagehand)
- Browserbase ships an "agent with human in loop" template that uses a custom `askHuman` tool: the agent pauses, asks, then resumes. — [Browserbase template](https://www.browserbase.com/templates/agent-with-human-in-loop)

**Skyvern (self-hosted)**
- It "relies on Vision LLMs to learn and interact with the websites" via a swarm of agents on Playwright. — [Skyvern README](https://github.com/Skyvern-AI/skyvern)
- Self-hosting:
  - Python 3.11–3.13.
  - The pip quickstart uses SQLite.
  - Docker Compose bundles Postgres, the API and the UI.
  - LLMs: OpenAI, Anthropic, Azure, Bedrock, Gemini, Ollama, OpenRouter, and any OpenAI-compatible endpoint via liteLLM.
  - Source: [README](https://github.com/Skyvern-AI/skyvern)
- Claims:
  - "SOTA performance on the WebBench benchmark with a 64.4% accuracy".
  - "best performing agent on WRITE tasks", meaning form-filling-type tasks.
  - "natively capable of filling out form inputs".
  - A job-application example and demo are linked.
  - Source: [README](https://github.com/Skyvern-AI/skyvern)
- Human in the loop: live viewport streaming lets you watch and intervene. It supports 2FA (TOTP, email, SMS) and password managers. — [README](https://github.com/Skyvern-AI/skyvern)
- AGPL-3.0. "Anti-bot measures" exist only in the managed cloud. — [README](https://github.com/Skyvern-AI/skyvern)

**Anthropic computer use (pixel-level driver)**
- Current: `computer_toolset_20260801` (no beta header) for the Claude 5-family models. Earlier versions are `computer_20251124` and `computer_20250124`, both behind beta headers. Members include `screenshot`, `zoom`, click, drag, `scroll`, `type`, `key` and `wait`. "Coordinates are in screenshot pixels". — [Claude computer use docs](https://platform.claude.com/docs/en/agents-and-tools/tool-use/computer-use-tool)
- Cost per screenshot: "roughly 1,000–1,800 input tokens each". — [docs](https://platform.claude.com/docs/en/agents-and-tools/tool-use/computer-use-tool)
- Limitations Anthropic states:
  - "Some UI elements (such as dropdowns and scrollbars) might be tricky for Claude to manipulate using mouse movements". The workaround is keyboard shortcuts.
  - "Claude sometimes acts as if its actions succeeded without explicitly checking their results".
  - Source: [docs](https://platform.claude.com/docs/en/agents-and-tools/tool-use/computer-use-tool)
- Anthropic recommends a human confirm "tasks requiring affirmative consent, such as … agreeing to terms of service". Submitting an application with consent checkboxes falls under that. — [docs](https://platform.claude.com/docs/en/agents-and-tools/tool-use/computer-use-tool)
- Claude in Chrome prompt-injection rates:
  - August 2025 pilot: 23.6% attack success unmitigated, 11.2% with mitigations. — [Anthropic, Piloting Claude for Chrome](https://www.anthropic.com/news/claude-for-chrome)
  - November 2025: about 1–2.4% for an adaptive attacker on the 4.5-era models. — [Anthropic prompt-injection defenses](https://www.anthropic.com/research/prompt-injection-defenses)
  - Simon Willison called the 11.2% residual "catastrophic". — [Simon Willison](https://feeds.simonwillison.net/2025/Aug/26/piloting-claude-for-chrome)
  - Job postings are third-party text, so this applies.

**Benchmarks (reliability context)**
- Online-Mind2Web (300 live tasks, human eval) — [Xue et al., "An Illusion of Progress?"](https://arxiv.org/html/2504.01382v4):

  | Agent | Success rate | Base model |
  |---|---|---|
  | SeeAct | 30.7% | GPT-4o |
  | Agent-E | 28.0% | GPT-4o |
  | Browser Use | 30.0% | GPT-4o |
  | Claude Computer Use 3.5 | 29.0% | |
  | Claude Computer Use 3.7 | 56.3% | |
  | OpenAI Operator | 61.3% | |

  - Most agents "do not outperform the simple SeeAct agent".
  - A search agent scored 51% on WebVoyager but 22% on Online-Mind2Web.
  - One listed failure is "not clicking the 'Submit' button after filling out a form".
- Later leaderboard runs of the Browser-Use scaffold on Online-Mind2Web — [HAL paper](https://arxiv.org/pdf/2510.11977), [Princeton HAL](https://hal.cs.princeton.edu/online_mind2web):
  - Claude Sonnet 4: 40.0%
  - Claude 3.7 Sonnet: 39.3%
  - Gemini 2.0 Flash: 29.0%

### Inferences
- For a Python 3.12 app the cleanest option is the Claude Agent SDK, or a plain Anthropic tool loop, driving **Playwright MCP**. Snapshots come from the accessibility tree, `browser_file_upload` puts the PDF into the `input[type=file]` with no OS dialog, and a persistent profile keeps Workday logins. ApplyPilot is a working proof of this stack (see section 2).
- Pure screenshot computer use is the weakest fit for forms. Anthropic itself flags dropdowns, unverified success and token cost. Keep it as a fallback for canvas or visual-only widgets.
- browser-use is the strongest Python-native library, but v1's README now leans hard on its paid gateway and cloud. Pin a version, use a local browser and turn off telemetry. Its HITL is a custom tool you write yourself, which is easy.
- Skyvern has the best form-filling claims and native HITL, but it is AGPL, vision-first and heavier (Postgres + UI stack in Docker). It is a poor fit for an 8 GB machine that also runs the pipeline.
- No general agent's benchmark measures ATS forms directly. 30–60% success on generic live tasks means an unattended LLM agent will fail a meaningful share of applications. A per-field verify step and a human stop before submit are required, not optional.

### Gaps
- No sourced RAM/CPU figures for any of these on an 8 GB Mac. A rough estimate, not sourced, is one Chromium window (several hundred MB) plus a Python or Node process. Skyvern's Docker stack adds Postgres. This needs a local measurement.
- I did not verify Nanobrowser's README (model list, HITL) this session. The repo description only says it uses "your real, logged-in browser".
- I did not verify Stagehand's OpenAI-compatible, OpenRouter or Groq support from its README (the fetched page did not state it).
- AgentQL's free-tier limits were not checked.
- There is no ATS-specific benchmark for any agent.

## 2. Job-apply-specific open-source projects

### Takeaway
Two projects are relevant: **AIHawk** (now `feder-cr/Jobs_Applier_AI_Agent`, 32.8k stars) and **ApplyPilot** (1.9k stars, AGPL). AIHawk is the cautionary tale: LinkedIn restricted its author, he received legal threats, and he stripped all LinkedIn features. It has since pivoted to a semi-commercial tool. ApplyPilot is the closest existing blueprint: Claude Code + Playwright MCP fills the ATS forms, with a `--dry-run` that fills without submitting. JobSpy is a scraper, not an applier.

### Cited findings
- **AIHawk** ([repo](https://github.com/feder-cr/Jobs_Applier_AI_Agent); MIT; 32,776 stars; pushed 2026-12-02; release "jobs-latest" 2026-11-04):
  - It now searches about 38 public sources, scores postings 1–5, then "a real Firefox opens the company's form, fills every required field, attaches your CV and sends".
  - On Mac it "cannot send applications yet".
  - It asks users for an OrcaRouter key via a referral link.
  - It does not document how custom questions are answered.
- AIHawk history:
  - The author removed all LinkedIn features after legal threats and a platform ban, "effectively neutering it". — [ERE newsletter](https://newsletter.ere.net/p/what-it-means-to-apply-for-a-job-is-changing-0c55)
  - LinkedIn restricted the developer in September 2024. — [Business Insider](https://www.businessinsider.nl/a-free-ai-tool-can-help-you-apply-to-hundreds-of-jobs-per-day-users-said-there-are-risks-but-theyre-worth-it/)
  - LinkedIn told 404 Media that automated tools are not allowed. One user applied to 2,843 roles with it. — [404 Media](https://404media.co/i-applied-to-2-843-roles-the-rise-of-ai-powered-job-application-bots)
  - The ERE figures are secondary. I did not fetch the 404 Media article on the removal itself.
- **ApplyPilot** ([repo](https://github.com/Pickle-Pixel/ApplyPilot); AGPL-3.0; 1,897 stars; last push 2026-03-08, which may be slowing):
  - Six stages: discover (5 boards, 48 Workday portals, 30 career sites), enrich, score, tailor the resume, cover letter, auto-apply.
  - "Claude Code drives the browser through the Playwright MCP server", which "navigates forms, uploads documents, answers screening questions".
  - `--dry-run` fills without submitting.
  - Scoring and tailoring use a Gemini key (free tier 15 RPM / 1M tokens/day per its README).
  - CAPTCHAs fail "gracefully" unless you add a paid CapSolver key.
  - It installs `python-jobspy` with `--no-deps`.
- **JobSpy** ([repo](https://github.com/speedyapply/JobSpy); MIT; 4,982 stars; v1.5.0 2026-11-20): a jobs *scraper* for LinkedIn, Indeed, ZipRecruiter, Glassdoor, SEEK, Naukri and others. It does not fill forms.
- **workday-application-automation** exists as a Workday-specific open-source repo. I did not assess it. — [GitHub](https://github.com/ahdibiaymen/workday-application-automation)
- **BeamApply**, an open-source Firefox add-on, claims to pick locations from Greenhouse typeahead dropdowns. Not verified. — [AMO listing](https://addons.mozilla.org/en-US/firefox/addon/beamapply/)

### Inferences
- The legal and ban risk sits with *platforms with logins* (LinkedIn Easy Apply), not company ATS forms. Applying on Greenhouse, Lever or Ashby pages is the normal candidate path. This matches ZoNuLy's rule against personal-account automation.
- ApplyPilot's architecture (Claude Code + Playwright MCP + dry-run) is effectively the design under consideration. Reading its apply prompt and code would save design time. AGPL matters only if code is copied and served.
- Mass auto-submit is what drew the AIHawk backlash. A stop-before-submit gate is both safer and in line with the project's review-gate guarantee.

### Gaps
- No public post-mortem data on AIHawk or ApplyPilot success or failure rates per ATS.
- How ApplyPilot's prompt handles custom questions and EEO fields (it needs a code read).

## 3. Deterministic alternative: per-ATS adapters plus an LLM only for free text

### Takeaway
Greenhouse and Ashby publish a **machine-readable schema of each posting's application form**: fields, types, required flags and options. An adapter can know every blank before opening the page. Lever exposes only standard fields; its custom questions are not in the API. Workday has no public form schema, an account per employer, and 6–12 pages, so it is the case that needs an LLM agent and a human.

### Cited findings
- **Greenhouse**:
  - `GET boards-api.greenhouse.io/v1/boards/{board}/jobs/{id}?questions=true` returns a `questions` array (custom questions with `required`, options, `free_form`) plus `location_questions`. — [Greenhouse Job Board API](https://developers.greenhouse.io/job-board.html)
  - POSTing an application needs the employer's API key (Basic Auth). Greenhouse "will not confirm the inclusion of required fields". — [Greenhouse API docs (GitHub)](https://github.com/grnhse/greenhouse-api-docs/blob/4dab9c1b6465d0c4db795f275a21b2e428dd3643/source/includes/job-board/_applications.md)
- Greenhouse location is a typeahead: "As the applicant types, the app makes a call to the Google Places Autocomplete API". — [Greenhouse support: Map Location Field](https://support.greenhouse.io/hc/en-us/articles/360004392812-Map-Location-Field)
- Autofill tools commonly fail on contact fields, custom questions, location autocomplete widgets and EEOC radio groups. This is a vendor claim. — [QuickForm blog](https://www.quickform.pro/blog/autofill-greenhouse-chrome-extension)
- **Ashby**:
  - `jobPosting.info` returns the form spec: a `fields` array of `{field:{id,type,path,title}, isRequired}`.
  - Types: String, Email, File, Date, Number, Boolean, LongText, ValueSelect, MultiValueSelect, Phone, Score, SocialLink.
  - Submission is via `applicationForm.submit`. File fields need a `file.createFileUploadHandle` handle.
  - Source: [Ashby custom careers page guide](https://developers.ashbyhq.com/docs/creating-a-custom-careers-page)
- **Lever**:
  - The postings API does not "Expose custom questions built into your job postings".
  - POST needs an employer API key.
  - Required fields are `name` and `email`. Optional: `resume`, `phone`, `org`, `urls`, `comments`, consent and others.
  - Rate limit: 2 POST/s.
  - Source: [lever/postings-api](https://github.com/lever/postings-api)
- **Workday**:
  - One account per employer tenant. — [JobWizard](https://jobwizard.ai/blog/why-workday-creates-a-new-account-for-every-company)
  - 6–12 page multi-step flows with per-tenant screener questions. — [FastApply dev.to](https://dev.to/fastapply/how-to-beat-workday-applications-in-2026-the-ats-everyone-hates-and-how-to-auto-fill-it-36n6)
  - Claims of anti-bot detection come from competing vendors. — [scale.jobs](https://blog.scale.jobs/cheap-ai-apply-tools-fail-workday-applications)
  - All are vendor or practitioner sources; I found no primary Workday documentation.
- **React-select comboboxes**:
  - They are not native `<select>`, so Playwright `selectOption()` does not work. The approach is to type, wait for `[role=option]`, then click. — [hashnode guide](https://hashnode-hub.vercel.app/posts/67c579ed1ff6f099f5a4c7a8)
  - Click-then-click without waiting for the listbox is "very flaky". — [Retool community](https://community.retool.com/t/playwright-testing-select-option/61587)
- **File upload**: target `input[type=file]` directly rather than the visible button; that is the fix agents need. — [dev.to: agent filled every field but could not attach images](https://dev.to/mxhlix/my-agent-filled-in-every-field-on-the-form-it-could-not-attach-the-three-images-23kh)

### Inferences
- Best design is a hybrid:
  1. Fetch the Greenhouse or Ashby form schema via the keyless public posting API. Applying through the API needs the employer's key, so fill the hosted page instead.
  2. Map standard fields deterministically.
  3. Use an LLM only for custom free-text questions and to map choices to options.
  4. Drive the hosted page with Playwright (`set_input_files`, a type-and-pick combobox helper, `check()` for radios and checkboxes).
  5. Snapshot the filled form for human review and stop before submit.
- Use an LLM agent (Playwright MCP + Claude) only for unknown career pages and Workday.
- Lever needs a page read (DOM or accessibility snapshot) to find its custom cards. Its standard fields are fixed.
- I could not confirm from sources whether the Greenhouse and Ashby *public* GET endpoints for questions and form definitions are keyless. Greenhouse's GET is documented as public; Ashby's auth is unstated.

### Gaps
- No quantitative study of how standard Greenhouse, Lever and Ashby forms are across employers (share of custom questions, widget types). Sample real postings to measure this.
- Workday has no primary documentation on application submission or bot detection.
- I could not confirm Greenhouse's current hosted-form markup (`job-boards.greenhouse.io`, react-select class names) from a source.

## 4. Token cost per application: screenshots vs DOM or accessibility tree

### Takeaway
Accessibility-tree or DOM snapshots are roughly 10x cheaper per page than screenshots in practitioner tests. Anthropic puts a computer-use screenshot at about 1,000–1,800 input tokens. History accumulation dominates long loops. A deterministic adapter uses tokens only for the custom-question answers.

### Cited findings
- Screenshot cost:
  - About 1,000–1,800 input tokens per computer-use screenshot, and loops "accumulate screenshots quickly". — [Claude docs](https://platform.claude.com/docs/en/agents-and-tools/tool-use/computer-use-tool)
  - About 5,000 vision tokens versus about 500 accessibility-tree tokens per page. — [Opera Neon article](https://www.opera.com/ai/articles/how-many-tokens-is-your-browser-agent-burning)
- Snapshot size and growth:
  - Snapshot tokens re-sent each step compound across the loop. — [dev.to measurement](https://dev.to/nitai_aharoni_1006318cb51/what-a-browser-mcp-snapshot-actually-costs-i-measured-it-46if)
  - "Why does Playwright MCP use so many tokens". — [ITNEXT](https://itnext.io/why-does-playwright-mcp-use-so-many-tokens-da56b6dbd2db)
  - Snapshot formatting choices change token cost by 51–79%. — [dev.to](https://dev.to/kuroko1t/how-accessibility-tree-formatting-affects-token-cost-in-browser-mcps-n2a)
- Tool comparisons:
  - Vercel agent-browser is about 15x cheaper than Playwright MCP on one task (100k to 7k tokens). — [dev.to](https://dev.to/davekurian/vercels-agent-browser-is-15x-cheaper-than-playwright-mcp-and-thats-not-the-most-interesting-part-3ian)
  - Playwright MCP exposes about 25 tools (about 17.9k characters of definitions). — [kfchou](https://kfchou.github.io/agent-web-browsing-tools/)
  - All of these are self-run vendor or practitioner benchmarks, not replicated.
- Free tier, for reference if used: OpenRouter `:free` models allow 20 req/min and 50 req/day, or 1,000/day after $10 of lifetime credit purchases. — [OpenRouter limits](https://openrouter.ai/docs/api/reference/limits.md)

### Inferences
- A Greenhouse form in about 3 pages of snapshots, 15–40 agent steps, and accumulating history plausibly runs into tens of thousands to around 100k input tokens per application with an MCP agent. That estimate is inferred, not measured. With prompt caching on Claude, cost per application is cents rather than dollars.
- Pre-filling deterministically and sending only custom questions to the LLM cuts this to a few thousand tokens.

### Gaps
- No published per-application token figure for an ATS form with any agent. Measure it on a sample of 10 real postings per ATS.
