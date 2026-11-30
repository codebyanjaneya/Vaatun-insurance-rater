# Vaatun Rater: Insurance Rater Agent

> **Independent recruitment challenge submission.** This is not an official Vaatun product and is not endorsed by
> Vaatun or by any insurer named in the challenge material. "Vaatun Rater" is a working title for the submission.

A browser application that reads an Indian motor-insurance policy PDF, extracts the facts that decide broker
commission, looks the rate up **deterministically** in the insurer's own commission grid, and shows the result with
OD/TP applicability, a confidence level, an ordered decision trace and a citation for every step: the policy page,
plus the grid's sheet and cell or page and row.

It is built for the Vaatun *Insurance Rater Agent Challenge* (`insurance-rater-agent-challenge/challenge.md` in the
starter bundle, which is not included in this repository; see [Challenge bundle](#challenge-bundle)). An LLM is used
**only** to read policy facts from redacted page images. It never chooses a rate. When the evidence is missing,
conflicting or ambiguous, the app returns `ambiguous` or `unsupported` with the reason, or asks a clarifying
question. It does not guess.

> **Status: hosted.** Frontend on Vercel (https://vaatun-insurance-rater-gamma.vercel.app); API and worker on one AWS
> EC2 instance; Supabase for Postgres, Auth and private Storage; extraction with Claude `claude-opus-5-5`. Hosted and
> local acceptance results are in [docs/VALIDATION.md](docs/VALIDATION.md); the deployment record is in
> [docs/DEPLOYMENT_HISTORY.md](docs/DEPLOYMENT_HISTORY.md) and the how-to in [docs/DEPLOYMENT.md](docs/DEPLOYMENT.md).
> Reviewer accounts are invite-only; credentials are provided privately. Licence: the independently developed source is **AGPL-3.0-only** ([LICENSE](LICENSE)); third-party
> dependencies and the supplied challenge material are not covered by it ([THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md)).
> The running application links to its source code (`/license` page).

## Key capabilities

- **Upload any motor policy PDF** (up to 25 MB and 40 pages), not just the samples. Consent is recorded per upload,
  and duplicates are detected by SHA-256.
- **Privacy-first extraction pipeline:**
  - local OCR (RapidOCR / ONNX);
  - redaction of names, addresses, identifiers, registration suffixes and QR/barcodes before anything leaves
    the server;
  - structured LLM extraction (Claude `claude-opus-5-5` in the hosted deployment, Groq `qwen/qwen3.8-27b` as the free-tier alternative);
  - strict validation: every value must be quoted from the page and tied to its printed label.
- **Deterministic rating engine** with an adapter for each insurer: Go Digit, HDFC ERGO, Reliance and Tata AIG.
  The result is `resolved`, `ambiguous` or `unsupported`, with separate OD and TP applicability. A stand-alone TP
  policy reports OD as *not applicable*, never as 0%.
- **Explainability:** citations for every fact, mapping step and rate cell; candidate outcomes when the grid is
  genuinely ambiguous; a confidence explanation; and an ordered decision trace.
- **Clarification:** answers to the engine's questions become user-provided facts (labelled as such) and produce a
  new analysis version. Earlier versions are kept.
- **Durable processing:** a Postgres job queue with leases, heartbeats, checkpoints, quota-aware pausing,
  **Retry** (for failed or incomplete jobs) and **Reprocess** (re-run the current pipeline on a completed
  document; the new version is added only if it completes).
- **Persistent history:** PDFs are stored in private Supabase Storage, and analyses in Supabase Postgres with
  row-level security. History survives refresh, sign-out/in and restarts.
- **Owner controls:** the owner of a document can delete it (its PDF, analyses and history) from the policy page, and
  must explicitly accept updated processing terms for a document before it is retried or reprocessed after the terms
  change (a new consent record; earlier analyses are kept).
- **Spend limits:** Claude calls are refused before they are sent when they could break the per-document,
  rolling-24-hour or lifetime limit (see [docs/DEPLOYMENT.md](docs/DEPLOYMENT.md) section 0).

## Technology stack

| Layer | Technology |
|---|---|
| Frontend | Next.js 16 (App Router, `proxy.ts`), React 19, Tailwind CSS 4, shadcn/ui (Base UI), pdf.js, `@supabase/ssr` |
| API | Python ≥ 3.11, FastAPI, psycopg 3 (pool), PyJWT (Supabase access tokens) |
| Worker | Python process using the same packages: durable job queue in Postgres |
| Extraction | PyMuPDF, pdfplumber, RapidOCR (ONNX Runtime), OpenCV, Anthropic SDK (hosted) or Groq SDK, pydantic v2 |
| Rating | Pure Python + openpyxl, reading the supplied grids from `insurance-rater-agent-challenge/raters/` |
| Data | Supabase Postgres (RLS), Supabase Auth (invite-only), Supabase Storage (private bucket `policies`) |

## Architecture overview

```
Browser (Next.js) ──HTTPS──▶ FastAPI API ──▶ Supabase Postgres (documents, jobs, analyses, RLS)
      │  Supabase Auth JWT        │                 ▲
      │                           └──▶ Supabase Storage (private PDFs, short-lived signed URLs)
      │                                             ▲
      └── polls job status        Worker ───────────┘ claim job (SKIP LOCKED, lease) → OCR → redact
                                    │                   → Claude (redacted pages only) → validate → rate → store
                                    └──▶ rater/ (deterministic) + insurer grids
```

The full description is in [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md).

Repository layout:

| Path | Contents |
|---|---|
| `rater/` | Deterministic engine (`engine.py`), normalisation, schemas, per-insurer grid adapters (`insurers/`) |
| `extraction/` | PDF loading, local OCR, redaction (`privacy.py`, `localocr.py`), prompt, providers, response validation (`response.py`, `evidence.py`, `identity.py`) |
| `backend/app/` | FastAPI API (`api.py`), auth, DB, storage, clarification |
| `backend/worker/` | Durable worker (`main.py`, `run_job.py`, `queue.py`, `checkpoints.py`) |
| `web/` | Next.js frontend |
| `supabase/` | `config.toml` and SQL migrations |
| `tests/`, `backend/tests/` | Rating, extraction, API, worker, storage and security tests |
| `scripts/` | Developer CLI: `run_extraction.py`, `rate_fixtures.py`, `make_sample_analyses.py` |
| `docs/` | Architecture, deployment, validation report, sample analyses, source audit |
| `insurance-rater-agent-challenge/` | **Not in version control.** Place the supplied starter bundle here (see below) |

## Local setup

### Prerequisites

- Python 3.11+ (developed on 3.14) and Node.js 20.9+ (developed on Node 24). `npm test` needs Node ≥ 22.18.
- Docker, for the local Supabase stack and the throwaway Postgres used by backend tests.
- A Groq API key, only for live extraction (free tier is enough; mock and replay modes need none).

### Challenge bundle

The supplied policy PDFs and commission grids are **not redistributed** in this repository. Copy the Vaatun starter
bundle to `insurance-rater-agent-challenge/` at the repository root (it contains `MANIFEST.json`, `raters/` and
`sample-policies/`), or set `RATER_BUNDLE_DIR` to its location. The rating engine verifies every grid against the
bundle's SHA-256 manifest. Without the bundle, `pytest` stops immediately with this instruction, and the worker
cannot rate.

### Install

```bash
pip install -e ".[backend,test]"        # rater + extraction + API/worker + test deps
cd web && npm ci && cd ..                # frontend
npx supabase start                       # local Postgres + Auth + Storage (Docker); applies supabase/migrations
npx supabase status -o env               # prints local URLs and keys for the .env files below
```

### Environment variables (names only; never commit values)

Backend: repo-root `.env`, loaded by `scripts/_env.py`. The file is git-ignored.

| Variable | Purpose |
|---|---|
| `DATABASE_URL` | Postgres connection string (table-owner role) |
| `SUPABASE_URL` | Supabase project URL (token issuer, Storage) |
| `SUPABASE_SERVICE_ROLE_KEY` | Server-only key for Storage |
| `SUPABASE_JWT_SECRET` | Only for legacy HS256 projects; otherwise JWKS is used |
| `STORAGE_BACKEND` / `STORAGE_BUCKET` | `supabase` (default) / `policies` (default) |
| `CORS_ORIGINS` | Comma-separated frontend origins |
| `ALLOW_EXTERNAL_UPLOADS` | `1` allows sending redacted pages of **non-sample** uploads to Groq (also needs per-account approval). Default off |
| `MAX_UPLOADS_PER_DAY`, `MAX_REPROCESS_PER_DAY` | Per-user limits (defaults 20 and 10) |
| `RATER_PROVIDER` | Worker provider: `groq` (default), `claude`, `groq-replay`, `mock` |
| `GROQ_API_KEY`, `GROQ_MODEL` | Groq credentials and model (default `qwen/qwen3.8-27b`) |
| `ANTHROPIC_API_KEY`, `ANTHROPIC_MODEL` | Claude credentials and model (default `claude-opus-5-5`; an unknown model needs `ANTHROPIC_PRICE_INPUT_PER_M` / `ANTHROPIC_PRICE_OUTPUT_PER_M`) |
| `ANTHROPIC_MAX_DOCUMENT_USD`, `ANTHROPIC_DAILY_BUDGET_USD`, `ANTHROPIC_TOTAL_BUDGET_USD`, `ANTHROPIC_LEDGER_PATH` | Spending limits enforced before every Claude request (defaults 0.75 / 3.00 / 10.00 USD; ledger `runtime/anthropic-spend.jsonl`) |
| `APP_ENV` | `production` makes the mock and replay providers impossible to start |
| `RATER_ALLOW_MOCK_PROVIDER`, `RATER_ALLOW_REPLAY`, `RATER_CHECKPOINT_FALLBACK_DIR`, `RATER_OCR_CACHE_DIR` | Local development and verification only |

Frontend: `web/.env.local`, copied from [`web/.env.example`](web/.env.example). It holds browser-safe values only:
`NEXT_PUBLIC_SUPABASE_URL`, `NEXT_PUBLIC_SUPABASE_PUBLISHABLE_KEY` and `NEXT_PUBLIC_API_BASE_URL`.

### Database and Supabase

`npx supabase start` applies [`supabase/migrations/`](supabase/migrations) in filename order:

1. `init` (tables, RLS)
2. `storage` (private bucket)
3. `withheld_ratings`
4. `clarifications`
5. `reprocess`

For a hosted project, run `npx supabase db push` or apply the files in the same order. Public sign-up is disabled in
[`supabase/config.toml`](supabase/config.toml); disable it in the hosted dashboard as well.

### Start the services (three terminals)

```bash
uvicorn backend.app.main:app --host 127.0.0.1 --port 8000   # API  (health: GET /health, GET /ready)
python -m backend.worker.main                               # worker (or: python scripts/run_worker.py)
cd web && npm run dev                                        # frontend on http://localhost:3000
                                                             # (or: npm run build && npm run start)
```

### Reviewer accounts (invite-only)

1. Create the user in Supabase Auth: dashboard → Authentication → Add user, or `supabase.auth.admin.createUser`
   with the service key.
2. Approve the account: `update public.profiles set approved = true where email = '<reviewer email>';`
3. Optional, for extraction of the reviewer's **own uploads** (not samples): set
   `update public.profiles set external_processing_allowed = true where email = '…';` **and** set
   `ALLOW_EXTERNAL_UPLOADS=1`. A consent checkbox alone never enables external processing.

Share credentials privately, never in the repository.

## Extraction modes

| Mode | Worker setting | What happens | Use |
|---|---|---|---|
| **Live** | `RATER_PROVIDER=groq` + `GROQ_API_KEY` | Redacted page images and OCR text go to Groq; results are validated and rated | Real use, hosted review |
| **Replay** | `RATER_PROVIDER=groq-replay`, `RATER_ALLOW_REPLAY=1`, `RATER_CHECKPOINT_FALLBACK_DIR` | Replays saved results of earlier real runs; a cache miss fails with "nothing was sent" | Local verification without quota |
| **Mock** | `RATER_PROVIDER=mock`, `RATER_ALLOW_MOCK_PROVIDER=1` | Extracts nothing; results are labelled test data | UI development only |

The UI shows the active mode. With `APP_ENV=production`, mock and replay refuse to start.

## Workflow

1. **Upload:** sign in, open **Upload policy**, choose a PDF and accept the three consent statements. The PDF is
   validated (type, size, page count) and stored privately, and a job is queued.
2. **Processing:** the worker claims the job, runs local OCR and redaction, and sends only redacted pages to the
   extractor. It validates every fact against the page and rates the policy deterministically. The page shows the
   progress steps. On quota exhaustion the job pauses and resumes automatically at the provider's reset.
3. **Analysis workspace:**
   - the PDF viewer, with citation chips that jump to the cited page;
   - status, OD/TP cards and confidence;
   - facts with evidence, the grid evidence and the decision trace.
4. **Clarify:** if a decisive fact is missing (for example fuel), answer the question. A new version is rated from
   your answer, labelled *Provided by you*.
5. **Retry / Reprocess:**
   - **Retry** re-runs a *failed or incomplete* job; finished pages are reused.
   - **Reprocess** (after an explicit confirmation) re-runs the current pipeline on a *completed* document's stored
     PDF with fresh provider calls. The new version is added only if the run completes; earlier versions and your
     answers are kept but not reused as policy facts.
6. **History:** every document, job and analysis version stays listed under **Policy history**.

### Where data is stored, and why it persists

| What | Where | Survives refresh, close/reopen, sign-out/in, restart and redeploy because |
|---|---|---|
| Uploaded PDFs | Supabase Storage, private bucket `policies`, path `{owner_id}/{document_id}.pdf` | Stored outside the app containers; read via 120-second signed URLs after an ownership check |
| Documents, consents, jobs, checkpoints, analyses, clarifications | Supabase Postgres (`supabase/migrations/`) | Managed database; every analysis row holds the complete result JSON |
| App/worker container disk | Scratch only | Nothing durable is written there |

Deletion: deleting a document (in the app) or a whole account (Supabase Auth) removes its database rows; a database
trigger queues each deleted document's PDF path in `storage_orphans`, and the worker deletes those objects, retrying
until Storage confirms (migration `20261202000000_document_storage_cleanup.sql`). Only the deleted rows' own paths are
queued, so other accounts' files are never touched.

## Tests

```bash
pytest -q                                              # rater, extraction, backend (throwaway Postgres via Docker)
SUPABASE_LOCAL_TEST=1 pytest -q backend/tests/test_supabase_local.py   # real local Supabase stack
RATER_E2E_SOURCE=artifacts RATER_E2E_PROVIDER=groq pytest -q tests/test_e2e_extraction.py  # saved real runs, no API calls
# (the saved-run artifacts in docs/extraction-results/ hold raw model output and are kept private; without them these tests skip)
python scripts/make_sample_analyses.py                 # regenerate docs/sample-analyses (needs the private docs/extraction-results)
cd web && npm test && npx tsc --noEmit && npm run lint && npm run build
```

Latest results (2026-11-30; details, hosted checks and live runs in [docs/VALIDATION.md](docs/VALIDATION.md)
sections 11-13):

- **Main suite:** see VALIDATION.md section 13 for the exact counts of the released commit. The only skips are the
  8 live-extraction E2E tests (they need an approved provider and spend; the same flows were run live instead).
- **Local Supabase integration:** 4/4 passed.
- **Failure drill** (real worker and Claude client against a fake API on the local stack): outage, connection
  refused, timeout, rate limit, daily cap, per-document cap, killed worker and Retry: 8/8 handled, no rate shown.
- **Frontend:** `npm test` 30/30 passed; TypeScript, ESLint and the production build are clean.

Sample outputs and decision traces for all four supplied policies:
**[docs/sample-analyses/](docs/sample-analyses/README.md)**.

| Policy | Status | OD | TP |
|---|---|---|---|
| Go Digit SATP | resolved | not applicable | 29.5% |
| Tata AIG SATP | resolved | not applicable | 38% (on net premium) |
| HDFC ERGO comprehensive | ambiguous (genuine grid ambiguity: premium base and slab basis) | candidates only | candidates only |
| Reliance comprehensive | ambiguous (fuel not printed; grid footnote interpretation) | candidates only | candidates only |

## Known limitations

- **Spend limits shape availability:** Claude calls are capped at $0.75 per document, $2 per rolling 24 hours and
  $5 lifetime. A call is reserved at its worst case before it is sent, and a timeout is counted at its worst case
  (it may have been billed), so repeated timeouts can stop one document early. When the 24-hour cap is reached,
  uploads are accepted and wait as "Waiting for quota" until older spend leaves the window.
- **A queued or processing upload cannot be deleted from the UI** until processing finishes (Delete is on the
  result page).
- **Extraction is not perfect:**
  - the model misreads some vehicle model names (for example "I20" read as "120"). Identity checks correct this
    only when the printed text supports a unique correction; otherwise the value is left missing;
  - in the unseen Goa test the vehicle model stayed *Not found* (it does not affect that rating).
- Only the four supplied insurers' grids are supported. Any other insurer is reported as `unsupported`.
- **Grid gaps are reported, not filled:**
  - Tata AIG has no RTO-to-cluster or model-to-segment table;
  - HDFC ERGO publishes no TP rate;
  - Go Digit has no 4W package/SAOD old-business sheet.
- **External processing:** non-sample uploads are processed externally only when the operator enables it, and the
  data-retention settings of the provider are an owner action and are provider-specific: Groq Zero Data Retention does
  **not** carry over to Anthropic, whose ZDR is an agreement per organization (not the default) that must be confirmed
  separately. **Anthropic ZDR is not verified for this deployment**; only synthetic or de-identified PDFs may be
  uploaded (the upload consent says so).
- **Accessibility:** keyboard navigation, labels and contrast were checked on the main screens. A full WCAG audit
  and screen-reader testing were not done.
- Free-tier Groq limits (requests and tokens per minute and per day) bound throughput. Jobs pause and resume
  rather than fail.

## Deployment

**This deployment is not fully cloud-hosted.** The frontend runs on Vercel, the API on Render (free tier) and the
database, authentication and file storage on Supabase, but the **processing worker (local OCR, redaction, Groq
extraction and deterministic rating) runs on the owner's computer**. The free hosting tiers cannot run the OCR
worker (memory and CPU). Uploads are always accepted and stored; while the worker is offline they wait safely in
the queue, the policy page says so, and processing starts automatically when the worker is back.

Required services, build and start commands, migration order, health checks, reviewer provisioning, rollback and
the hosted acceptance checklist are in **[docs/DEPLOYMENT.md](docs/DEPLOYMENT.md)**.

## Licence

The independently developed source code is licensed under the **GNU Affero General Public License v3.0 only**
([LICENSE](LICENSE)). If you run a modified version as a network service, the AGPL requires you to offer its source
to its users. The running application links to its source on the `/license` page.

Third-party dependencies keep their own licences, and the supplied challenge material (grids, sample policies,
challenge text and manifest) is not part of this repository and not licensed by this project; excerpts cited in the
documentation and tests remain the property of their owners. See [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).
