# Validation report

All results below come from local runs on 2026-11-29 (final regression run, after the worker-operations and export work): Windows 11, Python 3.14, Node 24, the local Supabase CLI
stack in Docker, and a throwaway Postgres 16 container for the backend tests. Sections 1-7 were not run on a hosted
deployment; the hosted run is section 8 (EC2 + Vercel + Supabase, live Claude extraction).

This report does not claim perfect extraction accuracy, full accessibility compliance or production readiness.

## 1. Automated tests

| Suite | Command | Result |
|---|---|---|
| Rater, extraction, API, worker (incl. operations), storage, security | `pytest -q` | **340 passed, 12 skipped** |
| Local Supabase stack (real Auth, Storage, PostgREST RLS) | `SUPABASE_LOCAL_TEST=1 pytest -q backend/tests/test_supabase_local.py` | **4/4 passed** |
| Artifact E2E (saved real extractions vs verified facts; no API calls) | `RATER_E2E_SOURCE=artifacts RATER_E2E_PROVIDER=groq pytest -q tests/test_e2e_extraction.py` | **7 passed, 1 failed** (see §1.1) |
| Frontend logic (status rules, explanations, readiness, cold start, export sanitisation) | `cd web && npm test` | **30/30 passed** |
| Frontend static checks | `npx tsc --noEmit`, `npm run lint`, `npm run build` | clean |

The 12 skipped tests in the main run:

- 8 *live* E2E tests, which need an approved provider and spend quota; their saved-artifact variant is the row
  above;
- 4 Supabase-stack tests, which run separately as shown.

### 1.1 Known failure: Go Digit owner-driver CPA

The Go Digit sample prints a bare dash ("-") in the owner-driver CPA field. The verified fixture records CPA as
*not opted*. The strict extraction rule keeps it as **unknown**, because a dash does not establish "false". This
was accepted deliberately and the test was not changed. CPA does not affect the Go Digit SATP rating.

## 2. Sample policies (real extraction, validated)

| Policy | Result | Key evidence |
|---|---|---|
| Go Digit SATP | **resolved**: TP 29.5%, OD not applicable, confidence medium | UP78 maps to `UP_Bad` (`4W  RTO`); `4W SATP!E293` (Petrol>1000, all ages) |
| Tata AIG SATP | **resolved**: TP 38% on net premium, OD not applicable, confidence medium | `Pvtcar!V511` (DELHI column), basis `Pvtcar!F2`; resolved by rate invariance over add-ons, NCB and type |
| HDFC ERGO comprehensive | **ambiguous**, low confidence | Genuine grid ambiguity: the rate may apply to OD only or the whole package, and the premium slab basis is unclear (it may be broker aggregate GWP). Candidates OD 15% / 17.5%; TP either the same package rate or not published, depending on the interpretation |
| Reliance comprehensive | **ambiguous**, low confidence | Fuel not printed (petrol 17.5% vs diesel 5% OD under the percentage-point reading of footnote `H3`); TP not payable (payout on OD only); fuel question offered |

Full outputs and decision traces: [docs/sample-analyses/](sample-analyses/README.md). No resolved percentage is
claimed for the ambiguous policies.

## 3. Unseen synthetic PDF tests (fresh Groq)

Two **synthetic** test PDFs were created for this purpose. They are not supplied samples, and their personal data
is fictional. Both were checked visually for redaction before sending. External processing was enabled only for
a dedicated local test account and switched off afterwards.

| Scenario | Outcome |
|---|---|
| **Goa SATP, first run** | Extraction complete, but the model read the insurer as "Go Digi …", so the insurer was unknown and the result was **Unsupported**. Recorded as a failed acceptance test. Root cause: fuzzy quote matching accepted a one-character difference. Fixed with exact identity evidence plus unique, recorded corrections. The original analysis is preserved as v1 |
| **Goa SATP, reprocessed** (browser, Reprocess action) | The first attempt hit a short provider rate limit, paused and resumed automatically. One successful call: 2,743 input / 875 output tokens, 0 cached. **v2: resolved, TP 50.5%, OD not applicable**, `4W SATP!E83` (Goa, Petrol>1000), RTO GA07 (derived from "GA-07", p.1), TP premium ₹3,791. Insurer misread again and corrected from the printed line |
| **Goa SATP without fuel** | One call (2,743 / 850 tokens). Fuel **not invented** ("Not found"). v1 ambiguous with the fuel question; answering Petrol in the browser gave v2: resolved, TP 50.5%, OD not applicable |

Remaining limitation: the vehicle model "I20" is consistently read as "120". On the no-fuel page it was corrected
from the printed line; on the Goa page no unique correction was possible, so **Model shows "Not found"**. Model
does not affect these ratings, but it can matter for grids with model-based segments.

## 4. Persistence (local)

Both unseen documents, their versions (extraction, clarification, reprocess) and the sample analyses remained
available after:

- a browser refresh;
- reopening the page;
- signing out and back in;
- restarting the API and worker processes.

Data lives in Supabase Postgres and Storage, not on process disks. **Redeploy persistence has not been tested**,
because there is no hosted deployment yet.

## 5. Browser QA scope

Verified with Playwright on the local production build:

- the upload flow: validation messages, drag-and-drop, cancellation;
- processing states, including a simulated quota block;
- retry, reprocess with confirmation, clarification;
- the workspace: citations jump to PDF pages, version switching, grid evidence and trace;
- history and dashboard;
- signed PDF link expiry (120 s) and reissue;
- responsive layouts at 1440, 768 and 390 px.

**Accessibility:**

- checked: keyboard order on the upload and workspace screens; visible focus; labelled inputs; AA text contrast
  on the main palette; the Escape key closes the reprocess confirmation and returns focus;
- **not done:** a full WCAG audit, screen-reader testing (NVDA/VoiceOver), and keyboard testing of every
  component state.

## 6. Security checks

Covered by the automated suites and by manual checks:

- cross-account isolation (404 for others) and token verification on every `/v1` endpoint;
- RLS on all client-readable tables; no client write grants; a private bucket with short signed URLs;
- upload type, size and page limits; daily limits;
- scanned pages without OCR text are never sent;
- prompt-injection text is treated as data, under strict schema validation;
- external-processing authorization at enqueue and in the worker;
- one active job per document;
- quota pause and resume, lease recovery and fenced finishes; incomplete results never shown as ratings;
- deleting a document removes its PDF, rows and checkpoints;
- no secrets or signed URLs in logs;
- `APP_ENV=production` blocks mock and replay.

## 6a. Worker operations (local)

`backend/tests/test_worker_ops.py` (13 tests, real Postgres and real processes): heartbeat online/busy/unavailable
/unknown with expiry and recovery; minimal authenticated `GET /v1/worker-status`; clients cannot read heartbeats;
upload queued while the worker is offline and processed when it returns; recovery from a temporary database outage;
graceful stop during an active job (finished exactly once, heartbeat busy then retired); duplicate worker refused;
supervisor restart policy and crash guard; startup checks pass/fail without printing values; real start, duplicate
refusal and Ctrl+Break stop; supervisor restarts a killed worker; a killed supervisor leaves no orphan worker.
Browser: worker stopped → upload shows "Safely queued: processing is temporarily offline" → worker restarted → the
page moved to processing automatically.

## 6b. Browser acceptance (local, replay mode)

Verified with the unseen-tester account: synthetic Goa policy TP 50.5% (OD not applicable; v1 unsupported because
the misspelt insurer name was not recognised, v2 reprocessed and resolved); no-fuel Goa policy v1 ambiguous
(clarification required, fuel decides the rate) and v2 resolved after the fuel clarification; evidence page links,
readiness, "Why this rate?", versions, report export (A4 PDF, all pages inspected) and JSON export. The four original
samples are verified offline (saved-results E2E and re-rating of the validated facts, outcomes unchanged); their
live browser check in the account that holds the validated replayed analyses is pending (owner action).

## 6c. Source analysis disclosure

Before the adapters were written, the supplied grids and sample policies were analysed by hand; image-only pages
of the sample policies were rendered locally and read visually with AI assistance (AI-assisted transcription) to
build the verified fixture facts in `tests/fixtures/`. Those working notes are not published because they
reproduced supplied grid content; the fixtures are checked against the grids by the test suite.

## 7. Pending before release

- Hosted deployment and the hosted acceptance checklist ([DEPLOYMENT.md](DEPLOYMENT.md) §10), including redeploy
  persistence.
- The owner's decision on enabling external processing of reviewer uploads (`ALLOW_EXTERNAL_UPLOADS` plus account
  approval), and the provider's data retention (Groq Zero Data Retention; for Claude, an Anthropic ZDR agreement for
  the key's organization, which is not assumed).
- Reviewer account provisioning and private credential handoff.

## 8. Hosted validation (EC2 + Vercel + Supabase, Claude `claude-opus-5-5`, 2026-11-29)

All four supplied samples were uploaded through the hosted frontend and processed by the EC2 worker with live
extraction (no cache, no replay). Estimated costs use list prices ($4 / $20 per million input / output tokens); the
Anthropic Console is the authority for billing.

| Policy | Result | Calls | Input / output tokens | Est. cost |
|---|---|---|---|---|
| Go Digit SATP | **resolved**: TP 29.5% (`4W SATP!E293`), OD not applicable, medium | 1 | 7,071 / 1,936 | $0.067 |
| Tata AIG SATP | **resolved**: TP 38% (`Pvtcar!V511`), OD not applicable, medium | 2 | 19,850 / 2,566 | $0.131 |
| HDFC ERGO comprehensive | **ambiguous**, low: 5 candidates (OD 15% / 17.5%, whole-package or OD-only reading, plus broker-aggregate undeterminable), same as section 2 | 1 | 9,925 / 2,442 | $0.089 |
| Reliance comprehensive | **ambiguous**, low: fuel clarification offered; OD 17.5% / 21.375% (petrol) or 5% / 9.5% (diesel) by the `H3` reading, TP not payable (grid note `H2`: payout on OD premium); an extra stand-alone-TP candidate appears because the file also prints a "Liability Only Policy" heading on page 12 | 3 | 35,483 / 5,055 | $0.243 |

Findings of the hosted run (all fixed in this change set unless stated):

- **OCR dependency:** `rapidocr_onnxruntime>=1.3` installed 1.4.4, which lacks the attributes the code tunes; the OCR
  stage crashed on every attempt. Pinned to 1.2.3 (the only release with those attributes and without a Python upper
  bound); `pip install -e ".[backend,test]"` also failed on a clean venv (no build/package configuration) and was fixed.
- **Registration prefix clipped by redaction:** the mask over a registration series was positioned by character-width
  interpolation and cut `UP78` to `UP7` (Go Digit: no RTO code, so only an ambiguous result). Fixed by starting the mask
  at the lowest-ink column near the estimate; a first version of the fix clipped `HR-26` to `HR-2` on the HDFC sample
  and was narrowed (regression tests added for both).
- **Text-layer pages leaked an address and ID values** (only regex patterns and known names were masked; image pages
  were fine): label-based masking of addresses and of engine/chassis/policy/proposal numbers was added for text pages.
- **Field accuracy vs the verified fixtures** (22 fields x 4 policies): Claude 65 correct / 2 partial / 3 wrong /
  1 missing; the earlier saved Groq artifacts 70 correct / 1 missing. Claude's misses are granularity (model name
  without variant, RTO location without state) and Reliance's conflicting policy-type, add-on and issue-date reads;
  none changes a rating. The two columns come from different environments and are not a controlled comparison.
- **Not covered by this report:** the local Supabase-stack tests (Docker was unavailable), live-provider E2E tests,
  account isolation on the hosted system (script prepared: `scripts/acceptance_hosted.py`), and any document that is
  not one of the four samples or the synthetic unseen policy.

## 9. Final audit: Tata AIG, Reliance, privacy, resilience (2026-11-29)

**Tata AIG: the 38% is supported by the workbook (no coverage gap found).** Read directly from the original file:
`Pvtcar!F2` and `General Guidelines!C7` both state "SATP % on Net Premium", so SATP is a published section.
`Pvtcar` is saved with an **AutoFilter on the Section column set to "Package"**, which hides 308 rows (all 84 SATP and
224 SAOD rows); they are hidden by the filter, not deleted, and still hold explicit rates (clear the filter in Excel to
see them; the grid now reports this in its diagnostics). The two hidden sheets (`cv checks`, `pci checks`) are pivot QA
tables for the GWP-slab rule and hold no exclusions, age limits or dates. The sheet states the grid applies from
1 Nov 2025 (`F1`), without an end date; the policy starts 1 Apr 2026. Every Renewal / CNG / SATP row, whatever the
vehicle type, reads **38%** in the DELHI column (`V511`, `V515`, ..., `V535`), so the unknown vehicle "type" cannot change
the result, and the policy itself prints the zone ("Zone Details: DELHI"). Same insurer as previous insurer makes it
Renewal. The workbook also says only the base commission is in the grid and a GWP-based incremental rule applies on top
(`F3`, also `General Guidelines!C5`). That rule depends on the broker's premium volume and cannot be evaluated
from one policy, so it is **not** calculated; instead every Tata AIG rate now carries a visible warning that the rate is the
base commission and that additional GWP-based conditions may apply.

**Discrepancy with the public challenge page.** The public challenge page lists this policy as: “Tata AIG · Stand-alone TP
— Prove why no supported rate exists. TP-only coverage gap detection.” (quoted as supplied by the submitter; the URL was
not available). The bundled `challenge.md` contains no policy-specific description. The workbook evidence does not support
that expectation: it publishes an explicit SATP rate for this policy's combination (`Pvtcar!V511` = 38%, Renewal / CNG /
SATP / DELHI), states that SATP is paid on net premium (`F2`, `General Guidelines!C7`), has no end date for the grid and
no age, exclusion or decline rule in the sheets that apply to private cars (General Guidelines, Pvtcar and the two
hidden check sheets; the CV, TW and Extended Warranty sheets cover other products), and the same 38% appears for every
vehicle type in that combination. The
only way to reach “no supported rate” is to read the sheet as saved, with the SATP rows hidden by an AutoFilter on
“Package”; the rows are present and the workbook's own text treats SATP as a supported section, so hiding is a
view setting, not a statement of coverage (the result reports the filter). The result therefore stays **resolved, TP 38%,
OD not applicable**, with the base-commission warning. If the reviewers' answer is “unsupported”, the difference is a
reading of the workbook, not a missing rule, and no additional commission was invented or calculated to bridge it.

**Reliance policy type.** The "Private Car Liability Only Policy" string cited from page 12 is a faint tiled background
watermark on a proposal/declaration page (not the issued schedule, which is page 2 "Package Policy - Schedule", with
page 9 "Type of Cover: Package Policy"). The local OCR does not read it, but its words occur separately on a dense page
and the old scattered-words check accepted the quote. Heading evidence (a quote that is its own label) must now be found
as one contiguous string in the page's OCR text; checked against all 117 stored citations, exactly this quote changes.

**Privacy (both paths).** Outgoing page images and text were inspected for all four samples. Fixed: address values under
OCR-glued column headers on a scanned form (Reliance p9), and addresses / identifier values on text-layer pages. Verified
masked: names (including the nominee), addresses, phones, e-mails, registration series, policy/engine/chassis numbers.
Kept: RTO prefix, vehicle facts, premiums, NCB, city/state context. Anthropic retention/ZDR remains unverified.

**Resilience.** A missing RTO code or engine capacity now produces a clarification question (before: "ambiguous, RTO code
missing" with no way to continue); answering it re-rates deterministically. Unsupported insurer, missing/conflicting
facts and out-of-period policies were exercised offline (`tests/test_synthetic_unseen.py`,
`tests/test_missing_input_clarification.py`).

**Performance (profile).** Locally (Apple silicon) OCR/redaction preparation takes 7 s (Go Digit), 16 s (Tata AIG), 20 s
(HDFC ERGO) and 32-40 s (Reliance); on the 2-vCPU instance the hosted OCR stage was 38 / 87 / 89 / 191 s. More than 90% of
a page's time is ONNX inference (one detection run and ~17 recognition batches per page); masking, watermark erasing and
PNG encoding are under 10%, so there is nothing to win in the surrounding code. The OCR thread default now follows the
CPU count (it was 4 on a 2-vCPU host). A 30-50% reduction is not achievable safely without more CPU or by skipping pages;
the lever is the instance size. Independent extraction batches could run concurrently (saves ~10 s on Tata AIG and
~15-20 s on Reliance) at the cost of a more complex retry/budget path; not done.

## 10. Final hosted release checks (commit fa7fb53, 2026-11-29/30)

Provider `claude-opus-5-5`, application-level budget $0.75 per document / $2 per 24 h / $5 lifetime. Total spent by the
whole project on the Anthropic API, from the append-only ledger: **$1.45** (including the $0.73 seeded for pre-ledger
use). Anthropic Console spending limits and zero data retention were **not verified** by the owner; the ledger is the
only enforced limit.

| Check | Result |
|---|---|
| Hosted reprocess on the final build | Go Digit resolved TP 29.5% (`4W SATP!E293`), Tata AIG resolved TP 38% (with the base-commission/GWP warning), HDFC ERGO ambiguous (5 candidates), Reliance ambiguous (7 candidates); costs $0.062 / $0.141 / $0.075 / $0.242 |
| Unseen synthetic policy (Go Digit, GJ13, 11.8 years old) | Hosted result TP 47.5%, OD not applicable, grid cell `4W SATP!E93`: identical to the expectation computed independently from the workbook cells; cost $0.041 |
| Registration-prefix recovery (Go Digit sometimes lost the RTO prefix on the hosted run) | Fix: if no registration value is accepted, one bounded second request asks only for it (same provider, same budget ledger, same evidence validation). Unit-tested, and run once live with the real provider on the synthetic PDF after the first answer had its registration removed: 2 calls, `GJ-13` / RTO `GJ13` recovered, $0.050. The earlier failure rate (about 1 in 2 hosted runs) was measured before the fix; it was not re-measured with many paid runs |
| Delete document | The synthetic upload was deleted from the UI; its document, analysis, job, consent rows and Storage object were all gone afterwards. A stray failed upload (a grid file, not a policy) was removed by the operator |
| Authorization gate | External processing of non-sample uploads is off by default; it was enabled for the owner account only for the synthetic test and then reverted (flag and server setting) |

Known limitations: a failed upload has no Delete button in the UI (only completed analyses do); the spend ledger is a
local file on the single instance (append-only, survives redeploys of the application directory, not instance loss);
the speed targets were not demonstrated beyond the measured hosted gain on Reliance; Anthropic ZDR and Console limits are
unverified.

**Account isolation (hosted).** Account isolation (hosted, `scripts/acceptance_hosted.py`, two real accounts): 22 of 22 checks passed: no/garbage token 401; the other account gets 404 (never 403) for document, file link, job and analysis of every document; CORS allows only the app origin

## 11. Local live acceptance of commit 03838d6 + fixes (2026-11-30, Claude `claude-opus-5-5`)

Local stack: Next.js dev server, FastAPI, worker, local Supabase (Auth, Postgres with RLS, Storage); all migrations
applied including `20261201000000_document_consents.sql`. Provider `claude` live; mock, replay, OCR cache and checkpoint
fallback disabled; limits $0.75 per document / $2 per 24 h / $3 lifetime on a separate local ledger. Uploads through the
real API by a fresh approved account; nothing reused from earlier runs.

| PDF | Result | Cells | Calls | Tokens in / out | Cost | Pipeline time (OCR) |
|---|---|---|---|---|---|---|
| Go Digit SATP (sample) | resolved, TP 29.5%, OD not applicable, medium | `4W SATP!E293` | 3 | 15,799 / 2,369 | $0.111 | 45 s (21 s) |
| Tata AIG SATP (sample) | resolved, TP 38%, OD not applicable, medium (base-commission warning) | `Pvtcar!V511`, `F2` | 2 | 19,850 / 2,827 | $0.136 | 115 s (78 s) |
| HDFC ERGO comprehensive (sample) | ambiguous, low: 5 candidates (OD 15% / 17.5%, package vs OD-only basis, broker aggregate undeterminable) | - | 1 | 9,925 / 1,712 | $0.074 | 200 s (180 s) |
| Reliance comprehensive (sample) | ambiguous, low: fuel question; 7 candidates (petrol 17.5% / 21.375%, diesel 5% / 9.5% by `H3` reading; TP not payable `H2`) | - | 3 | 35,483 / 5,090 | $0.244 | 165 s (91 s) |
| Synthetic unseen Tata AIG SATP, Pune (new) | resolved, TP 38%, OD not applicable | `Pvtcar!AP513`, `F2` | 1 | 4,217 / 1,296 | $0.043 | 12 s |
| Synthetic unseen Reliance comprehensive, Kolkata, diesel (new) | resolved, OD 10%, TP not payable | `D16`, `H2` | 1 | 4,217 / 1,537 | $0.048 | 15 s |

Both unseen results equal the expectations computed independently from the workbook cells. All four samples equal the
hosted results of section 8. Total spend (ledger): **$0.655**, 11 calls. Times are on the 4-core development laptop with
six jobs queued at once (one worker, sequential); local OCR dominates on the long scanned samples.

Other checks (all passed): clarification (Reliance fuel = petrol becomes a user-labelled fact; OD 17.5% / 21.375% stays
ambiguous on the `H3` wording, as designed); account isolation, 8 of 8 (another account gets 404 for the document, file
link, analysis, job, delete, confirmed reprocess and clarification; unauthenticated 401); owner file link; delete (document,
analyses, jobs, checkpoints and the stored object all removed); persistence across an API and worker restart (5 documents,
6 analyses); browser: sign-in/out, dashboard, history, policy page (rates, cited cells, page citations, trace, PDF), upload
with the three consent statements and duplicate detection. Reprocess was not re-run live (unit tested; avoids a paid call).

Fixes found by this run: the Windows spend-ledger lock (`extraction/claude_provider.py`: the lock on byte 0 made the
in-lock re-read fail with `PermissionError` once the ledger had entries); the PDF viewer showed "could not be displayed"
when a load was superseded (a newer load destroyed the older pdf.js task and the older failure overwrote the view); two
stale web test assertions after the sample analyses were regenerated. Tests: pytest 468 passed, 12 skipped; web 30/30;
lint, typecheck and production build clean.

## 12. Hosted release audit of 33aa7ed (2026-11-30)

**Deployed version.** EC2: `/opt/vaatun/app/DEPLOYED_COMMIT` = `33aa7ed`; `claude_provider.py`, `engine.py` and `api.py`
on the server are byte-identical to the commit (SHA-256). Previous tree kept as `/opt/vaatun/app.prev-*` plus a tarball.
Vercel: production deployment `dpl_DvBswLh3f5QFgER9h8q7Yf34mhfE`, aliased to the app URL, metadata
`githubCommitSha=33aa7ed0136e…`, `githubCommitRef=main`. Configuration (`/etc/vaatun/*.env`), the spend ledger
(`/var/lib/vaatun`, append-only attribute set) and the grid bundle (`/opt/vaatun/challenge`) are outside the app
directory and were not touched. Worker startup checks: all `[ok]` in production mode (mock/replay/fallback off, TLS
database, bundle checksums, schema up to date).

**Fresh hosted checks** (two temporary approved accounts created for the audit and deleted afterwards; the test PDF left
in Storage by the account deletion was removed; final counts equal the starting counts: 6 documents, 16 analyses,
6 stored objects):

| Check | Result |
|---|---|
| `/health`, `/ready`, HTTPS certificate | PASS |
| Public sign-up | PASS: disabled (`signup_disabled`, 422) |
| No / garbage token | PASS: 401 |
| CORS | PASS: app origin allowed, foreign origin 400 |
| Invalid uploads | PASS: empty and non-PDF 415, corrupted 422, encrypted 422, missing consent 422 |
| Fresh unseen synthetic policy (Reliance, Kolkata, diesel) | PASS: resolved, OD 10% (`D16`), TP not payable (`H2`), page 1 cited, 15 trace steps, Claude `claude-opus-5-5`, 4,217 / 1,630 tokens, $0.049, 18.8 s pipeline (32 s to completed) |
| Non-policy PDF | PASS: outcome `not_a_policy`, no rate, $0.019 |
| Duplicate upload | PASS: 200, same document |
| Reprocess (confirmed) | PASS: version 2, same result, $0.047 |
| Isolation (8 cross-account calls, plus `scripts/acceptance_hosted.py` 18/18) | PASS: 404 everywhere |
| Signed file link / unsigned storage URL | PASS: PDF returned / 400 |
| Browser: wrong password, sign-in, dashboard, history and filters, policy page, PDF render, citation click, zoom, export report, inline delete confirmation, sign-out, sign-in again (history intact) | PASS |
| Worker status | online |
| Spend ledger after audit | $1.84 of $5 lifetime, $2/24 h, $0.75/document limits active |

Not re-tested on the hosted system in this audit (evidence elsewhere): the four samples (sections 8 and 11), clarification
(section 11, local), restart and redeploy persistence (sections 8 and 10; this release's redeploy kept all 6 documents and
16 analyses). Known operator-side limitation found: deleting a Supabase **user** cascades the database rows but leaves
that user's stored PDFs in Storage (deleting a **document** through the app removes its PDF).

## 13. Final release: remaining limitations (2026-11-30)

**Tata AIG (no change; conclusion with evidence).** `Pvtcar!F1` "applicable from 1st Nov'25 policies" (no end date);
`Pvtcar!F2` and `General Guidelines!C7` "SATP % on Net Premium"; `Pvtcar` is saved with an AutoFilter on column J =
"Package" that hides 308 rows (all SATP and SAOD rows), which still hold explicit rates; the policy's row
(Renewal / CNG / SATP, DELHI column) is `Pvtcar!V511` = 0.38, and every vehicle type in that combination is 0.38.
Eligibility notes checked: `General Guidelines!C9` excludes long-term TP (LTTP) from slabs and payout (the sample is a
one-year SATP), `C11:C17` say policy-, fleet-, PAN- or code-specific grids take precedence and every other producer falls
under the standard grid (none is supplied, so the standard grid is the supported answer), `Pvtcar!F3` / `C5` add a
GWP-based incremental commission that a single policy cannot evaluate (shown as a warning). Result: **resolved, TP 38%
on net premium, OD not applicable, base commission only**. The public page's "TP-only coverage gap" expectation is not
supported by the workbook unless the AutoFilter view is mistaken for missing data.

**Failure handling (local stack; real worker, real `ClaudeProvider` and anthropic SDK against a fake API).**

| Scenario | Result | User-facing state |
|---|---|---|
| Provider outage (HTTP 529) | failed after 3 jobs x 4 calls; no analysis | "No facts could be extracted" + Retry |
| Connection refused | same, 0 requests reached | same |
| Timeout (3 s) | stopped after 4 timeouts: each counted at worst case ($0.185) until the $0.75 per-document cap | same |
| Rate limit (HTTP 429) | failed after retries | same |
| 24-hour cap | refused before sending (0 requests), job `quota_blocked`, queue paused until room returns | "Waiting for the extraction provider's quota … will start automatically after about HH:MM" (also seen on the hosted app) |
| Per-document cap | refused before sending (0 requests), failed | "No facts could be extracted" + Retry |
| Worker process killed mid-request | lease expiry simulated; a new worker resumed and completed with real Claude: resolved OD 10%, TP not payable | normal result |
| Retry after the outage | Retry endpoint 202, completed with real Claude | normal result |

In no scenario was a rate shown without a completed extraction.

**Account deletion and stored PDFs (fixed).** New migration `20261202000000_document_storage_cleanup.sql`: an AFTER
DELETE trigger on `documents` queues the row's own `storage_path` in `storage_orphans`; the worker deletes queued
objects (now also while the provider quota is paused) and keeps a row until Storage confirms. Tests
(`backend/tests/test_account_deletion.py`): another account's PDF is untouched; a Storage failure stays queued and is
retried; cleanup runs during a quota pause. Hosted: migration applied (and the earlier `20261201000000` recorded,
it had been created by hand); deleting a temporary account on production queued its PDF for removal.

**Frontend (hosted, temporary account).** 375 / 768 / 1440 px: dashboard, history, upload and licence pages have no
horizontal overflow; the mobile menu navigates; drag-and-drop of a PDF selects it, a `.txt` drop shows "Only PDF files
can be uploaded."; upload stays disabled until the three statements are accepted; the queued page shows the quota
message. Policy workspace at 375 / 768 px (local, same frontend build): Analysis / Document tabs, PDF rendered,
a page-2 citation moves the viewer to "Page 2 of 4".

**Reviewer account `demo.reviewer@gmail.com` (hosted).** Password reset by the owner's authorisation (stored only in a
user-only local file). Sign-in 200; token role `authenticated`, no admin metadata; approved and external processing
enabled; its own Reliance sample (ambiguous, 7 trace steps) and GJ13 synthetic (TP 47.5%, `4W SATP!E93`) and their PDFs
open; 41 API requests against the owner's documents, files, analyses and jobs all 404; direct database access sees only
its own 2 documents and cannot change profiles or delete rows (403); Storage reads/deletes of the owner's PDF fail;
Auth admin API 403. A fresh upload was accepted and queued ("Waiting for quota": today's audits used the $2 / 24 h
cap) and was then deleted. Owner account `anjaneyatiwarii@gmail.com`: approved, external processing off, unchanged.

**Tests.** pytest 475 passed, 8 skipped (the 8 live-extraction E2E tests; local Supabase tests included and passing);
web 30/30; TypeScript, ESLint and production build clean.
