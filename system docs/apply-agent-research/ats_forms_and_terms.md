# ATS application forms: public API vs hosted web form, mechanics, anti-bot measures and terms (10 ATS + LinkedIn)

Research date: 2026-12-09. Two kinds of evidence are used:
- **Docs**: vendor developer or help pages, cited by URL.
- **Probe**: an unauthenticated `curl` I ran on 2026-12-09 from the user's machine, with a normal browser User-Agent, against one live employer board per ATS. The URL is cited, and the result is what the server returned. A probe shows what the static HTML or JSON contains. It does not show everything a browser would load later, such as lazy-loaded captcha scripts.

Short answer: only **Greenhouse, Ashby (undocumented endpoint), Recruitee and Lever (HTML)** let a script read a job's full question list without a browser and without the employer's key. **Every documented "submit application" API (Greenhouse, Lever, Ashby, Workable, SmartRecruiters, Personio, Recruitee's main API) requires the employer's own key or token**, so a job seeker cannot legitimately use one. The realistic path for a job seeker is to read the questions over plain HTTP where possible, ask the human once, and then fill and submit the **hosted web form in a real browser**, where an invisible captcha (reCAPTCHA Enterprise, hCaptcha, Turnstile or DataDome) scores the session.

---

## 1. Greenhouse: Job Board API and hosted form

### Takeaway
`GET /v1/boards/{board}/jobs/{id}?questions=true` is public and returns every question with typed fields, including custom, EEO/compliance, demographic, location and GDPR blocks. `POST` application needs the employer's Basic-auth Job Board API key, and Greenhouse says the key must never reach a browser, so a job seeker cannot use it. The hosted and embedded forms run invisible reCAPTCHA (the Enterprise script) plus a Cloudflare Turnstile key. When the score is low, the applicant may be asked for a code sent to their email. Greenhouse Fraud Detection (IPQS) flags data-center IPs.

### Cited Findings
- `GET https://boards-api.greenhouse.io/v1/boards/{board_token}/jobs/{job_id}?questions=true` "will include the list of job application fields". The response keys are `questions` (each has `required`, `label`, `fields[]` with `name`, `type`, `values[]`), `location_questions`, `compliance` (EEOC, for government contractors, only when enabled), `demographic_questions` (Greenhouse Inclusion orgs only; `id`, `label`, `required`, `type`, `answer_options[]` with `free_form`) and `data_compliance` (GDPR: `requires_consent`, `requires_retention_consent`, `retention_period`) — [Greenhouse Job Board API docs](https://docs.greenhouse.io/job-board.html)
- Field types: `input_file`, `input_text`, `input_hidden`, `textarea`, `multi_value_single_select`, `multi_value_multi_select`. Several fields can sit under one question; for example, "Resume/CV" = `resume` (input_file) + `resume_text` (textarea), and at least one must be filled — [Greenhouse docs](https://docs.greenhouse.io/job-board.html)
- Probe of Airbnb job 8365363 ([API URL](https://boards-api.greenhouse.io/v1/boards/airbnb/jobs/8365363?questions=true)) returned 19 questions with no key. They included first/last/preferred name, email, phone, Resume/CV (file or text, required), Cover Letter (file or text, optional), LinkedIn, a required "Why have you chosen to apply to Airbnb?" textarea, city/office willingness, years of experience (select), a language select, an acknowledgement checkbox, gender, work authorisation, sponsorship, non-compete, former employee, and a **"Candidate AI Usage Attestation"** (required single select). `location_questions` held location (text) + latitude/longitude (hidden), all required. The response also carries new keys `ai_disclaimer`, `include_ai_disclaimer` and `ai_opt_out_request_url` — Probe, 2026-12-09
- `POST https://boards-api.greenhouse.io/v1/boards/{board_token}/jobs/{id}` "requires HTTP Basic Auth over SSL/TLS". The username is the API key. "Any form posts should be proxied by your own servers", because a direct post would expose the key in page source. Required fields: `first_name`, `last_name`, `email`. Files can be sent as multipart `resume`, JSON `resume_content` + filename, `resume_url`, or `resume_text`, and cover letters the same way (pdf/doc/docx/txt/rtf). "Greenhouse will not reject applications that are missing required fields", so required-field checks are left to the client. "Requests may be rate limited", with no numbers given — [Greenhouse docs](https://docs.greenhouse.io/job-board.html)
- Greenhouse steers customers to its own Embedded Job Application, which "has built-in spam protection measures". Sending `country_short_name` "enables fraud detection location checks", and the POST accepts `applicant_ip` — [Greenhouse docs](https://docs.greenhouse.io/job-board.html)
- Hosted-form spam protection is **Invisible reCAPTCHA**, which "analyzes activity on a job post". Sensitivity is set per job board, and stricter settings require higher scores. "In some cases, a user may be asked to submit a code from their email to verify their identity" — [Greenhouse Support: spam protection](https://support.greenhouse.io/hc/en-us/articles/115005448066)
- Probe of the embed form `https://job-boards.greenhouse.io/embed/job_app?for=airbnb&token=8365363`: the HTML loads `recaptcha.net/recaptcha/enterprise.js` (`RECAPTCHA_INVISIBLE_KEY`) and a Cloudflare **Turnstile** site key (`0x4AAAA…`). It shows an "Autofill my application" button, "Enter manually", a Dropbox option, and `<input type="file" accept=".pdf,.doc,.docx,.txt,.rtf">`. The form posts to `/embed/job_app?for=airbnb&token=…`. The hosted `job-boards.greenhouse.io/airbnb/jobs/8365363` page is a JS app whose initial HTML contained no captcha strings, so they load client-side — Probe, 2026-12-09
- Fraud Detection: IPQS "analyzes a candidate's phone number, email address, location, and IP address". A high-risk signal is "an IP address tied to a data center"; a weak signal is a timezone/location mismatch. Recruiters get a Security screening tab, a profile icon and an "Exclude potential fraud" search filter. IPs are collected only for applications through Greenhouse-hosted boards and embeds. Reports run automatically on the Pro tier (last updated 30 Nov 2026) — [Greenhouse Support: Fraud Detection](https://support.greenhouse.io/hc/en-us/articles/42738009117467-Fraud-Detection)
- Greenhouse also offers a spam blocklist (block IPs and email domains) and the MyGreenhouse candidate sign-in, which emails a single-use security code — [Greenhouse Support search results: Fraud/Spam FAQ, MyGreenhouse FAQ](https://support.greenhouse.io/hc/en-us/articles/45397232315035-Fraud-Detection-and-Spam-Blocklist-Security-Privacy-FAQ); [MyGreenhouse FAQ](https://support.greenhouse.io/hc/en-us/articles/43418495049499-MyGreenhouse-FAQ-for-Candidates)

### Inferences
- Greenhouse is the best case for "read all questions up front, ask once, then fill". The JSON maps 1:1 to the form's `name` attributes (`question_70581080`, etc.), so a browser agent can fill the hosted form by field name.
- An agent running on a cloud VM would collect the "data center IP" high-risk flag. Running from the user's own residential connection, at human speed, avoids it.
- The emailed-code fallback means the agent must be able to pause and get a code from the user's inbox, either from the human or by reading his mail.
- The "Candidate AI Usage Attestation" question shows employers now ask applicants directly about AI use. The agent should never answer that question; the human must.

### Gaps
- No numeric rate limit is published for the board API or the hosted form.
- I could not confirm whether the hosted `job-boards.greenhouse.io` page uses reCAPTCHA v3 or Enterprise scoring; the script is the Enterprise one. I also could not tell when Turnstile triggers rather than reCAPTCHA.
- Greenhouse's terms of use for job seekers on hosted boards were not retrieved.

---

## 2. Lever: Postings API and the jobs.lever.co apply page

### Takeaway
Listing postings is public and keyless. The apply endpoint `POST /v0/postings/{site}/{id}?key=` needs a key that only a Super Admin of the employer's account can generate, and the API **does not expose custom questions**. The hosted page `jobs.lever.co/{site}/{id}/apply` is plain server-rendered HTML that contains the custom question "cards" and is protected by **invisible hCaptcha**.

### Cited Findings
- `GET /v0/postings/SITE` and `GET /v0/postings/SITE/POSTING-ID` are public. The API does not "Expose custom questions built into your job postings" — [lever/postings-api README](https://github.com/lever/postings-api)
- `POST /v0/postings/SITE/POSTING-ID?key=APIKEY`. The key is one "a Super Admin of your account can generate from your integrations settings page". Required fields: `name`, `email`. Optional: `resume` (multipart only), `phone`, `org`, `urls`, `comments`, `silent`, `source`, `ip`, `consent.marketing/store`, `opportunityLocation`. The limit is 2 application POSTs per second, with 429 above it, "may also be changed without warning". No captcha is built in; integrators should "Implement spam mitigations such as captchas and session or IP based rate limits" — [lever/postings-api](https://github.com/lever/postings-api)
- Probe of `https://jobs.lever.co/palantir/ac978161-6f46-4f6b-ad9e-a258e642751c/apply` (about 1.9 MB of HTML): it contains `hcaptcha.com/`, `data-sitekey`, `hcaptcha.execute`, `h-captcha-response` and an `hcaptchaSubmitBtn` (an invisible hCaptcha run at submit). Fields: `name`, `email`, `phone`, `org`, `location`, `urls[LinkedIn]`, `urls[GitHub]`, `urls[Portfolio]`, `comments`, `resume` (with `resume-upload-*` widgets and a `parseResume` hook that autofills from the CV), `consent[marketing]`, and many `cards[<uuid>][field0..n]` custom-question inputs. There are also hidden `timezone`, `viewport`, `origin`, `referer` and `source` inputs — Probe, 2026-12-09

### Inferences
- With no key, the question list can still be read without a browser by parsing the `cards[...]` inputs, labels and options from the apply page HTML. The submit itself needs a real browser session that passes hCaptcha.
- The hidden `timezone`, `viewport` and `referer` fields are collected per submission. Like Greenhouse, Lever can see environment mismatches.

### Gaps
- No EEO (`eeo[...]`) fields appeared on the probed posting, which is a non-US role. US postings usually show an EEO section, but I did not verify that here.
- The terms of the hosted Lever pages on automated submission were not retrieved.

---

## 3. Ashby: posting API, applicationForm.submit, hosted form

### Takeaway
The public posting API lists jobs with compensation but no form. The full form spec comes from `jobPosting.info` and submission goes through `applicationForm.submit`, both on the authenticated (employer Basic-auth key) API; submit "requires the candidatesWrite permission". The hosted page's own **unauthenticated GraphQL endpoint** returns the complete question list without a browser, but it is undocumented. The hosted form uses **reCAPTCHA (Enterprise)** and has an "Autofill from resume" box.

### Cited Findings
- `GET https://api.ashbyhq.com/posting-api/job-board/{JOB_BOARD_NAME}?includeCompensation=true` returns title, location, `isRemote`, `workplaceType`, `employmentType`, description, `jobUrl`, `applyUrl` and compensation tiers. It includes no form questions. "If you host your own careers page, you can use this data" — [Ashby public job posting API](https://developers.ashbyhq.com/docs/public-job-posting-api)
- `POST https://api.ashbyhq.com/applicationForm.submit` uses BasicAuth and "Requires the candidatesWrite permission" — [Ashby API reference](https://developers.ashbyhq.com/reference/applicationformsubmit)
- Custom careers page flow: `jobPosting.list` → `jobPosting.info` (the form spec; each field has `id`, `type`, `path`, `title`, `isRequired`, `selectableValues`) → `applicationForm.submit` keyed by field `path` → optional `surveySubmission.create`. Types: String, Email, File, Date, Number, Boolean, LongText, ValueSelect, MultiValueSelect, Phone, Score, SocialLink. A resume goes through `file.createFileUploadHandle` and a presigned URL that "expires after 10 minutes", or inline multipart. A response can come back `blocked: true` with a `blockMessageForCandidateHtml` — [Ashby: Creating a Custom Careers Page](https://developers.ashbyhq.com/docs/creating-a-custom-careers-page)
- Probe of `POST https://jobs.ashbyhq.com/api/non-user-graphql?op=ApiJobPosting` (no auth) for Ashby's own job 7458d4e9…: `applicationForm.sections[].fieldEntries[]` returned `_systemfield_name` (String, required), `_systemfield_email` (Email, required), `_systemfield_resume` (File), LinkedIn (String, required), `_systemfield_location` (Location, required), sponsorship (Boolean, required) and two required LongText essays. The posting API also returned the pay band "€150K – €250K • Offers Equity" — Probe, 2026-12-09
- Probe of the hosted form `https://jobs.ashbyhq.com/ashby/{id}/application`: the HTML references `RecaptchaToEnterprise`, `recaptchaUniversalPublicSiteKey`, `recaptcha-badge`, `RecaptchaAutomatedLegal` and `AutofillApplicationsBox` — Probe, 2026-12-09

### Inferences
- Ashby is as readable as Greenhouse, but only through an internal endpoint that could change or be locked without notice. Treat it as a best-effort reader and fall back to reading the rendered page.
- `RecaptchaAutomatedLegal` suggests Ashby shows legal text about automated submissions. Its exact content was not retrieved (see Gaps).

### Gaps
- The exact rate limits and anti-automation wording on the Ashby hosted form were not retrieved.
- Ashby's documentation does not cover the non-user-graphql endpoint, so there is no stated policy on third-party use.

---

## 4. Workable and SmartRecruiters

### Takeaway
Both have a public way to list jobs, but reading the application form and submitting both need employer credentials. That is Workable's bearer token (`r_jobs` / `w_candidates`) or SmartRecruiters' `candidate_applications_manage` scope, used by "customers and partners". The hosted apply pages are heavily protected. SmartRecruiters' apply UI returned a **DataDome** challenge (403) to curl. Workable rate-limited my first API call (429) and openly tags applications as "AI-assisted".

### Cited Findings
- Workable: `GET /spi/v3/jobs/:shortcode/application_form` (scope `r_jobs`) returns the form fields and questions. `POST /jobs/{shortcode}/candidates` (scope `w_candidates`) is intended for employers who host their own form on their website. Base URL `https://{subdomain}.workable.com/spi/v3/` with a bearer token — [Workable API reference](https://workable.readme.io/docs/jobsshortcodeapplication_form); [Workable: create candidate](https://workable.readme.io/docs/job-candidates-create)
- Workable detects automation by "analyzing application metadata and identifying patterns commonly associated with automated application tools". A flagged candidate "is tagged as AI-assisted", and recruiters can filter those out. Defences: "Web Application Firewall (WAF)", "IP reputation checks and browser integrity validation", "Rate limiting, bot management, and CAPTCHA for suspicious traffic". The article is undated — [Workable Help: Managing AI-assisted and automated job applications](https://help.workable.com/hc/en-us/articles/35293126257815-Managing-AI-generated-and-automated-job-applications)
- Probe: `POST https://apply.workable.com/api/v3/accounts/workable/jobs` returned HTTP 429, "Too many requests. Access is temporarily blocked", on the **first** request — Probe, 2026-12-09
- SmartRecruiters Application API: `GET /postings/:uuid/configuration` returns screening, diversity and privacy questions. `POST /postings/:uuid/candidates` creates an application. OAuth scope `candidate_applications_manage` is required. Rules: diversity questions are shown last with a "Confidential Diversity Questions" header, consent must be shown, at most 8 concurrent calls, 429 above that, timeouts ≥128 s — [SmartRecruiters Application API](https://developers.smartrecruiters.com/docs/application-api)
- Probe: the public Posting API `GET https://api.smartrecruiters.com/v1/companies/BoschGroup/postings` worked with no key (5,086 postings), but `/postings/{uuid}/configuration` returned 401 "Authentication data missing". The hosted apply URL `https://jobs.smartrecruiters.com/oneclick-ui/company/BoschGroup/publication/{uuid}` returned 403 with a `geo.captcha-delivery.com` (DataDome) script and a Cloudflare challenge script ("Please enable JS and disable any ad blocker") — Probe, 2026-12-09

### Inferences
- For both ATSs a job seeker cannot read the questions without a browser. The agent must open the page in a real browser to discover them, then pause and ask the human. Questions arrive page by page or section by section rather than all up front.
- DataDome on SmartRecruiters is a commercial bot-management product, harder on automated browsers than invisible reCAPTCHA. Expect challenges for headless or automated Chrome.

### Gaps
- I could not see Workable's hosted form structure (apply.workable.com/{account}/j/{shortcode}/apply) because of the 429, so its captcha type is unverified.
- I did not verify whether SmartRecruiters' "oneclick-ui" form is one page or several.

---

## 5. Workday

### Takeaway
Workday has no candidate-facing public apply API. Job listings can be read through the tenant's public CXS JSON endpoint. Applying needs a **separate candidate account per employer tenant**, inside a multi-step wizard. A plain HTTP request to the `/apply` URL got Workday's "Security Check" page (HTTP 429).

### Cited Findings
- Probe: `POST https://nvidia.wd5.myworkdayjobs.com/wday/cxs/nvidia/NVIDIAExternalCareerSite/jobs` with `{"limit":1,...}` returned JSON (`total: 2000`, `jobPostings[].externalPath`, facets) with no auth — Probe, 2026-12-09
- Probe: `GET https://nvidia.wd5.myworkdayjobs.com/en-US/NVIDIAExternalCareerSite/job/.../apply` returned HTTP 429 with a page reading "Security Check. Enable JavaScript and cookies to continue", with captcha and Cloudflare references — Probe, 2026-12-09
- Each company runs its own Workday site, and the candidate account lives inside that company's site. Workday's own admin docs show a candidate can end up with separate Candidate Home accounts, and only an administrator can merge them, and only before a complete Job Application event exists — [Workday admin guide: duplicate candidate merging](https://doc.workday.com/admin-guide/en-us/human-capital-management/recruiting/candidates/duplicate-candidate-merging/kfk1502452337000.html); [FrogHire explainer (secondary)](https://www.froghire.ai/blog/why-new-workday-account-each-employer)
- Some employers configure one account across a family of career sites (a University of Wisconsin example), so configuration varies — [UW KB](https://kb.wisconsin.edu/workday/152462)

### Inferences
- Workday is the costliest target. Each new employer means creating an account (email + password, often an email verification), a multi-page wizard with resume parsing into experience and education fields, application questions, voluntary EEO disclosures, self-identification and a review page. Questions cannot be read before the account exists. This wizard description comes from general knowledge of Workday's candidate UI and was **not verified from a source** in this research.
- The agent would also have to store one password per tenant. That is credential management for the human and should be his decision.

### Gaps
- I found no Workday statement on bot detection on candidate career sites, and no published rate limits.
- The wizard steps and their order were not verified from Workday documentation.

---

## 6. BambooHR, Personio, Teamtailor, Recruitee

### Takeaway
Recruitee's public careers-site API exposes every offer's questions (`open_questions`) and its CV, cover-letter and phone settings with no key. Its hosted form uses hCaptcha. Personio publishes a public XML job feed, but creating applications needs the employer's recruiting token, and Personio tells employers to add a captcha. Teamtailor's hosted form is server-rendered HTML with all questions in it and records paste and keystroke metrics. BambooHR has a public careers JSON list, but no official documentation of a candidate-side form API was found.

### Cited Findings
- Recruitee probe: `GET https://channable.recruitee.com/api/offers/` and `https://bunq.recruitee.com/api/offers/` returned offers whose keys include `open_questions` (each with `id`, `position`, `required`, `body`, `kind` such as `string` or `boolean`, `open_question_options`), `options_cv`, `options_cover_letter`, `options_phone`, `locations_question_required` and `careers_apply_url` (pattern `{careers-domain}/o/{slug}/c/new`) — Probe, 2026-12-09
- Recruitee probe: the hosted apply page `https://jobs.channable.com/o/customer-success-manager-france-5/c/new` contains `hcaptcha` and two `type="file"` inputs — Probe, 2026-12-09
- Recruitee careers-site apply path is `/offers/:offer_slug/candidates`. The sources conflict on auth. A third party says the Careers Site API is unauthenticated, while Recruitee's own auth page describes an `X-Careers-Sites-Token` header, says calls without it return 401, and gives a deadline of 10 Feb 2027 — [Recruitee docs: offers candidates](https://docs.recruitee.com/reference/offersoffer_idcandidates); [Recruitee docs: authentication](https://docs.recruitee.com/reference/authentication-1); contradicted by [100hires (third party)](https://100hires.com/recruitee-api.html)
- Personio probe: `https://personio.jobs.personio.de/xml` returned a public `<workzag-jobs>` XML feed (id, office, department, name, descriptions) — Probe, 2026-12-09
- Personio `POST https://api.personio.de/v1/recruiting/applications` needs the Recruiting API key and company ID from the employer's Settings > Integrations > API credentials. Personio advises calling it from a backend and says "we recommend the inclusion of a captcha or similar into your own career page to avoid bot applications" — [Personio developer docs: applications](https://developer.personio.de/docs/applications-endpoint); [Personio API reference](https://developer.personio.de/reference/post_v1-recruiting-applications)
- Teamtailor probe: `https://career.teamtailor.com/jobs/8848061-.../applications/new` is server-rendered. The form `action` is `https://career.teamtailor.com/applications` and the fields are `candidate[first_name|last_name|email|phone|linkedin_url]`, `candidate[resume_remote_url]`, `candidate[answers_attributes][...]` (about 30 answer inputs) and consent checkboxes. The form carries `data-controller="... careersite--form-metrics"` with actions `paste->careersite--form-metrics#countPaste` and `input->careersite--form-metrics#countKeystroke`. No captcha string appeared in the static HTML — Probe, 2026-12-09
- BambooHR: probe `https://zapier.bamboohr.com/careers/list` returned JSON (`{"meta":{"totalCount":0},"result":[]}`); other subdomains redirected. Third parties describe `/careers/{id}/detail` as returning the job, but official docs for the form fields were not found. Kombo notes the detail endpoint 404s for jobs that are not open — [Kombo BambooHR connector docs](https://docs.kombo.dev/ats/connectors/bamboohr.md); [anysite BambooHR questions endpoint (third party)](https://docs.anysite.io/api-reference/bamboohr/bamboohrjobsquestions)

### Inferences
- Teamtailor counts pastes and keystrokes on the form. An agent that fills fields programmatically (no keystrokes, or one big paste) creates a measurable signature the employer may see. Whether Teamtailor shows this to recruiters as a flag is unverified.
- For Personio and BambooHR, plan on reading the rendered hosted form in a browser to discover questions.

### Gaps
- Teamtailor's API (employer key) and any captcha that loads client-side were not verified from docs.
- The BambooHR form field list and captcha were not verified; no live BambooHR job was found to probe.
- The Personio hosted form structure and captcha (`{company}.jobs.personio.de/job/{id}`) were not probed.

---

## 7. Mechanics: from a company job link to a submitted application (coordinator's priority question)

### Takeaway
Most company career pages either link out to the ATS-hosted URL or embed the ATS form in an iframe. Recognising the ATS from URL patterns and query parameters, then opening the ATS's own hosted form URL directly, avoids fighting the company page and the iframe. Resume upload is a standard `<input type="file">` on every form probed. The blockers sit at submit: invisible captcha scoring (Greenhouse, Ashby: reCAPTCHA Enterprise; Lever, Recruitee: hCaptcha; SmartRecruiters: DataDome; Workday: a security check), Greenhouse's emailed code when the score is low, and Workday's account creation.

### Cited Findings
- **Greenhouse.** Hosted: `job-boards.greenhouse.io/{board}/jobs/{id}` (older `boards.greenhouse.io/...`). Company sites embed it with `boards.greenhouse.io/embed/job_board/js?for={board}`, which injects an iframe `id="grnhse_iframe"` pointing at `https://job-boards.greenhouse.io/embed/job_app?for={board}&token={id}`. The company URL carries `?gh_jid={id}` (constant `JOB_ID: 'gh_jid'`, source param `gh_src`). For Airbnb the base is `https://careers.airbnb.com/positions/`, with `trustedAutofillUrl` and `trustedJobSeekersUrl: 'https://my.greenhouse.io'` — Probe of [embed JS](https://boards.greenhouse.io/embed/job_board/js?for=airbnb), 2026-12-09
- **Greenhouse.** Upload: file input (pdf, doc, docx, txt, rtf), "Enter manually" (paste text), Dropbox, and "Autofill my application" (MyGreenhouse profile). Submit: invisible reCAPTCHA; a low score may trigger a code emailed to the applicant — [Probe of embed form](https://job-boards.greenhouse.io/embed/job_app?for=airbnb&token=8365363); [Greenhouse Support](https://support.greenhouse.io/hc/en-us/articles/115005448066)
- **Lever.** `jobs.lever.co/{site}/{id}` → `/apply`. One page. Resume file input with `parseResume` autofill, custom `cards[...]`, invisible hCaptcha executed when Submit is pressed — [Probe](https://jobs.lever.co/palantir/ac978161-6f46-4f6b-ad9e-a258e642751c/apply)
- **Ashby.** `jobs.ashbyhq.com/{org}/{id}` → `/application`. A JS app with an "Autofill from resume" box (`AutofillApplicationsBox`), File field `_systemfield_resume`, reCAPTCHA Enterprise. The posting API's `applyUrl` gives the hosted URL — [Probe](https://jobs.ashbyhq.com/ashby); [Ashby posting API](https://developers.ashbyhq.com/docs/public-job-posting-api)
- **Recruitee.** `{company}.recruitee.com/o/{slug}/c/new`, or a custom careers domain with the same `/o/{slug}/c/new` path (`careers_apply_url` in the API). File inputs, hCaptcha — [Probe](https://jobs.channable.com/o/customer-success-manager-france-5/c/new)
- **Teamtailor.** `{company}.teamtailor.com/jobs/{id}-{slug}` → `/applications/new`. Fields include `candidate[resume_remote_url]` and LinkedIn connect. Paste and keystroke metrics are recorded — [Probe](https://career.teamtailor.com/jobs/8848061-web-content-lead-seo-and-aeo)
- **SmartRecruiters.** The posting `applyUrl` is `jobs.smartrecruiters.com/{Company}/{id}-{slug}?oga=true`. The apply UI is `jobs.smartrecruiters.com/oneclick-ui/company/{Company}/publication/{uuid}`, which sits behind DataDome — [Probe](https://api.smartrecruiters.com/v1/companies/BoschGroup/postings)
- **Workday.** `{tenant}.wd{N}.myworkdayjobs.com/{locale}/{site}/job/{location}/{title}_{reqId}` → `/apply`. Bot security check; per-tenant account — [Probe](https://nvidia.wd5.myworkdayjobs.com/wday/cxs/nvidia/NVIDIAExternalCareerSite/jobs); [Workday docs](https://doc.workday.com/admin-guide/en-us/human-capital-management/recruiting/candidates/duplicate-candidate-merging/kfk1502452337000.html)
- **Personio.** Public feed `{company}.jobs.personio.de/xml`; employer-side apply API — [Probe](https://personio.jobs.personio.de/xml); [Personio docs](https://developer.personio.de/docs/applications-endpoint)

### Inferences
- A sound flow: (1) resolve the company link to the ATS and job ID. Look for `gh_jid`, `grnhse_iframe`, `jobs.lever.co`, `jobs.ashbyhq.com`, `*.recruitee.com` / `/o/{slug}/c/new`, `teamtailor`, `myworkdayjobs.com`, `smartrecruiters.com`, `jobs.personio.de`, `bamboohr.com/careers`, `apply.workable.com`. (2) Read the question list over HTTP where possible (Greenhouse API, Ashby GraphQL, Recruitee API, Lever and Teamtailor HTML). (3) Ask the human once for missing answers and for the sensitive ones (EEO, AI attestation, visa, salary). (4) Open the hosted ATS URL directly in a real, non-headless browser on the user's own connection. (5) Set the file input with the resume rather than relying on autofill, then check that every parsed field matches. (6) Submit, and pause for any emailed code or visible challenge.
- "Autofill from resume" parsers (Greenhouse, Lever, Ashby, Workday) can overwrite fields the agent already set. The usual order is upload first, wait, then fill and correct.
- Bypassing a visible captcha with a solving service would defeat the employer's control and would be the clearest ToS breach. With a captcha in the loop, the defensible design is "human solves it" or "stop".

### Gaps
- None of the sources give the exact submit behaviour when an invisible score fails (silent rejection, a visible challenge, or the email code), except Greenhouse's email code.
- iframe embed patterns were confirmed for Greenhouse only. Ashby, Lever and Recruitee embeds exist but were not probed.

---

## 8. Can the question list be read without a browser?

### Takeaway
Yes for Greenhouse (official public API), Recruitee (public careers API), Ashby (undocumented public GraphQL) and, by HTML parsing, Lever and Teamtailor. No for Workable, SmartRecruiters (key needed, apply page behind DataDome), Workday (account needed) and, unverified, BambooHR and Personio.

### Cited Findings
- Greenhouse `?questions=true` returns typed fields without auth — [Greenhouse docs](https://docs.greenhouse.io/job-board.html); Probe of Airbnb, 2026-12-09
- Ashby `non-user-graphql?op=ApiJobPosting` returns `applicationForm` without auth — Probe, 2026-12-09; the official form spec (`jobPosting.info`) is on the keyed API — [Ashby docs](https://developers.ashbyhq.com/docs/creating-a-custom-careers-page)
- Recruitee `/api/offers/` returns `open_questions` without auth — Probe, 2026-12-09
- Lever's API does not expose custom questions — [lever/postings-api](https://github.com/lever/postings-api); the HTML contains the `cards[...]` inputs — Probe, 2026-12-09
- Workable's `application_form` needs `r_jobs` — [Workable docs](https://workable.readme.io/docs/jobsshortcodeapplication_form); SmartRecruiters' `configuration` returned 401 — Probe, 2026-12-09

### Inferences
- About half the target ATS mix (Greenhouse, Ashby, Lever, all common for remote startups) supports "ask the human once, up front". For the rest the agent has to open the form, collect the questions, then pause.

### Gaps
- The share of the user's target companies on each ATS was not measured here. The project database's role source URLs could give it.

---

## 9. Terms, blocking of automated applicants, and recruiter perception (2025–2026)

### Takeaway
The vendors' own controls are the clearest statement of position: invisible captchas, Greenhouse's IPQS fraud flags (data-center IPs), Workable's "AI-assisted" tagging plus WAF, DataDome on SmartRecruiters, Teamtailor's paste and keystroke metrics, and employer-set AI attestation questions. Recruiter surveys from late 2025 report that AI-generated application volume slows hiring. I did not retrieve explicit hosted-page terms of service clauses on automated submission for Greenhouse, Lever or Ashby.

### Cited Findings
- Workable tags applications matching automation patterns as "AI-assisted", and recruiters can exclude them — [Workable Help](https://help.workable.com/hc/en-us/articles/35293126257815-Managing-AI-generated-and-automated-job-applications)
- Greenhouse Fraud Detection: data-center IP = high risk; an "Exclude potential fraud" filter — [Greenhouse Support](https://support.greenhouse.io/hc/en-us/articles/42738009117467-Fraud-Detection)
- Lever and Personio both tell employers who build their own forms to add captchas against bot applications — [lever/postings-api](https://github.com/lever/postings-api); [Personio docs](https://developer.personio.de/docs/applications-endpoint)
- Robert Half (Nov 2025, about 2,000 US hiring managers): 67% say reviewing AI-generated applications has slowed hiring, 20% by more than two weeks; 65% say the surge makes skills harder to verify — [Staffing Industry Analysts](https://www.staffingindustry.com/news/global-daily-news/67-of-hr-leaders-say-ai-generated-applications-slow-hiring); [People Matters](https://www.peoplematters.in/news/ai-and-emerging-tech/67percent-of-hr-leaders-say-ai-generated-resumes-are-slowing-the-hiring-process-48742)
- Greenhouse 2025 AI in Hiring Report: 74% of US job seekers use AI in the search, nearly half to get past filters, and only 8% think AI screening is fairer — [Fortune, 18 Nov 2025](https://fortune.com/2025/11/18/hiring-job-seekers-recruiters-talent-acquisition-ai-doom-loop-application-technology/)
- Reported: Wonsulting shut its bulk auto-apply feature in Aug 2025 after about 1 interview per 50 applications. The source is a competing career-service blog, so treat it as unverified — [The Interview Guys](https://blog.theinterviewguys.com/why-auto-applying-to-200-jobs-is-the-worst-job-search-strategy-of-2026/)
- Vendor claims that ATSs "blacklist" bot-applied resumes are commercially motivated and lack independent data — [Hiration](https://www.hiration.com/blog/ai-auto-apply-bots/); [Adzuna blog](https://www.adzuna.com/blog/?p=12824)

### Inferences
- Detection now targets volume and automation signatures (data-center IPs, no keystrokes, metadata patterns) more than AI-written text. A low-volume, human-approved, residential-IP flow with per-job answers is the least likely to be flagged. Mass auto-apply is both flagged and low-yield.
- A required AI-usage attestation (Airbnb) is a legal statement by the candidate. The agent must route it to the human.

### Gaps
- No explicit terms clause from Greenhouse, Lever or Ashby forbidding automated submission by job seekers was retrieved. These vendors' terms bind employers (their customers); the candidate-facing pages mainly point to privacy notices. This needs a direct check before any claim that a given ATS's terms forbid it.
- No public case was found of an employer publicly naming or banning a candidate for automated applying.

---

## 10. LinkedIn Easy Apply automation

### Takeaway
LinkedIn's User Agreement (effective 3 Nov 2025) forbids bots and automation software, including browser plugins and add-ons, and LinkedIn restricts accounts that use them. This matches the user's existing rule of no LinkedIn login automation. Ban evidence for Easy Apply bots is anecdotal but consistent.

### Cited Findings
- §8.2: do not "Develop, support or use software, devices, scripts, robots or any other means or processes (such as crawlers, browser plugins and add-ons or any other technology) to scrape or copy the Services" or "Use bots or other unauthorized automated methods to access the Services". §3.4: LinkedIn may "restrict, suspend, or terminate your account if you breach this Contract". Effective 3 Nov 2025 — [LinkedIn User Agreement](https://www.linkedin.com/legal/user-agreement)
- LinkedIn Help tells restricted members to "Review and disable the software or extension that automates activities" — [LinkedIn Help: Automated activity](https://www.linkedin.com/help/linkedin/answer/90586); [Prohibited software and extensions](https://www.linkedin.com/help/linkedin/answer/a1341387)
- A developer of an Easy Apply extension reports that users who raised caps to 500 a day got their accounts banned. This is a single self-report — [DEV Community](https://dev.to/member_5d0fa3ad/how-i-built-a-chrome-extension-that-auto-applies-to-100-linkedin-easy-apply-jobs-per-day-2bm7)

### Inferences
- Easy Apply is out of scope: it requires a logged-in personal account (forbidden by the user's rule) and is barred by §8.2. LinkedIn job posts that link out to an external ATS can still be handled through that ATS's hosted form.

### Gaps
- LinkedIn publishes no thresholds or detection details. Ban-rate figures come from vendors with a commercial interest.
