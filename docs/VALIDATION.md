# Validation report

All results below come from local runs on 2026-11-29 (final regression run, after the worker-operations and export work): Windows 11, Python 3.14, Node 24, the local Supabase CLI
stack in Docker, and a throwaway Postgres 16 container for the backend tests. Nothing here was run on a hosted
deployment. **Hosted testing is pending.**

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
  approval), and Groq Zero Data Retention.
- Reviewer account provisioning and private credential handoff.
