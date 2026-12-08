# Apply-flow mechanics: from a job link to a submitted application

Scope: how existing tools and open-source projects get from a job URL to a submitted application (Apply button, redirects/iframes, field mapping, React-safe filling, resume upload, multi-step, submit/CAPTCHA/security code/account walls, confirmation), and a comparison of (A) server-side Playwright/patchright on the Mac, (B) a browser extension in the user's own Chrome, (C) an AI computer-use / browser-use driver. Research date 2026-12-09; ~28 tool calls. Most technical evidence comes from open-source repos and PRs (community code, not vendor specs). Vendor internals of Simplify/Jobright/LazyApply are not public.

## Q1. How do autofill extensions (Simplify, Jobright, LazyApply, Huntr, Teal) detect the ATS and fill fields, and which open-source extensions can be studied?

### Takeaway
Commercial extensions do not publish their internals. Simplify documents only that Copilot auto-detects a supported form and fills from the user's profile, and that the user still clicks Submit. Open-source extensions (2025–2026) all use the same recipe: a hostname allowlist plus DOM signals to pick a per-ATS adapter; label discovery through `<label for>`, `aria-labelledby`, fieldset legend and placeholder; a rules/answer-bank/LLM mapper with confidence scores; React-safe value commits (native value setter plus synthetic events); `DataTransfer` for the resume; and a "needs you" list for anything unfilled. Most never click Submit.

### Cited Findings
**Commercial tools (what is documented)**
- Simplify Copilot uses the Simplify profile (experience, education, skills, contact, uploaded resumes) as its data source, "detects the application form automatically when you open a supported job", and starts matching fields. A site counts as supported when the Simplify popup appears. — [Simplify help: Installing and setting up Copilot](https://help.simplify.jobs/articles/1749022-installing-and-setting-up-copilot)
- Simplify says Copilot autofills on "over 100 job boards and application portals including Workday, Greenhouse, iCIMS, Taleo, Avature, Lever, and SmartRecruiters". — [simplify.jobs/autofill](https://simplify.jobs/autofill)
- Third-party (unverified) accuracy estimates for Simplify: about 70% of fields on Workday after a rebuild, 40–50% on iCIMS/Taleo, 85–90% on Greenhouse/Lever/Ashby. Simplify has not confirmed these numbers, and they come from a competitor-style review site. — [Resumly Simplify review 2026](https://resumly.ai/answers/simplify-jobs-review)
- Simplify saves custom-question answers and re-fills them "when the exact same application question appears again". It tells users to "review each answer … before you submit". Fields stay empty when "the form is unsupported or the profile lacks the necessary information". — [Simplify help: Answer application questions with Copilot](https://help.simplify.jobs/articles/7306766)
- Copilot fills but does not submit; "you still click Submit on every application" (third-party review). — [Resumly review](https://resumly.ai/answers/simplify-jobs-review)
- I found no primary documentation of the internals of Jobright, LazyApply, Huntr or Teal.

**Open-source extensions worth studying (GitHub, 2025–2026)**
- **tso_autofiller** (tarunravisankar). Detection requires an allowlisted hostname (`*.myworkdayjobs.com`, `*.myworkday.com`, `*.myworkdaysite.com`, `*.greenhouse.io`, `*.lever.co`, `*.ashbyhq.com`) AND application DOM signals (headings, controls, Workday `data-automation-id`). Login and search pages are excluded. Adapters resolve "company adapter → platform adapter → generic base", and the base is never matched by host alone. Text commit sequence: "focus, keydown, beforeinput, the native value setter, a real InputEvent, keyup, change, then blur and focusout", with React's value tracker cleared first because "a bare value assignment leaves Workday's own model empty." Status colours: green = filled, dashed amber = assumed answer to confirm, solid amber = needs review, red = skipped. Required-but-empty fields are reported as blockers that name the missing profile field. Rule: "The extension never clicks Submit, Apply, Next, or Continue." Only the top-level document is handled: no cross-origin frames, no closed shadow roots. Greenhouse/Lever/Ashby adapters are "modelled from their published form structure and tested against fixtures, not against live postings." — [tso_autofiller](https://github.com/tarunravisankar/tso_autofiller)
- **Autofill Jobs / reverse-engineered-jobright** (danishhraza). Local-only, no LLM. Per-ATS adapters live in `src/adapters/`, with a generic Next/Submit/Apply fallback in `src/engine/nav.ts`. Question text comes from the label, `aria-labelledby`, fieldset legend, Workday `formField-*` and nearby text. Answers come from rules (`answers.ts`), the answer bank and learned answers, each with a confidence score. `match.ts` scores yes/no, decline and alternate wording. Async dropdowns: "types, waits for options to load, picks the closest match, and verifies." Unfilled fields get retries, then an orange outline and a "Needs you" side-panel entry. It never auto-answers consent checkboxes, cover letters or free-text essays. AI answers are "only suggested, never filled, when the model isn't sure". On Workday it clicks Save and Continue per page and "stops at Review". — [reverse-engineered-jobright](https://github.com/danishhraza/reverse-engineered-jobright)
- **job_app_filler** (berellevy; fork by ogungbadeshalom). Each field type is a class with a static `XPATH`; `autoDiscover` registers matches; a `MutationObserver` rescans for fields added later. Answers are keyed by page/section/field-type/field-name path in extension localStorage. On events: "For text fields it's onChange, but for text fields that have frontend validation, it's onBlur." Filling runs in an *injected* (main-world) script because the content script is "sandboxed from any custom js on the webpage". Workday is only partly supported, which the fork attributes to closed shadow roots. — [berellevy/job_app_filler](https://github.com/berellevy/job_app_filler); [ogungbadeshalom fork](https://github.com/ogungbadeshalom/job-app-filler)
- Others in the same family: universal-job-autofill (MIT; Workday, Greenhouse, Lever, Ashby; no paid APIs), job-autofill-india (MV3, local profile, Naukri/Greenhouse/Lever/Workday, "never auto-submits"), JobPilot (Groq + Vercel backend), ritsth/job-autofill-extension (per-ATS adapters, flags visa-sponsorship requirements). — [universal-job-autofill](https://github.com/hejazi-zarkawi/universal-job-autofill); [job-autofill-india](https://github.com/manju1807/job-autofill-india); [JobPilot](https://github.com/snehi1234/JobPilot); [ritsth](https://github.com/ritsth/job-autofill-extension)

**Field discovery, LLM mapping and file upload inside an extension (DataTransfer)**
- An LLM-mapping extension (dev.to, Mar 6, year not shown) injects via `chrome.scripting.executeScript`. It opens every `[role="combobox"]` with simulated mouse/keyboard events and waits 300 ms to harvest ARIA listbox options. At 200 ms, options were missing about 30% of the time on Lever, Ashby and Greenhouse; at 300 ms, near zero. Label fallback chain: `for` label → parent label → `aria-label` → placeholder → name/id. Gemini 2.5 Flash, constrained by a JSON schema, returns a fill plan. Option matching: lowercase, alphanumeric-only exact match, then substring. Text fields: native setter, then `input` + `change`. Native select: `selectedIndex` + `change`. React-Select: type, wait, click the option. Radios/checkboxes: click the matching label. Resume: fetch as ArrayBuffer → `File` → `DataTransfer.items.add` → `input.files = dt.files` → dispatch `change`. Opening dropdowns before scraping "works on about 90% of forms". Lever and Ashby split one job across a description URL and an `/apply` URL. — [dev.to: I got tired of filling out the same form](https://dev.to/rahul_talatala/i-got-tired-of-filling-out-the-same-form-50-times-so-i-built-an-ai-to-do-it-4jfj)
- Setting `value` on a file input does nothing. The working route is assigning `files` from a `DataTransfer` and firing a bubbling `change`. — [dev.to: Programmatically setting file inputs](https://dev.to/code_rabbi/programmatically-setting-file-inputs-in-javascript-2p7i)
- React dedupes input/change events against its internal value tracker, so the workaround is the native prototype setter followed by a dispatched event. — [facebook/react#10135](https://github.com/facebook/react/issues/10135)
- Content scripts run in an isolated world. To reach page-world handlers, inject a main-world script. — [WXT content scripts docs](https://wxt.dev/guide/essentials/content-scripts)
- Caveat: assigning a PDF to a file input "is not proof that Workday accepted or finished uploading it". Wait for the site's own upload/parse to finish, and fall back to a manual upload if attachment is blocked. — [tso_autofiller](https://github.com/tarunravisankar/tso_autofiller)

### Inferences
- The shared architecture (hostname allowlist → adapter → label resolver → answer bank/rules/LLM with confidence → widget-specific committer → status overlay → user clicks Submit) is stable enough to copy. Starting with Greenhouse, Lever and Ashby adapters covers the "easy" ATSs. Workday needs its own adapter keyed on `data-automation-id`.
- Every open-source extension found stops before Submit by design. Simplify's documented flow does the same. This matches ZoNuLy's "stop at a human approval gate" rule.

### Gaps
- No primary source on how Jobright, LazyApply, Huntr or Teal detect ATSs or fill fields, or whether they use `all_frames: true` for embedded iframes.
- No source confirms a DataTransfer-set file triggers React `onChange` on every ATS. Each project tests this per site.
- Simplify's real per-ATS fill accuracy is unpublished; the 70% / 85–90% figures are third-party.

## Q2. Playwright specifics: setInputFiles on hidden inputs, React-select comboboxes, frame_locator for Greenhouse iframes, detecting success, known breakages

### Takeaway
Playwright covers every primitive: `fill` for inputs, `set_input_files` (paths or in-memory buffers) on any `input[type=file]`, a `filechooser` event for dynamically created inputs, `select_option` for native selects, `set_checked` for radios/checkboxes, `press_sequentially` for typeahead comboboxes, and `frame_locator` for iframes. The hard parts are site-specific. For Greenhouse the most robust 2025–2026 pattern is to read the form schema from the public Job Board API (`?questions=true`), plan answers offline, open the embed form (`embed/job_app`), wait for hydration, fill React-select by id-scoped options, and count success only on the confirmation page or after a second submit with the emailed code.

### Cited Findings
**Playwright primitives (official docs)**
- `fill()` "works for `<input>`, `<textarea>` and `[contenteditable]` elements" and "focuses the element and triggers an `input` event". `set_input_files` expects an `input type=file`, accepts arrays or `{name, mimeType, buffer}`, and an empty array clears the selection. For inputs "created dynamically", use `page.on('filechooser')` / `expect_file_chooser` around the click. `select_option` selects by value or label. `set_checked`/`check` work on checkboxes, radios and `[role=checkbox]`. `press_sequentially` types "character by character, as if it was a user with a real keyboard", but "most of the time, you should input text with locator.fill()". Drag-and-drop uses `locator.drag_to()` or manual mouse moves, with two moves to the target if the page needs `dragover`. — [Playwright docs: Input](https://playwright.dev/docs/input)
- The docs page does not discuss hidden file inputs explicitly. Third-party guides note that `setInputFiles` targets the input directly, so React `onChange` fires as for a real selection. — [qaskills setInputFiles reference](https://qaskills.sh/blog/playwright-file-upload-setinputfiles)
- `frameLocator(...)` then `setInputFiles` on the inner input works inside iframes. — [Testing Academy: frameLocator](https://app.thetestingacademy.com/blog/playwright-iframe-handling)

**Greenhouse (most evidence)**
- Company careers pages embed Greenhouse via a script that looks for a container `#grnhse_app` and reads `gh_jid` from the URL. With no job id it shows the board, otherwise the posting. The iframe has id `grnhse_iframe`. Job URLs look like `https://example.com/jobs?gh_jid=123`, with `gh_src` for source attribution. — [Greenhouse support: Embed a job board](https://support.greenhouse.io/hc/en-us/articles/46365908766875-Embed-a-Greenhouse-job-board-on-your-career-site); [Job post URL for non-Greenhouse-hosted posts](https://support.greenhouse.io/hc/en-us/articles/360020774051-Job-post-URL-for-non-Greenhouse-hosted-job-posts)
- The Greenhouse Job Board API `GET .../jobs/{id}?questions=true` returns each field's name, type and required flag, select options, and `location_questions`, `compliance` and `demographic_questions`. Field types: `input_file`, `input_text`, `input_hidden`, `textarea`, `multi_value_single_select`, `multi_value_multi_select`. The application POST (`POST https://boards-api.greenhouse.io/v1/boards/{board_token}/jobs/{id}`) needs the *employer's* Job Board API key as HTTP Basic Auth, "a secret key", proxied by the employer's servers. A candidate cannot use it. — [Greenhouse Job Board API docs](https://docs.greenhouse.io/job-board.html)
- yennanliu/agent_auto_system PR #70 (Greenhouse auto-apply, DOM verified live on Figma, Airbnb and Discord boards):
  - Plans answers from the API before the browser opens, and skips the job when a required question cannot be answered truthfully.
  - Fills `embed/job_app`, which "never redirects to the employer's careers site".
  - Waits for hydration because early filling "silently resets the form".
  - Types only the city into location autocomplete.
  - Scopes react-select options by element id because the phone widget also uses `role=option`.
  - Education/employment ids look like `school--0`, `degree--0`, `company-name-0`; autocompletes must match an existing suggestion, "never take an arbitrary first one".
  - Required demographic questions pick the `decline_to_answer` option.
  - Counts success "only on Greenhouse's confirmation page"; dry-run by default; local ledger against re-applying.
  - Bugs found: blanket work-authorization answers were wrong for non-US candidates; motivation text was reused across companies; a demographic survey blocked every Discord job; a years-of-experience option was mis-mapped.
  - Result: three real applications submitted and confirmed. — [agent_auto_system PR #70](https://github.com/yennanliu/agent_auto_system/pull/70)
- An automation vendor claims Greenhouse "generates unique field IDs on every page load, making selector-based automation completely useless", and that Lever's upload is a custom drag-and-drop zone. This is vendor marketing and conflicts with PR #70's stable ids (`school--0`, question-id inputs); treat as unverified. — [Browserless/skills listing via search](https://docs.browserless.io/examples/fill-job-application)

**React-select / comboboxes**
- career-ops (santifer) notes that react-select "recreate[s] their DOM on each keystroke", so it types character by character with short delays and re-snapshots instead of caching element references. Native selects with 1,000+ options are set by value or label. Workable's SPA re-renders aggressively, so it uses clipboard paste. On Lever it fills only text/textarea/select and never touches checkboxes, radios or the captcha. Rule: "Career-Ops never submits." — [career-ops APPLY_AUTOFILL.md](https://raw.githubusercontent.com/santifer/career-ops/main/docs/APPLY_AUTOFILL.md)

**Workday**
- `data-automation-id` attributes are the stable anchor. One source reports that across two loads, 20 of 36 `id` attributes changed while all 166 `data-automation-id` elements kept the same 51 values. Hidden MM/YYYY date boxes, search-box pickers and custom React dropdowns (Country, State, Degree, Phone Type) need fallback logic. Account walls: tools pause for the user to sign in or create the account, or keep cookies from one manual sign-in. A planning issue states "never type passwords and never create accounts". — [faisal6795/workday_auto_apply](https://github.com/faisal6795/workday_auto_apply); [huntgry issue #65](https://github.com/silentashish/huntgry/issues/65); [markshield07 PR #9](https://github.com/markshield07/AI-Agent-Jobs-/pull/9)
- Workday quirk: `countryRegion` is the state/province control, not the country. Dates should be treated as one control at the `dateInputWrapper`/`dateWidget` level. — [tso_autofiller](https://github.com/tarunravisankar/tso_autofiller)

**Stealth (patchright)**
- Patchright avoids the CDP `Runtime.enable` leak by running JS in isolated execution contexts, and disables the Console API, so `console` does not work. Headless Chrome still reports `HeadlessChrome` in its user agent, so run headed if the target checks it. No independent 2025–2026 benchmark of its evasion rate was found. — [patchright (GitHub)](https://github.com/Kaliiiiiiiiii-Vinyzu/patchright); [Scrapfly: patchright](https://scrapfly.io/blog/posts/patchright-web-scraping); [DEV: Headless browser detection in 2026](https://dev.to/helperx/headless-browser-detection-in-2026-what-still-trips-up-playwright-5427)

### Inferences
- For Greenhouse, an API-first plan (schema from `?questions=true`, answers decided in Python, unanswerable required fields → skip/ask human) followed by a thin browser fill is more reliable than letting a model discover fields on the page. This fits ZoNuLy's existing Greenhouse board-API scraping in `india_boards.py`.
- When a company careers page embeds Greenhouse (`#grnhse_app`, `gh_jid`), open the direct embed URL instead of driving the iframe. PR #70 did this. The URL shape it uses (`embed/job_app` with the board token and job id) is an inference from PR #70, not checked against Greenhouse docs.

### Gaps
- No official doc on Lever's or Ashby's apply-form DOM, or on whether Lever uses hCaptcha. career-ops only says it avoids "the captcha" on Lever.
- No measured success rate for Playwright Greenhouse/Lever/Ashby bots across many postings. PR #70 reports 3 confirmed submissions only.

## Q3. Success rates of auto-apply tools, and the share of jobs on easy versus hard ATSs

### Takeaway
No auto-apply tool publishes a verified end-to-end success rate. User evidence (LazyApply Trustpilot about 2–2.5/5, reports of wrong answers in salary/visa fields and invented details, and the AIHawk creator's own LinkedIn ban) shows that high-volume auto-submit is error-prone and risky. ATS share depends on the sample. Across about 13,000 companies (Jobscan), Greenhouse is about 19%, Workday 17.5%, Lever 15.6% and iCIMS 14.4%. Greenhouse+Lever (+Ashby) together are probably a third or more of tech-company postings, while Workday/iCIMS/Taleo dominate large enterprises.

### Cited Findings
- LazyApply on Trustpilot: 2.5/5 (107 reviews) on one page and 1.9/5 on another; a mid-2026 summary says 2.4/5 with about 56% one-star. Complaints include incorrect information, missing details, a middle name the user doesn't have, wrong salary and visa-sponsorship answers, and refund problems. One Reddit user reports about 14,000 applications and mass rejections for skills mismatch. Several summary sources are competitor blogs. — [Trustpilot: lazyapply.com](https://ca.trustpilot.com/review/lazyapply.com?page=3); [Resumly LazyApply review](https://resumly.ai/answers/lazyapply-review); [Teal: LazyApply reviews](https://tealhq.com/post/lazyapply-reviews)
- AIHawk (feder-cr): the creator was restricted by LinkedIn in Sept 2024 "due to the use of AI Hawk for automating applications". LinkedIn says it "does not allow third-party software that scrapes or automates activity on LinkedIn." Business Insider estimated 3–6 hours to apply to 250 LinkedIn Easy Apply jobs. (2024, older.) — [Business Insider (NL)](https://www.businessinsider.nl/a-free-ai-tool-can-help-you-apply-to-hundreds-of-jobs-per-day-users-said-there-are-risks-but-theyre-worth-it/); [404 Media: I applied to 2,843 roles](https://404media.co/i-applied-to-2-843-roles-the-rise-of-ai-powered-job-application-bots)
- Simplify per-ATS fill accuracy (third-party): Greenhouse/Lever/Ashby 85–90%, Workday about 70%, iCIMS/Taleo 40–50%. — [Resumly Simplify review](https://resumly.ai/answers/simplify-jobs-review)
- A "platform fill rate" (share of fields an extension fills) is a different metric from submission success. — [JobWizard Greenhouse autofill guide](https://jobwizard.ai/blog/greenhouse-autofill-chrome-extension-guide-to-22-platform-fill-rate)
- Browser Use reports 89% on WebVoyager, a general web benchmark, not job applications. — [dkealvaro blog: AI agents are not quite there yet](https://dkealvaro.github.io/blog/ai-agents/index.html)
- ATS share:
  - Jobscan, about 13,000 companies: Greenhouse 19.0%, Workday 17.5%, Lever 15.6%, iCIMS 14.4%.
  - A Voronoi tracker shows Greenhouse rising from about 26% to just over 30% within a year and Workday falling below 20%; its data source is unclear.
  - Pin (an agency-skewed sample, June 2026) shows Ashby at 15.6% and rising to 27% at 6+ seat teams.
  - Apps Run The World (revenue-based) ranks iCIMS #1 at about 10.7–11%.
  - None of these counts postings. — [Geekflare ATS stats 2026 (citing Jobscan)](https://geekflare.com/guides/ats-stats/); [Voronoi](https://www.voronoiapp.com/technology/Applicant-Tracking-Systems-by-Market-Share-7625); [Pin ATS market share report](https://www.pin.com/blog/ats-market-share-report); [iCIMS / ARTW](https://www.icims.com/company/newsroom/appsruntheworld2025/)

### Inferences
- For a fresher targeting remote software roles at startups and scale-ups, Greenhouse + Lever + Ashby likely cover the majority of reachable postings; Workday/iCIMS/Taleo matter more at big enterprises. ZoNuLy's own DB (company ATS from board URLs) would give the true split for its target list. That count is cheaper and more accurate than any published share.
- Volume tools fail mainly on content (wrong answers to knockout questions), not mechanics. An answer bank with human confirmation of unknowns matters more than fill speed.

### Gaps
- No public, verified per-tool success or interview rates for LazyApply, AIHawk, Jobright auto-apply, etc.
- No dataset of the share of *job postings* (rather than companies) per ATS.
- Did not check whether the AIHawk repo is archived.

## Q4. Detecting whether a question is answerable from the resume and answer bank, and surfacing unanswered fields

### Takeaway
The working pattern is a three-tier answerer: deterministic profile/rules, then a saved answer bank keyed by normalized question text, then an LLM limited to the resume that may abstain. Each answer carries a confidence. Anything required and below threshold becomes a "Needs you" item: an amber/red outline in an extension, or a skip with the listed question in a headless bot. Knockout questions (work authorization, years of experience, salary, relocation, visa) are pre-scanned and halt the flow on mismatch.

### Cited Findings
- PR #70: a required question that cannot be answered truthfully skips the job and lists the question, so no guessed answer is submitted. Recurring questions use user "keyword: answer" entries. The optional LLM answerer uses only the candidate's background text and "abstains when unsure". Work-authorization answers had to become per-country and job-location-aware after they were wrong for non-US candidates. — [agent_auto_system PR #70](https://github.com/yennanliu/agent_auto_system/pull/70)
- Autofill Jobs: confidence-scored rules + answer bank + learned answers. After retries, unanswered fields get an orange outline and go in a "Needs you" panel. It never auto-answers consent, cover letters or essays. Uncertain AI answers are suggested, not filled. — [reverse-engineered-jobright](https://github.com/danishhraza/reverse-engineered-jobright)
- tso_autofiller: a four-colour status (filled / assumed-confirm / needs-review / skipped), required-empty fields reported as blockers naming the missing profile field, and a structure-only "Copy Field Report" for debugging adapters. — [tso_autofiller](https://github.com/tarunravisankar/tso_autofiller)
- career-ops: a "knock-out pre-scan" checks experience, education, work authorization and salary questions before drafting, and halts to ask on a likely mismatch. Lever-skipped fields are listed with recommended values. — [career-ops APPLY_AUTOFILL.md](https://raw.githubusercontent.com/santifer/career-ops/main/docs/APPLY_AUTOFILL.md)
- Simplify saves custom answers for exact-repeat questions and asks the user to review. It does not document a dedicated unanswered-field list. — [Simplify help](https://help.simplify.jobs/articles/7306766)
- Greenhouse's API marks `required` per field and states "Validation for required fields must be done on the client side", so required unanswerable fields can be detected before opening a browser. — [Greenhouse Job Board API](https://docs.greenhouse.io/job-board.html)

### Inferences
- For ZoNuLy: store an answer bank table (normalized question → answer, source, confirmed_by_human). Run a pre-flight per job (API schema or extension scan) that sorts each field into auto / bank / LLM-draft / needs-human. Only jobs with zero required needs-human fields qualify for one-click approval. This mirrors the existing review gate.

### Gaps
- No source quantifies what fraction of Greenhouse/Lever questions are answerable from a resume plus a small answer bank.

## Q5. Submit step and confirmation: CAPTCHA, emailed security codes, account creation, confirming it went through

### Takeaway
After clicking Submit, a page is in one of three states: confirmed (thank-you or confirmation text, or a URL change), code prompt (Greenhouse's emailed 8-character security code, which needs a second Submit), or unknown (error, CAPTCHA, spam block). Bots that only look for "thank you" log false failures and leave applications unsent. Ashby has configurable server-side spam protection that can silently reject bot-like submissions. Workday account walls should be handed to the human. Record a confirmation by page text plus the ATS's confirmation email.

### Cited Findings
- Greenhouse security code: some applications send a code to the form's email right after Submit "to confirm that a real person is applying with that email". Codes are single-use and time-limited, and only the latest works. — [jobbie.bot: Greenhouse security code](https://jobbie.bot/blog/greenhouse-security-code); [refer.me: Greenhouse security code after submit](https://refer.me/chrome-extension/guides/greenhouse-security-code)
- dkkyai/job-fit-apply-ai PR #167:
  - The prompt says "enter the 8-character code to confirm you're a human", with eight auto-advancing boxes in a hidden fieldset, and needs a second Submit.
  - The email comes from a `greenhouse-mail.io` no-reply sender, is HTML-only, and has the code in an `<h1>` after "…on your application:".
  - The old bot only checked for "thank you", logged `UNCONFIRMED`, and left the application unsent. The fix classifies the post-submit page as Confirmed / Code prompt / Unknown, re-checking 3 times at 2 s intervals.
  - The mail poll takes about 2 minutes on a separate worker. It reads only the ATS sender, newer than the click, with a length equal to the box count, using a read-scoped Gmail token.
  - An extractor bug picked up "resubmit" from the email.
  - A follow-up PR fixed the prompt not being seen at the bottom of a long page. — [job-fit-apply-ai PR #167](https://github.com/dkkyai/job-fit-apply-ai/pull/167)
- Other projects automate the Greenhouse code via IMAP. — [JOB-BORG PR #48](https://github.com/yash10019coder/JOB-BORG/pull/48); [lavorai PR #17](https://github.com/Geraxi/lavorai/pull/17)
- Ashby spam protection "attempts to detect whether a real candidate is submitting the form or if it might be a bot". Admins pick Strict / Less Permissive / Permissive (recommended) / No Protection. Strict "might cause Ashby to reject applications from actual candidates". The page does not say whether rejected candidates are told. — [Ashby KB: Application spam protection](https://docs.ashbyhq.com/job-board-application-spam-protection)
- Success detection used by PR #70: count only Greenhouse's confirmation page. — [PR #70](https://github.com/yennanliu/agent_auto_system/pull/70)
- Third-party guides describe checking a Greenhouse application via the confirmation email and the MyGreenhouse candidate portal. — [refer.me: Did my Greenhouse application go through?](https://refer.me/chrome-extension/guides/did-my-greenhouse-application-go-through); [apply4me: Greenhouse application status (2026)](https://www.apply4me.io/en/blog/greenhouse-application-status)
- Workday account creation: projects stop at the sign-in/create-account wall for the human, or reuse a session from one manual sign-in, and never create accounts or type passwords. — [huntgry issue #65](https://github.com/silentashish/huntgry/issues/65); [workday_auto_apply](https://github.com/faisal6795/workday_auto_apply)
- OpenAI's agent hands control to the user for logins (and has done so for CAPTCHAs in hands-on tests), and asks for confirmation before significant actions such as submitting. — [OpenAI: Introducing Operator](https://openai.com/blog/introducing-operator); [OpenAI help: ChatGPT agent](https://help.openai.com/en/articles/11752874-chatgpt-agent); [Android Authority test](https://www.androidauthority.com/chatgpt-agent-solve-captcha-3583538/)

### Inferences
- Record per application: `submitted_at`, `ats`, `final_url`, confirmation text snippet, screenshot path, `code_required` (bool), and `confirmation_email_id` matched later by sender domain (e.g. `greenhouse-mail.io`) and job/company. A row without a page or email confirmation stays "unconfirmed", never "applied".
- Because ZoNuLy already has Gmail access patterns (read scope), the security-code reader and confirmation-email matcher can share one read-only poller. Typing the code should remain a human-visible step or happen only after the human approved that exact submission.
- Solving CAPTCHAs programmatically (solver services) conflicts with the project's no-paid-call and low-risk posture. The human should take over.

### Gaps
- No official Greenhouse documentation on when the security code is triggered (always, risk-based, or per employer), or when it was introduced.
- No data on Lever/Ashby confirmation-page text patterns or CAPTCHA vendor.

## Q6. Architecture comparison for a solo developer: (A) Playwright on the Mac, (B) extension in own Chrome, (C) AI computer/browser use

### Takeaway
(B), an extension in the user's own Chrome that fills from a local API with the human clicking Submit, fits a solo developer on an 8 GB Mac best. It runs in a real browser with real cookies and a residential IP, handles account walls and CAPTCHAs naturally, and needs no extra runtime. It is also what every mature commercial tool (Simplify, Jobright) and every open-source autofill project does. (A) is the right tool for Greenhouse/Lever/Ashby "API-plannable" jobs and for dry-run validation, but it adds bot-detection risk (Ashby spam protection, Greenhouse human-verification codes) and memory cost. (C) is the flexible fallback for unknown or custom forms. Anthropic's browser-use toolset gives `form_input` and `file_upload` on element refs, but costs tokens per step, needs human confirmation for consequential actions, and has no published job-form reliability.

### Cited Findings
- **(C) Anthropic browser use tool** (`browser_toolset_20260801`, client-side, "nothing runs on Anthropic's side"):
  - 27 default member tools plus 4 optional ones, including `navigate`, `read_page` (accessibility tree with `[ref_n]` tags), `find` (natural-language element search), `form_input` (sets a value directly; booleans for checkboxes, option value/text for selects), and `file_upload` (disabled by default; "sets the files on an `<input type="file">` element directly, which is more reliable than driving a native file chooser").
  - `javascript_exec` and `file_upload` are off by default "because they widen what a manipulated page could make Claude do".
  - The toolset adds about 6,600 input tokens per request. — [Claude docs: Browser use tool](https://platform.claude.com/docs/en/agents-and-tools/tool-use/browser-use-tool)
- **(C) Anthropic computer use tool** (`computer_toolset_20260801`): screenshot + mouse + keyboard. The docs recommend the browser use tool for tasks inside webpages. They warn Claude "sometimes acts as if its actions succeeded without explicitly checking their results", that instructions on webpages may override user instructions (prompt injection), and advise "asking a human to confirm decisions that might result in meaningful real-world consequences". — [Claude docs: Computer use tool](https://platform.claude.com/docs/en/agents-and-tools/tool-use/computer-use-tool)
- **(C) OpenAI**: Operator is now ChatGPT agent mode. It pauses for the user at logins and asks confirmation before significant actions. — [OpenAI help: ChatGPT agent](https://help.openai.com/en/articles/11752874-chatgpt-agent)
- **(C) benchmarks** (unverified, conflicting secondary sources): Claude about 72–73% on OSWorld-Verified in early 2026; OSWorld 2.0 figures for Opus 5/5.5 range from 31% to 82% partial, with about 49% binary completion reported. Not job-form specific. — [coasty.ai](https://coasty.ai/blog/osworld-benchmark-results-2026-coasty-leads-20260403); [benchleader](https://www.benchleader.com/benchmarks/osworld_2); [presenc.ai](https://presenc.ai/research/osworld-computer-use-leaderboard-2026)
- **(A) headless risk**: Ashby rejects bot-like submissions at a configurable threshold. Greenhouse's code prompt says it exists "to confirm you're a human". Patchright patches CDP leaks, but headless still exposes `HeadlessChrome`, and no independent evasion benchmark exists. — [Ashby KB](https://docs.ashbyhq.com/job-board-application-spam-protection); [PR #167](https://github.com/dkkyai/job-fit-apply-ai/pull/167); [Scrapfly patchright](https://scrapfly.io/blog/posts/patchright-web-scraping)
- **(A) works in practice for Greenhouse**: PR #70 submitted 3 confirmed applications via Playwright on the embed form, with API-planned answers and dry-run default. career-ops runs Playwright Chromium but "never submits". — [PR #70](https://github.com/yennanliu/agent_auto_system/pull/70); [career-ops](https://raw.githubusercontent.com/santifer/career-ops/main/docs/APPLY_AUTOFILL.md)
- **(B) limits**: extensions handle only the top-level document unless built for frames, cannot traverse closed shadow roots (a Workday pain), and must inject a main-world script for React handlers. — [tso_autofiller](https://github.com/tarunravisankar/tso_autofiller); [job_app_filler fork](https://github.com/ogungbadeshalom/job-app-filler); [WXT docs](https://wxt.dev/guide/essentials/content-scripts)

**Comparison**

| | (A) Playwright/patchright on Mac | (B) Extension in own Chrome | (C) Computer/browser-use agent |
|---|---|---|---|
| Bot risk | Highest: automation fingerprint, Ashby spam filter, Greenhouse human check | Lowest: real profile, cookies, IP; human clicks Submit | Depends on the browser it drives. Own Chrome (Claude in Chrome) is low; a cloud VM is high |
| Account walls / CAPTCHA / codes | Must hand off (pause plus open headed window) | Human is already there | Hands off via takeover/confirmation |
| Cost | Free; Chromium about 300–500 MB RAM per context (estimate, not sourced) | Free; no extra process | Tokens per step (about 6.6k overhead per request plus screenshots/trees) |
| Field mapping | Can use ATS APIs (Greenhouse `?questions=true`) offline | DOM scan in page; calls local FastAPI for answers | Model reads the accessibility tree; flexible on unknown forms |
| Unattended batch | Yes (but bans/rejections) | No: one tab at a time with human present | Partly; still needs confirmation |
| Fit with ZoNuLy rules (review gate, no LinkedIn automation) | Needs an explicit gate before submit | Natural fit: the gate is the Submit click | Fit if confirmation is enforced |

### Inferences
- Recommended hybrid for ZoNuLy:
  1. In Python, resolve the job URL to its ATS (Greenhouse/Lever/Ashby/Workday by host, `gh_jid`, embed script) and pull the form schema where an API exists.
  2. Pre-plan answers and list needs-human fields in the dashboard.
  3. A small MV3 extension (content script on the ATS allowlist plus main-world injector) fetches the plan from `localhost:8000`, fills, uploads the resume via DataTransfer, outlines gaps, and stops.
  4. Tejmul clicks Submit.
  5. The extension (or the Gmail poller) records confirmation text and URL, and matches the confirmation email.
- Use Playwright headed only for dry-run testing of adapters against saved fixtures. Use a Claude browser-use pass only as a fallback for custom career sites, with `file_upload` enabled and submit left to the human.
- Of the three, (B) has no measured success rate here; its advantage is risk and fit, not a proven number.

### Gaps
- No head-to-head measurement of the three architectures on real job forms.
- The RAM figure for Playwright Chromium on an 8 GB Mac is an estimate with no source.
- No primary source on Jobright or Huntr architecture (cloud versus in-browser).
